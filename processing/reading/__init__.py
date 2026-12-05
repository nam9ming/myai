"""공지 첨부 판독기: 신뢰할 수 없는 첨부에서 문단·표 칸을 위치와 함께 꺼낸다.

`read_attachment`는 현재 프로세스에서 읽고, `read_isolated`는 시간 상한이 있는 하위 프로세스에서 읽는다.
원본 바이트는 읽기만 하며 바꾸지 않는다.
"""
import codecs
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import base, hwp, hwpml, office, pdf
from .base import Budget, Doc, Stop

DEFAULT_SECONDS = 300
GRACE_SECONDS = 5  # 하위 판독이 스스로 부분 결과를 내고 멈출 여유
OUTPUT_LIMIT = 64 * 1024 * 1024  # 부모가 받는 하위 프로세스 출력 총량
WORKER = Path(__file__).with_name("worker.py")
# 확장자별로 맞는 실제 형식. 암호 걸린 OOXML·HWP 3.x도 확장자와는 맞는 것으로 본다.
_EXTENSIONS = {"hwpx": {"hwpx"}, "hwp": {"hwp", "hwp3"}, "pdf": {"pdf"}, "docx": {"docx", "ooxml_encrypted"},
               "xlsx": {"xlsx", "ooxml_encrypted"}, "png": {"image"}, "jpg": {"image"}, "jpeg": {"image"},
               "zip": {"zip"}, "hml": {"hwpml"}, "txt": {"text"}}
# 평문이 이 정도로 짧고 이런 말이 있으면 첨부 대신 받은 오류 화면·안내문으로 본다.
_ERROR_PAGE = re.compile(r"오류|에러|error|존재하지 않|찾을 수 없|not found|권한이 없|access denied", re.I)
_QR = re.compile(r"QR|큐알", re.I)
# ZIP 묶음에서 한 항목이 이 사유로 멈추면 묶음 전체를 멈춘다(공유 상한·중첩).
_BUNDLE_FATAL = {"timeout", "expansion_limit", "text_limit", "block_limit", "zip_entry_limit", "zip_nested"}


def sniff(data):
    """확장자가 아니라 파일 머리로 형식을 정한다. ZIP·OLE는 안을 열어 다시 나눈다.
    시작 위치의 확정 서명(ZIP·OLE·그림·HWP3)을 먼저 보고, 앞에 잡음이 올 수 있는 PDF 머리글은 그다음에 찾는다
    (ZIP 첫 항목이 PDF면 1KiB 안에 %PDF-가 보이기 때문)."""
    if data.startswith(b"PK\x03\x04"):
        return "zip"
    if data.startswith(hwp.OLE_MAGIC):
        return "ole"
    if data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff"):
        return "image"
    if data.startswith(b"HWP Document File"):
        return "hwp3"
    if b"%PDF-" in data[:1024]:
        return "pdf"
    head = data.removeprefix(b"\xef\xbb\xbf").lstrip()[:4096]  # BOM을 뗀 머리에서 구조화 문서를 먼저 가린다
    if head.startswith(b"<"):
        if b"<HWPML" in head:
            return "hwpml"  # 한글 XML 문서(.hml)
        if _html(head):
            return "html"  # 첨부 대신 받은 웹 화면(오류·로그인 안내 등)
        if re.match(rb"</?[A-Za-z?!]", head):
            return "markup"  # XML·SVG·스크립트·닫는 태그("</body>") 등 마크업은 평문으로 읽지 않는다("<안내> …"는 평문)
    if head.startswith(b"{\\rtf"):
        return "rtf"
    if _json_like(head, data):
        return "json"
    return "text" if _is_text(data) else "unknown"


def _html(head):
    """앞 공백·주석(<!-- … -->)을 반복문으로 건너뛰고 <!doctype html·<html 접두를 본다.
    정규식으로 주석 반복을 맞추면 주석이 이어진 입력에서 시간이 지수로 늘어 선형으로 훑는다."""
    at = 0
    while True:
        while at < len(head) and head[at] in b" \t\r\n\f\v":
            at += 1
        if not head.startswith(b"<!--", at):
            break
        end = head.find(b"-->", at + 4)
        if end < 0:
            return False  # 닫히지 않은 주석: 판별을 끝낸다
        at = end + 3
    rest = head[at:at + 64].lower()
    return rest.startswith(b"<html") or (rest.startswith(b"<!doctype") and rest[9:].lstrip().startswith(b"html"))


