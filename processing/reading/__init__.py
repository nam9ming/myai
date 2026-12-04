"""공지 첨부 판독기: 신뢰할 수 없는 첨부에서 문단·표 칸을 위치와 함께 꺼낸다.

`read_attachment`는 현재 프로세스에서 읽고, `read_isolated`는 시간 상한이 있는 하위 프로세스에서 읽는다.
원본 바이트는 읽기만 하며 바꾸지 않는다.
"""
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from . import base, hwp, office, pdf
from .base import Budget, Doc, Stop

DEFAULT_SECONDS = 300
GRACE_SECONDS = 5  # 하위 판독이 스스로 부분 결과를 내고 멈출 여유
WORKER = Path(__file__).with_name("worker.py")
_EXTENSIONS = {"hwpx": "hwpx", "hwp": "hwp", "pdf": "pdf", "docx": "docx", "xlsx": "xlsx",
               "png": "image", "jpg": "image", "jpeg": "image"}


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
    return "unknown"


def _shell(path, name):
    """결과 머리. 해시는 상한을 넘는 파일도 끝까지 스트리밍으로 계산한다."""
    with path.open("rb") as stream:
        head = stream.read(1024)
        stream.seek(0)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"reader_version": base.READER_VERSION,
            "file": {"name": name, "bytes": path.stat().st_size, "sha256": digest},
            "format": sniff(head), "status": None, "reason": None, "flags": [], "stats": {},
            "form": base.form_signals([], {})}


def read_attachment(path, name=None, seconds=DEFAULT_SECONDS, emit=None):
    path = Path(path).resolve()
    name = name or path.name
    if not path.is_file():
        raise FileNotFoundError(path)
    result = _shell(path, name)
    if result["file"]["bytes"] > base.MAX_FILE_BYTES:
        result.update(status="failed", reason="file_size_limit", blocks=[])
        return result
    data = path.read_bytes()
    doc = Doc(time.monotonic() + seconds, emit)
    budget = Budget()
    stop = None
    try:
        kind = result["format"]
        if kind == "zip":
            archive, names = office.open_zip(data, doc)
            kind = result["format"] = office.zip_format(archive, names)
            reader = {"hwpx": office.read_hwpx, "docx": office.read_docx, "xlsx": office.read_xlsx}.get(kind)
            if reader is None:
                raise Stop("zip_unknown", "unsupported")
            reader(archive, names, doc, budget)
        elif kind == "ole":
            cfb = hwp.Compound(data, budget)
            kind = result["format"] = hwp.ole_format(cfb)
            if kind == "ooxml_encrypted":
                raise Stop("office_password", "encrypted")
            if kind != "hwp":
                raise Stop(f"{kind}_unsupported", "unsupported")
            hwp.read_hwp(cfb, doc, budget)
        elif kind == "pdf":
            pdf.read_pdf(path, doc)
        elif kind == "image":
            pdf.read_image(path, data, doc)
        else:
            raise Stop(f"{kind}_unsupported", "unsupported")
    except Stop as error:
        stop = error
    except Exception as error:  # 손상 파일이 표준 라이브러리 안에서 낸 오류도 결과로 남긴다
        stop = Stop(f"error:{type(error).__name__}")
    extension = Path(name).suffix.lower().lstrip(".")
    if extension in _EXTENSIONS and _EXTENSIONS[extension] != result["format"]:
        doc.flags.add("extension_mismatch")
    result.update(status=_status(stop, doc), reason=stop.reason if stop else doc.reason,
                  flags=sorted(doc.flags), stats=dict(doc.stats), form=base.form_signals(doc.blocks, doc.stats),
                  blocks=doc.blocks)
    return result


def _status(stop, doc):
    reason = stop.reason if stop else doc.reason
    if stop and stop.status:
        return stop.status
    if not reason:
        return "ok"
    if doc.blocks:
        return "partial"
    if reason == "timeout":
        return "timeout"
    return "unsupported" if reason == "ocr_model_missing" else "failed"


def read_isolated(path, name=None, seconds=DEFAULT_SECONDS):
    """하위 프로세스에서 판독한다. 시간을 넘기면 프로세스 묶음을 끄고 받은 블록까지 남긴다."""
    path = Path(path).resolve()
    name = name or path.name
    command = [sys.executable, "-I", str(WORKER), str(path), name, str(seconds)]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    killed = False
    try:
        out, _ = process.communicate(timeout=seconds + GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        out, _ = process.communicate()
        killed = True
    blocks, result = [], None
    for line in out.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            break  # 끊긴 마지막 줄
        if "block" in item:
            blocks.append(item["block"])
        elif "result" in item:
            result = item["result"]
    if result is None:
        result = _shell(path, name)
        reason = "timeout" if killed else f"worker_exit_{process.returncode}"
        result.update(status="partial" if blocks else ("timeout" if killed else "failed"), reason=reason,
                      form=base.form_signals(blocks, {}))
    result["blocks"] = blocks
    return result
