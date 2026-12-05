"""수집 폴더(수집기 출력) 전체를 판독기로 읽어 파일별 결과와 색인을 만든다.

    TESSDATA_PREFIX=data/private/tessdata python3.13 -m processing.reading.batch --collected <수집 폴더> \\
        [--out <폴더>] [--workers N] [--seconds S] [--index-only]

- 입력: 수집 폴더의 manifest.jsonl. 저장된 줄(saved·saved_unverified)을 SHA-256으로 묶어 고유 파일 목록을 만든다.
  같은 파일이 여러 공지에 붙었으면 이름·공지 ID·문서 버전 ID를 모은다. 수집기의 스냅숏 형식과 옛 형식(stale·
  absent_since·attempts가 있는 줄)은 이 필드들을 같게 쓰므로 둘 다 그대로 읽는다.
- 판독: 파일마다 read_isolated(격리 하위 프로세스)로 읽고 결과는 고치지 않고 <out>/<sha256>.json에 저장한다.
  이미 있으면 건너뛴다. 저장 파일의 실제 SHA-256이 manifest와 다르거나 파일(또는 manifest의 경로)이 없으면 판독하지
  않고 색인에 남긴다.
  걸린 시간·상태·판독기 판은 <out>/runs.jsonl에 따로 쌓는다.
- 색인: <out>/index.jsonl에 파일마다 한 줄.
- 출력 폴더는 저장소 data/private 아래만 받는다(base.private_folder, 판독 작업 폴더와 같은 판정). 수집 폴더의
  파일은 읽기만 한다.
- 표준 출력에는 집계만 낸다. 파일 이름·경로·주소는 표준 오류(진행 건수)에도 내지 않는다.
"""
import argparse
import collections
import concurrent.futures
import fcntl
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import DEFAULT_SECONDS, base, pdf, read_isolated

SAVED = ("saved", "saved_unverified")
_lock = threading.Lock()