def _json_like(head, data):
    """JSON 모양. 파서는 돌리지 않는다(깊이 겹친 [ 에서 RecursionError). head는 BOM과 앞 공백을 뗀 머리다.
    develop 규칙에서 배열 조건만 좁힌다: 다음 글자가 값의 시작({ [ " } ] 또는 빈 것)이면 JSON, 객체는 끝 글자가 }이면
    JSON, 배열은 끝 글자가 ]이고 첫 값이 숫자·-·true·false·null 꼴일 때만 JSON이다("[1, 2]", "[true, null]", "[1]").
    "[1, 2차] 접수 일정", "[1] 신청 방법", "[안성시 공고] … [끝]"은 평문이다."""
    if head[:1] not in (b"{", b"["):
        return False
    if head[1:].lstrip()[:1] in (b"{", b"[", b'"', b"}", b"]", b""):
        return True
    end = data.rstrip()[-1:]
    if head[:1] == b"{":
        return end == b"}"
    return end == b"]" and bool(re.match(rb"\[\s*(?:-|\d|true|false|null)", head))


def _is_text(data):
    """UTF-8로 읽히고 널·제어 문자가 없는 평문인지(입력 전체). 끝에서 잘린 다바이트 글자는 허용한다(머리만 받은 경우)."""
    if b"\0" in data:
        return False
    try:
        text = codecs.getincrementaldecoder("utf-8")().decode(data)
    except UnicodeDecodeError:
        return False
    return bool(text.strip()) and not re.search(r"[\x00-\x08\x0b\x0e-\x1f]", text)


