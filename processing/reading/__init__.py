"""공지 첨부 판독기: 신뢰할 수 없는 첨부에서 문단·표 칸을 위치와 함께 꺼낸다.

`read_attachment`는 현재 프로세스에서 읽고, `read_isolated`는 시간 상한이 있는 하위 프로세스에서 읽는다.
원본 바이트는 읽기만 하며 바꾸지 않는다.
"""
import codecs
import hashlib
import json
import os
import re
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
# ZIP 묶음에서 한 항목이 이 사유로 멈추면 묶음 전체를 멈춘다(공유 상한·중첩).
_BUNDLE_FATAL = {"timeout", "expansion_limit", "text_limit", "block_limit", "zip_nested"}


def sniff(data):
    """확장자가 아니라 파일 머리로 형식을 정한다. ZIP·OLE는 안을 열어 다시 나눈다."""
    if b"%PDF-" in data[:1024]:
        return "pdf"
    if data.startswith(b"PK\x03\x04"):
        return "zip"
    if data.startswith(hwp.OLE_MAGIC):
        return "ole"
    if data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff"):
        return "image"
    if data.startswith(b"HWP Document File"):
        return "hwp3"
    if data.lstrip()[:1] == b"<" and b"<HWPML" in data[:4096]:
        return "hwpml"  # 한글 XML 문서(.hml)
    if re.match(rb"(?:\xef\xbb\xbf)?\s*(?:<!doctype\s+html|<html)", data[:1024], re.I):
        return "html"  # 첨부 대신 받은 웹 화면(오류·로그인 안내 등)
    return "text" if _is_text(data[:4096]) else "unknown"


def _is_text(head):
    """UTF-8로 읽히고 널·제어 문자가 없는 평문인지. 머리 끝에서 잘린 다바이트 글자는 허용한다."""
    if b"\0" in head:
        return False
    try:
        text = codecs.getincrementaldecoder("utf-8")().decode(head)
    except UnicodeDecodeError:
        return False
    return bool(text.strip()) and not any(ord(c) < 32 and c not in "\t\r\n\f" for c in text)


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


def _shell(path, name):
    """결과 머리. 해시는 상한을 넘는 파일도 끝까지 스트리밍으로 계산한다."""
    with path.open("rb") as stream:
        head = stream.read(2048)
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"reader_version": base.READER_VERSION,
            "file": {"name": name, "bytes": path.stat().st_size, "sha256": digest},
            "format": sniff(head), "status": None, "reason": None, "flags": [], "stats": {},
            "form": base.form_signals([], {}), "entries": None}


def read_attachment(path, name=None, seconds=DEFAULT_SECONDS, emit=None):
    path = Path(path).resolve()
    name = _clean(name or path.name)
    if not path.is_file():
        raise FileNotFoundError(path)
    result = _shell(path, name)
    if result["file"]["bytes"] > base.MAX_FILE_BYTES:
        result.update(status="failed", reason="file_size_limit", blocks=[])
        return result
    data = path.read_bytes()
    doc = Doc(time.monotonic() + seconds, emit)
    stop = None
    try:
        _read(path, data, doc, Budget())
    except Stop as error:
        stop = error
    except Exception as error:  # 손상 파일이 표준 라이브러리 안에서 낸 오류도 결과로 남긴다
        stop = Stop(f"error:{type(error).__name__}")
    if _mismatch(name, doc.format):  # 형식이 확정된 경우에만 대조한다
        doc.flags.add("extension_mismatch")
    status, reason = _finish(stop, doc)
    result.update(format=doc.format or result["format"], status=status, reason=reason, flags=sorted(doc.flags),
                  stats=dict(doc.stats), entries=doc.entries, form=base.form_signals(doc.blocks, doc.stats),
                  blocks=doc.blocks)
    return result


def _read(path, data, doc, budget, nested=False):
    """머리로 형식을 정하고 판독한다. 정한 형식은 doc.format에 남긴다(ZIP·OLE는 안을 연 뒤에)."""
    kind = sniff(data)
    if kind == "zip":
        archive, names = office.open_zip(data, doc)
        doc.format = office.zip_format(archive, names)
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
            with tempfile.TemporaryDirectory(prefix="reading-") as folder:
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
        raise Stop("zip_executable")
    doc.entries = []
    for info in archive.infolist():
        if info.is_dir():
            continue
        name = entry_name(info)
        sub = Doc(doc.deadline, doc.emit, prefix={"entry": name}, prior=len(doc.blocks))
        sub.size = doc.size
        stop = None
        try:
            _read(None, office.read_entry(archive, info.filename, budget), sub, budget, nested=True)
        except Stop as error:
            stop = error
        except Exception as error:
            stop = Stop(f"error:{type(error).__name__}")
        if _mismatch(name, sub.format):
            sub.flags.add("extension_mismatch")
        status, reason = _finish(stop, sub)
        doc.entries.append({"name": name, "format": sub.format, "status": status, "reason": reason,
                            "flags": sorted(sub.flags), "blocks": len(sub.blocks)})
        doc.blocks += sub.blocks
        doc.size = sub.size
        doc.flags |= sub.flags
        doc.stats.update(sub.stats)
        if stop and stop.reason in _BUNDLE_FATAL:
            raise stop
    if not doc.blocks and all(entry["status"] == "unsupported" for entry in doc.entries):
        raise Stop("zip_no_documents", "unsupported")  # 읽을 문서가 하나도 없는 묶음
    if any(entry["status"] != "ok" for entry in doc.entries):
        doc.reason = "entry_incomplete"


def _finish(stop, doc):
    """판독 결과의 (status, reason)."""
    reason = stop.reason if stop else doc.reason
    if stop and stop.status:
        return stop.status, reason
    if not reason:
        return ("ok", None) if doc.blocks else ("unsupported", "no_text")  # 읽었지만 글자가 없다(그림만 든 문서 등)
    if doc.blocks:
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
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    expired = threading.Event()

    def kill():
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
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
        process.stdout.close()
        process.wait()
    if result is None:
        result = _shell(path, name)
        reason = reason or ("timeout" if expired.is_set() else f"worker_exit_{process.returncode}")
        result.update(status="partial" if blocks else ("timeout" if reason == "timeout" else "failed"), reason=reason,
                      form=base.form_signals(blocks, {}))
    result["blocks"] = blocks
    return result