def load_files(collected):
    """manifest의 저장된 줄을 SHA-256으로 묶은 고유 파일 목록(manifest 순서)."""
    files = {}
    with (collected / "manifest.jsonl").open(encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            # 해시는 결과 파일 이름이 되므로 64자리 16진수만 받는다(경로 문자가 섞인 줄은 판독 대상이 아니다)
            if row.get("status") not in SAVED or not re.fullmatch(r"[0-9a-f]{64}", str(row.get("sha256"))):
                continue
            # 경로가 빠진 저장 줄도 목록에 둔다(판독하지 않고 file_missing으로 색인에 남긴다)
            file = row.get("file") if isinstance(row.get("file"), str) and row.get("file") else None
            item = files.setdefault(row["sha256"], {
                "sha256": row["sha256"], "file": file, "bytes": row.get("bytes"), "names": [],
                "collected_format": row.get("format_by_header"), "extension_format": row.get("format_by_extension"),
                "kinds": [], "event_ids": [], "document_version_ids": [], "personal_data_suspected": False})
            item["file"] = item["file"] or file  # 같은 파일의 다른 줄에 경로가 있으면 그 경로로 읽는다
            name = row.get("server_filename") or row.get("label") or (file and Path(file).name) or row["sha256"]
            for key, value in (("names", name), ("kinds", row.get("kind")), ("event_ids", row.get("event_id")),
                               ("document_version_ids", row.get("document_version_id"))):
                if value and value not in item[key]:
                    item[key].append(value)
            item["personal_data_suspected"] |= bool(row.get("personal_data_suspected"))
    return files


def _source(collected, item):
    """manifest의 file(수집 폴더 기준 상대 경로)의 실제 경로. 경로가 없거나 수집 폴더 밖을 가리키거나 파일이 아니면 None."""
    if not item["file"]:
        return None
    relative = Path(item["file"])
    path = Path(os.path.realpath(collected / relative))
    return path if not relative.is_absolute() and path.is_relative_to(collected) and path.is_file() else None


def _digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def reader_commit():
    try:
        return subprocess.run(["git", "-C", str(base.ROOT), "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=10, check=True).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def read_one(item, collected, out, seconds, commit):
    """파일 하나를 판독해 결과를 저장하고 실행 기록을 남긴다. 이미 결과가 있으면 None(건너뜀)."""
    target = out / f"{item['sha256']}.json"
    if target.exists():
        return None
    started, clock = time.strftime("%Y-%m-%dT%H:%M:%S%z"), time.monotonic()
    try:
        source = _source(collected, item)
        if source is None or _digest(source) != item["sha256"]:
            status, reason = "not_read", ("file_missing" if source is None else "sha_mismatch")
        else:
            result = read_isolated(source, item["names"][0], seconds)
            temporary = target.with_suffix(".json.tmp")  # CLI(python -m processing.reading)와 같은 직렬화
            temporary.write_bytes((json.dumps(result, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
            os.replace(temporary, target)  # 끊겨도 반쪽 결과가 "이미 있음"으로 남지 않게
            status, reason = result["status"], result["reason"]
    except Exception as error:  # 판독기 밖 오류(작업자 기동·저장 실패 등): 결과 없이 기록하고 다음 실행에서 다시 읽는다
        status, reason = "failed", f"runner:{type(error).__name__}"
    run = {"sha256": item["sha256"], "started_at": started, "seconds": round(time.monotonic() - clock, 2),
           "status": status, "reason": reason, "reader_version": base.READER_VERSION, "reader_commit": commit,
           "seconds_limit": seconds}
    with _lock, (out / "runs.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(run, ensure_ascii=False) + "\n")
    return run


def index_row(item, result, run):
    """색인 한 줄. result가 없으면(판독하지 않았거나 판독기 밖 오류) 실행 기록의 상태·사유를 쓴다."""
    result = result or {"status": run["status"], "reason": run["reason"]}
    blocks = result.get("blocks") or []
    scores = [block["confidence"] for block in blocks
              if block.get("kind") == "ocr_line" and block.get("confidence") is not None]
    ocr_lines = sum(block.get("kind") == "ocr_line" for block in blocks)
    stats = result.get("stats") or {}
    form = result.get("form") or {}
    return {
        "sha256": item["sha256"], "name": item["names"][0], "other_names": item["names"][1:],
        "collected_format": item["collected_format"], "extension_format": item["extension_format"],
        "read_format": result.get("format"), "status": result.get("status"), "reason": result.get("reason"),
        "blocks": len(blocks), "chars": sum(len(block.get("text", "")) for block in blocks),
        "chars_nospace": sum(len("".join(block.get("text", "").split())) for block in blocks),
        "ocr": bool(ocr_lines or stats.get("ocr_pages")), "ocr_lines": ocr_lines,
        "ocr_pages": stats.get("ocr_pages", 0),
        "ocr_confidence_median": round(statistics.median(scores), 1) if scores else None,
        "pages": stats.get("pages"), "likely_blank_form": bool(form.get("likely_blank")),
        "flags": result.get("flags") or [], "seconds": run.get("seconds") if run else None,
        "bytes": item["bytes"], "sha_match": (result.get("file") or {}).get("sha256") == item["sha256"],
        "personal_data_suspected": item["personal_data_suspected"], "kinds": item["kinds"],
        "event_ids": item["event_ids"], "document_version_ids": item["document_version_ids"],
        "reader_version": result.get("reader_version"), "reader_commit": run.get("reader_commit") if run else None,
    }


def write_index(files, out):
    """있는 결과와 실행 기록으로 index.jsonl을 바꿔 넣는다. (색인 줄, 결과도 기록도 없는 파일 수)."""
    runs = {}
    if (out / "runs.jsonl").exists():
        for line in (out / "runs.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                run = json.loads(line) if line.strip() else None
            except ValueError:
                continue  # 쓰다 끊겨 잘린 줄: 기록이 없는 것으로 보고 다음 실행에서 다시 읽는다
            if isinstance(run, dict) and "sha256" in run:
                runs[run["sha256"]] = run  # 같은 파일을 다시 돌렸으면 마지막 실행
    rows, missing = [], 0
    for item in files.values():
        target, run = out / f"{item['sha256']}.json", runs.get(item["sha256"])
        if target.exists():
            rows.append(index_row(item, json.loads(target.read_bytes()), run))
        elif run:
            rows.append(index_row(item, None, run))  # 해시 불일치·파일 없음·판독기 밖 오류
        else:
            missing += 1
    temporary = out / "index.jsonl.tmp"
    temporary.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    os.replace(temporary, out / "index.jsonl")
    return rows, missing


def table(rows, row_key, column_key):
    counts = collections.Counter((str(row[row_key]), str(row[column_key])) for row in rows)
    columns = sorted({column for _, column in counts})
    names = sorted({name for name, _ in counts})
    width = max([len(name) for name in names] + [8])
    lines = ["  ".join([row_key.ljust(width)] + [column.rjust(11) for column in columns] + ["합계".rjust(6)])]
    for name in names:
        values = [counts[(name, column)] for column in columns]
        lines.append("  ".join([name.ljust(width)] + [str(value).rjust(11) for value in values]
                               + [str(sum(values)).rjust(6)]))
    totals = [sum(counts[(name, column)] for name in names) for column in columns]
    lines.append("  ".join(["합계".ljust(width)] + [str(value).rjust(11) for value in totals]
                           + [str(sum(totals)).rjust(6)]))
    return "\n".join(lines)


def _run(args, collected, out):
    files, clock = load_files(collected), time.monotonic()
    commit, runs = reader_commit(), []
    if not args.index_only:
        if not (pdf.tessdata() and all(shutil.which(tool) for tool in ("pdfinfo", "pdftotext", "pdftoppm", "tesseract"))):
            print("경고: OCR 모델(TESSDATA_PREFIX) 또는 poppler·tesseract가 없습니다. 이때 만든 결과도 저장되어 다음 "
                  "실행에서 건너뛰므로, 도구를 갖춘 뒤에는 다른 --out으로 다시 판독하세요.", file=sys.stderr)
        # 빠른 문서를 먼저, OCR이 필요한 그림을 뒤에 둔다
        order = sorted(files.values(), key=lambda item: (item["collected_format"] in ("png", "jpeg"), item["bytes"] or 0))
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=args.workers)
        try:
            futures = [pool.submit(read_one, item, collected, out, args.seconds, commit) for item in order]
            for done, future in enumerate(concurrent.futures.as_completed(futures), 1):
                if run := future.result():
                    runs.append(run)
                if done % 10 == 0 or done == len(futures):
                    print(f"판독 {done}/{len(futures)}", file=sys.stderr, flush=True)
        finally:
            pool.shutdown(cancel_futures=True)  # 중단(Ctrl-C)하면 시작하지 않은 파일은 읽지 않는다
    rows, missing = write_index(files, out)
    not_read = sum(run["status"] == "not_read" for run in runs)
    print(f"판독기 {commit or '커밋 미상'} · 고유 파일 {len(files)}개 · 이번에 판독 {len(runs) - not_read}개 · "
          f"결과가 있어 건너뜀 {0 if args.index_only else len(files) - len(runs)}개 · "
          f"판독하지 않음(해시 불일치·파일 없음) {not_read}개 · 걸린 시간 {time.monotonic() - clock:.1f}초")
    print(f"색인 {len(rows)}줄 (결과도 기록도 없는 파일 {missing}개)")
    if rows:
        print("\n[상태 × 판독 형식]\n" + table(rows, "status", "read_format"))
        print("\n[상태 × 수집 형식]\n" + table(rows, "status", "collected_format"))
        print("\n[사유 × 상태]\n" + table(rows, "reason", "status"))
        print(f"\nsha_match=false {sum(not row['sha_match'] for row in rows)}줄")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m processing.reading.batch", description="수집 폴더 전체 판독·색인")
    parser.add_argument("--collected", required=True, help="수집기 출력 폴더(manifest.jsonl이 있는 곳). 읽기만 한다")
    parser.add_argument("--out", help="결과·색인 폴더(기본 <수집 폴더>/read). 저장소 data/private 아래만")
    parser.add_argument("--workers", type=int, default=2, help="동시에 판독할 파일 수(1~4, 기본 2)")
    parser.add_argument("--seconds", type=float, default=DEFAULT_SECONDS, help="파일 하나의 시간 상한(초)")
    parser.add_argument("--index-only", action="store_true", help="판독하지 않고 있는 결과로 색인만 다시 만든다")
    args = parser.parse_args(argv)
    if not 1 <= args.workers <= 4 or args.seconds <= 0:
        parser.error("--workers는 1~4, --seconds는 0보다 커야 합니다")
    collected = Path(os.path.realpath(args.collected))
    if not (collected / "manifest.jsonl").is_file():
        print("수집 폴더에 manifest.jsonl이 없습니다.", file=sys.stderr)  # 경로는 남기지 않는다
        return 1
    try:
        out = base.private_folder(args.out or collected / "read", "출력 폴더")
        if not args.index_only:
            base.work_root()  # 판독 작업 폴더 설정이 틀렸으면 파일마다 실패하기 전에 멈춘다
        out.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = os.open(out, os.O_RDONLY | os.O_DIRECTORY)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except OSError as error:
        print(f"출력·작업 폴더를 만들거나 열 수 없습니다({error.strerror}).", file=sys.stderr)  # 경로는 남기지 않는다
        return 1
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # 한 출력 폴더에 한 실행만(수집기 출력 폴더와 같은 방식)
        except BlockingIOError:
            print("다른 실행이 이 출력 폴더를 쓰고 있습니다.", file=sys.stderr)
            return 1
        return _run(args, collected, out)
    finally:
        os.close(lock)


if __name__ == "__main__":
    sys.exit(main())