def _read_text(data, doc):
    """평문을 빈 줄을 뺀 줄 단위 블록으로 읽는다."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Stop("text_encoding") from None
    if len(text.strip()) < 300 and _ERROR_PAGE.search(text):
        raise Stop("error_page", "unsupported")
    for number, line in enumerate((line.strip() for line in text.splitlines() if line.strip()), 1):
        doc.add("line", line, {"line": number})


def _clean(name):
    return re.sub(r"[\x00-\x1f\x7f]", "", name)


def entry_name(info):
    """ZIP 항목 이름. UTF-8 표시(0x800)가 없으면 한국어 윈도 ZIP의 CP949로 다시 읽는다(실제 열기는 원래 이름으로)."""
    if info.flag_bits & 0x800:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp949")
    except UnicodeError:
        return info.filename


def _mismatch(name, kind):
    allowed = _EXTENSIONS.get(Path(name).suffix.lower().lstrip("."))
    return bool(kind and allowed and kind not in allowed)


def _shell(name, size, head, digest=None):
    """결과 머리. 해시는 상한 안의 파일을 판독할 때 읽은 바이트로 한 번만 계산한다."""
    return {"reader_version": base.READER_VERSION, "file": {"name": name, "bytes": size, "sha256": digest},
            "format": sniff(head), "status": None, "reason": None, "flags": [], "stats": {},
            "form": base.form_signals([], {}), "entries": None, "unread_pages": None, "duplicate_pages": None,
            "ocr_quality": None, "tools": {}}


def read_attachment(path, name=None, seconds=DEFAULT_SECONDS, emit=None):
    path = Path(path).resolve()
    name = _clean(name or path.name)
    if not path.is_file():
        raise FileNotFoundError(path)
    with path.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size  # 연 파일의 크기를 먼저 보고 상한 안일 때만 읽는다
        data = stream.read(base.MAX_FILE_BYTES + 1) if size <= base.MAX_FILE_BYTES else stream.read(4096)
    if size > base.MAX_FILE_BYTES or len(data) > base.MAX_FILE_BYTES:
        result = _shell(name, size, data)
        result.update(status="failed", reason="file_size_limit", blocks=[])
        return result
    result = _shell(name, len(data), data, hashlib.sha256(data).hexdigest())
    doc = Doc(time.monotonic() + seconds, emit)
    stop = None
    with _workspace():
        try:
            _read(path, data, doc, Budget())
        except Stop as error:
            stop = error
        except Exception as error:  # 손상 파일이 표준 라이브러리 안에서 낸 오류도 결과로 남긴다
            stop = Stop(f"error:{type(error).__name__}")
    if _mismatch(name, doc.format):  # 형식이 확정된 경우에만 대조한다
        doc.flags.add("extension_mismatch")
    if any(_QR.search(block["text"]) for block in doc.blocks):
        doc.flags.add("qr_mentioned")  # QR 그림은 해독하지 않는다: 신청 주소가 QR에만 있을 수 있어 사람 확인
    if doc.ocr_quality and all(quality["nothing_usable"] for quality in doc.ocr_quality):
        doc.flags.add("ocr_unusable")  # OCR한 쪽·그림 어디에서도 쓸 만한 줄을 얻지 못했다
    if "table_cells" in doc.stats:
        doc.stats["empty_table_cells"] += 0  # 빈 칸이 없어도 0을 적는다
    status, reason = _finish(stop, doc)
    result.update(format=doc.format or result["format"], status=status, reason=reason, flags=sorted(doc.flags),
                  stats=dict(doc.stats), entries=doc.entries, form=base.form_signals(doc.blocks, doc.stats),
                  unread_pages=doc.unread_pages, duplicate_pages=doc.duplicate_pages or None,
                  ocr_quality=doc.ocr_quality or None, tools=doc.tools, blocks=doc.blocks)
    return result


@contextlib.contextmanager
def _workspace():
    """이 판독의 임시 파일(묶음 속 PDF 사본, 문서에서 꺼낸 그림, 도구 출력)을 data/private 아래 작업 폴더에만 만든다.
    tempfile의 기본 폴더를 판독 동안 이 폴더로 고정하므로 시스템 임시 폴더로 대체되지 않는다."""
    folder = tempfile.mkdtemp(prefix="reading-", dir=base.work_root())
    previous, tempfile.tempdir = tempfile.tempdir, folder
    try:
        yield Path(folder)
    finally:
        tempfile.tempdir = previous
        shutil.rmtree(folder, ignore_errors=True)


def _read(path, data, doc, budget, nested=False):
    """머리로 형식을 정하고 판독한다. 정한 형식은 doc.format에 남긴다(ZIP·OLE는 안을 연 뒤에)."""
    kind = sniff(data)
    if kind == "zip":
        archive, names, broken = office.open_zip(data, doc, budget)
        doc.format = office.zip_format(archive, names, budget)
        if broken and doc.format == "zip":
            _reject(archive, doc, "zip_malformed")  # 묶음은 읽지 못한 항목을 검사할 수 없어 거부한다(실행 파일일 수 있음)
        if broken:  # 문서 안 깨진 항목(그림 등): 읽을 때 그 항목만 실패. 내용을 검사하지 못했으므로 ok가 아니다
            doc.unreadable |= broken
            doc.stats["zip_unreadable_entries"] = len(doc.unreadable)
            doc.flags.add("zip_entry_unverified")
        reader = {"hwpx": office.read_hwpx, "docx": office.read_docx, "xlsx": office.read_xlsx}.get(doc.format)
        if reader:
            reader(archive, names, doc, budget)
        elif nested:
            raise Stop("zip_nested")  # 묶음 안의 묶음은 읽지 않는다
        else:
            _read_bundle(archive, doc, budget)
    elif kind == "ole":
        cfb = hwp.Compound(data, budget)
        doc.format = hwp.ole_format(cfb)
        if doc.format == "ooxml_encrypted":
            raise Stop("office_password", "encrypted")
        if doc.format != "hwp":
            raise Stop(f"{doc.format}_unsupported", "unsupported")
        hwp.read_hwp(cfb, doc, budget)
    else:
        doc.format = kind
        if kind == "pdf" and path is None:
            with tempfile.TemporaryDirectory(prefix="reading-") as folder:  # _workspace 안(data/private)
                path = Path(folder) / "entry.pdf"  # poppler에 넘길 사본. 원본 묶음은 바꾸지 않는다
                path.write_bytes(data)
                pdf.read_pdf(path, doc)
        elif kind == "pdf":
            pdf.read_pdf(path, doc)
        elif kind == "image" and not nested:
            pdf.read_image(path, data, doc)
        elif kind == "hwpml":
            hwpml.read_hwpml(data, doc)
        elif kind == "text" and not nested:  # 묶음 안 평문(JSON·로그 등)은 문서 범위 밖이라 읽지 않는다
            _read_text(data, doc)
        else:
            raise Stop(f"{kind}_unsupported", "unsupported")


def _read_bundle(archive, doc, budget):
    """문서만 든 ZIP 1단계: 안의 HWP·HWPX·PDF·DOCX·XLSX를 하나씩 읽고 블록 위치에 항목 이름(entry)을 붙인다.

    경로 탈출·암호·압축 방식·항목 수는 open_zip이 이미 거부했다. 실행 파일·매크로가 든 묶음과 중첩 ZIP은 거부하고,
    해제 총량(Budget)·텍스트·블록 수 상한은 묶음 전체가 함께 쓴다.
    """
    if doc.flags & {"embedded_executable", "macro"}:
        _reject(archive, doc, "zip_executable")
    doc.entries, accepted = [], []  # 항목 블록은 묶음 판정(매크로·실행 파일)이 끝난 뒤에 채택·전송한다
    for index, info in enumerate(archive.infolist(), 1):
        if info.is_dir():
            continue
        name = entry_name(info)
        # 원래 이름이 달라도 CP949로 다시 읽은 이름은 겹칠 수 있어 항목 순번을 위치에 함께 둔다
        sub = Doc(doc.deadline, None, prefix={"entry": name, "entry_index": index},
                  prior=len(doc.blocks) + sum(len(blocks) for blocks in accepted))
        sub.size = doc.size
        stop, data = None, None
        try:
            data = office.read_entry(archive, info.filename, budget)
        except Stop as error:
            if error.reason == "zip_malformed":
                _reject(archive, doc, "zip_malformed")  # 앞 4바이트 검사 뒤 드러난 손상: 묶음은 검사 못 한 항목을 받지 않는다
            stop = error  # 크기·예산 상한 등은 그 항목의 결과로 남기고 다른 항목은 계속 읽는다
            # 끝까지 읽지 못한 항목은 형식·매크로·중첩 ZIP 검사를 받지 못했다. 검사 통과로 치지 않고 표시한다(블록은 없다).
            sub.flags.add("zip_entry_unverified")
        try:
            if data is not None:
                _read(None, data, sub, budget, nested=True)
        except Stop as error:
            stop = error
        except Exception as error:
            stop = Stop(f"error:{type(error).__name__}")
        if _mismatch(name, sub.format):
            sub.flags.add("extension_mismatch")
        status, reason = _finish(stop, sub)
        doc.entries.append({"name": name, "index": index, "format": sub.format, "status": status, "reason": reason,
                            "flags": sorted(sub.flags), "blocks": len(sub.blocks), "unread_pages": sub.unread_pages,
                            "duplicate_pages": sub.duplicate_pages or None})
        accepted.append(sub.blocks)
        doc.size = sub.size
        doc.flags |= sub.flags
        doc.stats.update(sub.stats)
        doc.tools.update(sub.tools)
        doc.ocr_quality += [{**quality, "entry": name} for quality in sub.ocr_quality]
        if sub.flags & {"embedded_executable", "macro"}:
            _reject(archive, doc, "zip_executable")  # 묶음 안 문서의 매크로·실행 파일
        if stop and stop.reason in _BUNDLE_FATAL:
            _adopt(doc, accepted)  # 여기까지 읽은 항목은 각각 판정을 마쳤다
            raise stop
    _adopt(doc, accepted)
    if not doc.blocks and all(entry["status"] == "unsupported" for entry in doc.entries):
        raise Stop("zip_no_documents", "unsupported")  # 읽을 문서가 하나도 없는 묶음
    if any(entry["status"] != "ok" for entry in doc.entries):
        doc.reason = "entry_incomplete"


def _reject(archive, doc, reason):
    """묶음 전체를 거부한다. 어떤 항목의 블록도 내지 않으므로, 중앙 디렉터리의 모든 항목(아직 읽지 않은 것 포함)을
    같은 상태·블록 0개로 적는다."""
    known = {entry["index"]: entry for entry in doc.entries or []}
    doc.entries = []
    for index, info in enumerate(archive.infolist(), 1):
        if not info.is_dir():
            entry = known.get(index) or {"name": entry_name(info), "index": index, "format": None, "flags": [],
                                         "unread_pages": None, "duplicate_pages": None}
            doc.entries.append({**entry, "status": "failed", "reason": reason, "blocks": 0})
    raise Stop(reason)


def _adopt(doc, accepted):
    for blocks in accepted:
        for block in blocks:
            doc.blocks.append(block)
            if doc.emit:
                doc.emit(block)


def _finish(stop, doc):
    """판독 결과의 (status, reason). ok는 모든 내용을 검사해 근거로 쓸 수 있는 글자로 읽었을 때만이다. 문서(ZIP) 안
    항목을 검사하지 못했거나(zip_entry_unverified), 그림 속 글자를 읽지 못했거나(picture_text_unread), OCR한 쪽·그림에서
    쓸 만한 줄을 얻지 못했으면(ocr_unusable) partial이고, 글자 없는 그림 블록만 있으면 읽은 것으로 치지 않는다."""
    reason = stop.reason if stop else doc.reason
    if not stop and doc.stats.get("tool_output_truncated"):
        reason = "tool_output_limit"  # 도구 출력이 상한에서 잘렸다(뒤의 OCR 누락 사유가 덮지 않게. 누락 쪽은 unread_pages)
    if stop and stop.status:
        return stop.status, reason
    text = any(block["text"] for block in doc.blocks)
    unread = any(count for key, count in doc.stats.items() if key.startswith("pictures_unread_"))
    if not reason:
        if doc.stats.get("zip_unreadable_entries"):  # 문서 안에 검사하지 못한 항목이 있다(글자가 없어도 no_text보다 먼저)
            return ("partial" if text else "unsupported"), "zip_entry_unverified"
        if text and unread:
            return "partial", "picture_text_unread"
        if text and any(quality["nothing_usable"] for quality in doc.ocr_quality):
            return "partial", "ocr_unusable"
        if text:
            return "ok", None
        if doc.stats.get("pictures_unread_model"):
            return "unsupported", "ocr_model_missing"  # 그림만 든 문서인데 OCR 모델이 없다
        if unread:
            return "unsupported", "picture_text_unread"
        return "unsupported", "no_text"  # 읽었지만 글자가 없다
    if text:
        return "partial", reason
    if reason == "timeout":
        return "timeout", reason
    return ("unsupported" if reason == "ocr_model_missing" else "failed"), reason


def read_isolated(path, name=None, seconds=DEFAULT_SECONDS):
    """하위 프로세스에서 판독한다. 출력은 줄 단위로 상한을 지키며 받고, 시간을 넘기면 프로세스 묶음
    (pdftoppm·tesseract 포함)을 끄고 받은 블록까지 남긴다."""
    path = Path(path).resolve()
    name = _clean(name or path.name)
    command = [sys.executable, "-I", str(WORKER), str(path), name, str(seconds)]
    # 작업자·도구의 임시 파일은 부모가 data/private 아래 만든 작업 폴더에만 두고, 묶음을 끈 뒤 부모가 지운다
    job = tempfile.mkdtemp(prefix="reading-job-", dir=base.work_root())
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True,
                                   env={**os.environ, "TMPDIR": job, "MYAI_READING_WORK": job})
    except BaseException:
        shutil.rmtree(job, ignore_errors=True)  # 작업자를 띄우지 못해도 작업 폴더를 남기지 않는다
        raise
    expired = threading.Event()

    def kill():
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):  # macOS는 좀비만 남은 묶음에 EPERM을 낸다
            pass

    def expire():
        expired.set()
        kill()

    timer = threading.Timer(seconds + GRACE_SECONDS, expire)
    timer.start()
    blocks, result, size, reason = [], None, 0, None
    try:
        for line in iter(lambda: process.stdout.readline(OUTPUT_LIMIT + 1), b""):
            size += len(line)
            if size > OUTPUT_LIMIT or len(blocks) > base.MAX_BLOCKS:
                reason = "output_limit"
                kill()
                break
            try:
                item = json.loads(line)
            except ValueError:
                kill()  # 끊긴 마지막 줄
                break
            if "block" in item:
                blocks.append(item["block"])
            elif "result" in item:
                result = item["result"]
    finally:
        timer.cancel()
        try:
            kill()  # 작업자가 끝나도 남은 도구가 있으면 묶음째 끈 뒤 기다린다
            process.stdout.close()
            process.wait()
        finally:
            shutil.rmtree(job, ignore_errors=True)
    if result is None:
        # 부모는 해시·서식 신호를 다시 계산하지 않는다(시간·크기 상한 밖에서 도는 일이 없게)
        with path.open("rb") as stream:
            result = _shell(name, os.fstat(stream.fileno()).st_size, stream.read(4096))
        reason = reason or ("timeout" if expired.is_set() else f"worker_exit_{process.returncode}")
        text = any(block.get("text") for block in blocks)
        result.update(status="partial" if text else ("timeout" if reason == "timeout" else "failed"), reason=reason)
    result["blocks"] = blocks
    return result
