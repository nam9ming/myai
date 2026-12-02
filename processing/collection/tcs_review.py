"""보관한 UTIC TCS 묶음의 안성 행을 D03 등록 입력으로 준비한다(검토 입력 생성 → D03 준비).

`tcs_works.review_inputs`로 행마다 제목(공사명)·본문(한글 항목명과 원문 값)을 만들고, 만들 수 없는 행은 CSV 줄 번호와
사유를 보고에 남겨 사람 검토로 보낸다. 만든 행은 D03 묶음 한도(81건) 안에서 50건·4MiB씩 나눠 `d03.prepare`로 준비하고,
만든 행이 없으면 D03를 부르지 않는다. 원하면 AI 정리 입력(`--inputs`)도 같은 본문으로 쓴다.

문서 ID는 공사 일련번호(seq)로 정한다(2026-12-02 실제 준비와 같은 규칙). 같은 공사를 내용이 바뀐 뒤 다시 준비하면
`--version`을 올려 기존 문서 ID의 새 버전으로 만든다(D03가 같은 seq의 다른 문서 ID를 거부한다).

사용: python3 -m processing.collection.tcs_review --root data/private --name tcs-20261201b --prefix citizen-tcs-20261202
      [--version 2] [--inputs <AI 정리 입력 폴더>]
종료 코드: 0 모든 행 준비, 3 일부 행을 사람 검토로 보냄(보고 참조), 1 오류.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import uuid

from . import d03
from .d03_sources import capture_assets
from .tcs_works import REFERENCE_URL, read_tcs_snapshot, review_inputs

DOC_NS = uuid.UUID("6f1d2c3a-0000-4000-8000-0000000000d3")
VER_NS = uuid.UUID("6f1d2c3a-0000-4000-8000-000000000000")
PUBLISHER = "UTIC 교통정보센터"
MAX_DOCUMENTS = 50
MAX_JSON_BYTES = 4 * 1024 * 1024


def document_ids(seq: str, version: int) -> tuple[str, str]:
    """공사 일련번호로 정한 문서 ID와 버전 ID. 1판은 1차 준비와 같은 이름 규칙(tcs-<seq>)이다."""
    name = f"tcs-{seq}" if version == 1 else f"tcs-v{version}-{seq}"
    return str(uuid.uuid5(DOC_NS, f"tcs-{seq}")), str(uuid.uuid5(VER_NS, name))


def plan(rows: list[dict], official_url: str, version: int) -> tuple[list[list[dict]], list[dict]]:
    """D03 검토 문서 묶음들과 사람 검토 행. 묶음은 50건·4MiB 이하이고, 한 문서가 혼자 한도를 넘으면 검토로 보낸다."""
    if version < 1:
        raise ValueError("--version은 1 이상이어야 합니다.")
    built, review = review_inputs(rows)
    chunks, current, size = [], [], 0
    for row in built:
        document_id, version_id = document_ids(row["seq"], version)
        document = {
            "asset": str(row["line"]), "official_url": official_url, "document_id": document_id,
            "document_version_id": version_id, "version_no": version, "publisher": PUBLISHER, "title": row["title"],
            "published_date": None, "official_number": None, "collected_at": None,
            "cleaned_text": row["cleaned_text"], "redaction_log": [],
        }
        bytes_ = len(json.dumps(document, ensure_ascii=False).encode())
        if bytes_ > MAX_JSON_BYTES:
            review.append({"line": row["line"], "seq": row["seq"], "reason": "too_large"})
            continue
        if current and (len(current) >= MAX_DOCUMENTS or size + bytes_ > MAX_JSON_BYTES):
            chunks.append(current)
            current, size = [], 0
        current.append(document)
        size += bytes_
    if current:
        chunks.append(current)
    return chunks, review


def prepare(private_root: Path, name: str, prefix: str, version: int = 1, inputs: Path | None = None) -> dict:
    """TCS 묶음 name을 D03로 준비하고 보고를 돌려준다. 준비한 D03 이름은 <prefix>-01, -02 …이다."""
    selection, _ = read_tcs_snapshot(private_root, name)
    rows = json.loads(selection)["rows"]
    chunks, review = plan(rows, REFERENCE_URL, version)
    packages = []
    for index, documents in enumerate(chunks, 1):
        # 원본 경로·해시·수신 시각을 다시 대조해 검토 문서의 주소가 수집 기록과 같은지 확인한다.
        assets = capture_assets(private_root, "tcs", name, {d["asset"] for d in documents})
        for document in documents:
            if assets[document["asset"]]["official_url"] != document["official_url"]:
                raise ValueError(f"TCS 줄 {document['asset']}의 원문 주소가 수집 기록과 다릅니다.")
        package = f"{prefix}-{index:02d}"
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "review.json"
            path.write_text(json.dumps({"archive_kind": "tcs", "archive_name": name, "data_kind": "real",
                                        "documents": documents}, ensure_ascii=False), encoding="utf-8")
            d03.prepare(path, package, private_root)
        packages.append({"name": package, "documents": len(documents)})
        if inputs is not None:
            inputs.mkdir(mode=0o700, parents=True, exist_ok=True)
            for document in documents:
                (inputs / f"{document['document_version_id']}.json").write_text(json.dumps({
                    "data_kind": "real", "document_version_id": document["document_version_id"],
                    "title": document["title"], "published_date": None,
                    "blocks": [{"block_id": "reviewed", "page": None, "text": document["cleaned_text"]}],
                }, ensure_ascii=False), encoding="utf-8")
    return {"archive_name": name, "version": version, "rows": len(rows),
            "prepared": sum(p["documents"] for p in packages), "packages": packages,
            "needs_review": review, "status": "partial" if review else "complete"}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="UTIC TCS 안성 행을 D03 등록 입력으로 준비한다.")
    parser.add_argument("--root", required=True, type=Path, help="비공개 수집 원본 루트(data/private)")
    parser.add_argument("--name", required=True, help="TCS 묶음 이름(collection-tcs/<name>)")
    parser.add_argument("--prefix", required=True, help="D03 준비본 이름 머리(<prefix>-01 …)")
    parser.add_argument("--version", type=int, default=1, help="문서 버전(내용이 바뀐 공사를 다시 준비하면 올린다)")
    parser.add_argument("--inputs", type=Path, help="AI 정리 입력을 쓸 폴더(선택)")
    args = parser.parse_args(argv)
    try:
        report = prepare(args.root.resolve(), args.name, args.prefix, args.version, args.inputs)
    except Exception as error:  # 준비 실패는 사유만 알리고 1로 끝낸다.
        print(json.dumps({"status": "failed", "error": f"{type(error).__name__}: {error}"[:500]}, ensure_ascii=False))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 3 if report["needs_review"] else 0


if __name__ == "__main__":
    sys.exit(main())
