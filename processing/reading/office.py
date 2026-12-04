"""ZIP 계열(HWPX·DOCX·XLSX) 판독. ACAREER DocumentWorker의 ZIP·HWPX 검사를 Python으로 옮겼다."""
import io
import re
import zipfile
import zlib
from collections import Counter
from datetime import date, datetime, timedelta

from . import base
from .base import Stop, local, parse_xml

_EXECUTABLE = re.compile(r".*\.(exe|dll|com|scr|bat|cmd|ps1|msi|jar|sh|js|vbs)$")
_ZIP_ERRORS = (zipfile.BadZipFile, OSError, EOFError, NotImplementedError, zlib.error)


def open_zip(data, doc):
    """항목 이름·개수·암호를 검사하고, 매크로·실행 파일은 표시만 남긴다(판독기는 실행하지 않는다)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = archive.infolist()
    except (zipfile.BadZipFile, ValueError):
        raise Stop("zip_malformed") from None
    if len(infos) > 10_000:
        raise Stop("zip_entry_limit")
    names = set()
    for info in infos:
        name = info.filename
        if name in names or name.startswith("/") or "\\" in name or ".." in name.split("/"):
            raise Stop("zip_malformed")
        names.add(name)
        if info.flag_bits & 0x1:
            raise Stop("zip_encrypted_entry", "encrypted")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise Stop("zip_compression")  # bzip2·lzma는 zipfile이 출력 크기를 제한하지 못한다
        lower = name.lower()
        if "vbaproject" in lower or lower in ("vba", "_vba_project_cur") or "macros" in lower:
            doc.flags.add("macro")
        if not lower.startswith("scripts/") and not info.is_dir():
            # 선언 크기를 믿지 않고 앞 4바이트만 풀어 실행 파일 머리를 본다.
            try:
                with archive.open(info) as stream:
                    head = stream.read(4)
            except _ZIP_ERRORS:
                raise Stop("zip_malformed") from None
            if _EXECUTABLE.match(lower) or head[:2] == b"MZ" or head == b"\x7fELF":
                doc.flags.add("embedded_executable")
    return archive, names


def read_entry(archive, name, budget):
    """64KiB씩 풀면서 상한·예산을 먼저 세고 모은다(선언 크기는 믿지 않는다)."""
    chunks, total = [], 0
    try:
        with archive.open(name) as stream:
            while chunk := stream.read(64 * 1024):
                total += len(chunk)
                if total > base.ENTRY_LIMIT:
                    raise Stop("entry_size_limit")
                budget.take(len(chunk))
                chunks.append(chunk)
    except _ZIP_ERRORS:
        raise Stop("zip_malformed") from None
    return b"".join(chunks)


def zip_format(archive, names):
    if "mimetype" in names:
        try:
            with archive.open("mimetype") as stream:
                if stream.read(64).strip() == b"application/hwp+zip":
                    return "hwpx"
        except _ZIP_ERRORS:
            raise Stop("zip_malformed") from None
    if "word/document.xml" in names:
        return "docx"
    if "xl/workbook.xml" in names:
        return "xlsx"
    return "zip"


# --- HWPX -------------------------------------------------------------------

HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
HH = "{http://www.hancom.co.kr/hwpml/2011/head}"
_TRIVIA = r"(?:[ \t\r\n]|//[^\r\n  ]*(?:\r\n?|\n|\Z)|/\*(?:[^*]|\*(?!/))*\*/)*"
_EMPTY_FUNCTIONS = re.compile(r"\A" + _TRIVIA + r"(?:function[ \t\r\n]+[A-Za-z_$][A-Za-z0-9_$]*[ \t\r\n]*\([ \t\r\n]*\)"
                              + _TRIVIA + r"\{" + _TRIVIA + r"\}" + _TRIVIA + r")*\Z")
ALIASES = "varDocuments=XHwpDocuments;varDocument=Documents.Active_XHwpDocument;"
_SCRIPT_NAMES = {"scripts/headerscripts", "scripts/headerscripts.js", "scripts/sourcescripts", "scripts/sourcescripts.js"}
_CONTAINERS = {"header": "header", "footer": "footer", "footNote": "footnote", "endNote": "endnote", "drawText": "shape"}


def _hwpx_script_active(name, data):
    """한글 기본 서식의 빈 스크립트(문서 별칭·빈 이벤트 함수)만 비활성으로 본다."""
    lower = name.lower()
    if len(data) > 65536 or lower not in _SCRIPT_NAMES:
        return True
    try:
        text = data.decode("utf-16-le").removeprefix("﻿")
    except UnicodeDecodeError:
        return True
    if "headerscripts" in lower:
        return re.sub(r"[ \t\r\n]", "", text) != ALIASES
    return not _EMPTY_FUNCTIONS.match(text)


def read_hwpx(archive, names, doc, budget):
    manifest = "META-INF/manifest.xml"
    if manifest in names and b"encryption-data" in read_entry(archive, manifest, budget):
        raise Stop("hwpx_password", "encrypted")
    for name in sorted(names):
        if name.lower().startswith("scripts/") and _hwpx_script_active(name, read_entry(archive, name, budget)):
            doc.flags.add("active_script")
    if "Contents/content.hpf" in names:
        for item in parse_xml(read_entry(archive, "Contents/content.hpf", budget)).iter():
            kind = (item.get("media-type") or "").lower()
            if local(item.tag) == "item" and (item.get("id") in ("headersc", "sourcesc") or "javascript" in kind
                                              or "ecmascript" in kind):
                if (item.get("href") or "").lower() not in _SCRIPT_NAMES:
                    doc.flags.add("active_script")
    auto = set()
    if "Contents/header.xml" in names:
        for shape in parse_xml(read_entry(archive, "Contents/header.xml", budget)).iter(HH + "paraPr"):
            heading = shape.find(HH + "heading")
            if heading is not None and heading.get("type") in ("NUMBER", "OUTLINE"):
                auto.add(shape.get("id"))
    sections = sorted((int(m[1]), m[0]) for n in names if (m := re.fullmatch(r"Contents/section(\d{1,6})\.xml", n)))
    if not sections:
        raise Stop("hwpx_no_section")
    for number, (_, name) in enumerate(sections, 1):
        doc.check_time()
        doc.stats["sections"] += 1
        doc.outline.clear()  # 구역이 바뀌면 앞 구역의 번호를 물려주지 않는다
        ordinal = 0
        for paragraph in parse_xml(read_entry(archive, name, budget)):
            if paragraph.tag != HP + "p":
                continue
            ordinal += 1
            location = {"section": number, "paragraph": ordinal}
            doc.add("paragraph", _hwpx_text(paragraph), location, auto=paragraph.get("paraPrIDRef") in auto)
            _hwpx_objects(paragraph, location, doc)


def _hwpx_text(paragraph):
    """문단 바로 아래 run의 글자만 모은다. 표·글상자 안 글자는 따로 블록이 된다."""
    parts = []
    for run in paragraph.findall(HP + "run"):
        for text in run.findall(HP + "t"):
            parts.append(text.text or "")
            for child in text:
                name = local(child.tag)
                parts.append({"tab": "\t", "lineBreak": "\n", "nbSpace": " ", "fwSpace": " ", "hyphen": "-"}.get(name, ""))
                parts.append(child.tail or "")
    return "".join(parts)


def _hwpx_objects(element, anchor, doc, container=None, counts=None):
    """문단(칸) 안의 표·글상자·머리말·각주. 같은 종류 컨테이너는 container_index로 구별한다."""
    counts = Counter() if counts is None else counts
    for child in element:
        name = local(child.tag)
        if name in ("t", "hiddenComment"):  # 숨은 설명은 화면에 보이지 않는다
            continue
        if name == "tbl":
            _hwpx_table(child, anchor, doc)
        elif name == "subList":
            kind = container or "other"
            counts[kind] += 1
            for index, paragraph in enumerate(child.findall(HP + "p"), 1):
                location = {**anchor, "container": kind, "container_index": counts[kind], "container_paragraph": index}
                doc.add("paragraph", _hwpx_text(paragraph), location, track=False)
                _hwpx_objects(paragraph, location, doc)
        else:
            _hwpx_objects(child, anchor, doc, _CONTAINERS.get(name, container), counts)


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _hwpx_table(table, anchor, doc):
    doc.tables += 1
    number = doc.tables
    for caption in table.findall(HP + "caption"):
        for index, paragraph in enumerate(caption.iter(HP + "p"), 1):
            location = {**anchor, "table": number, "container": "caption", "container_paragraph": index}
            doc.add("paragraph", _hwpx_text(paragraph), location, track=False)
    for row in table.findall(HP + "tr"):
        for cell in row.findall(HP + "tc"):
            address = cell.find(HP + "cellAddr")
            span = cell.find(HP + "cellSpan")
            address = {} if address is None else address.attrib
            span = {} if span is None else span.attrib
            row_no, col_no = _number(address.get("rowAddr")), _number(address.get("colAddr"))
            location = {**anchor, "table": number, "row": None if row_no is None else row_no + 1,
                        "col": None if col_no is None else col_no + 1,
                        "row_span": _number(span.get("rowSpan")), "col_span": _number(span.get("colSpan"))}
            sub = cell.find(HP + "subList")
            paragraphs = [] if sub is None else sub.findall(HP + "p")
            _cell(doc, "\n".join(_hwpx_text(p).strip() for p in paragraphs), location)
            counts = Counter()  # 칸 안 여러 문단의 각주·글상자는 칸 단위로 센다
            for paragraph in paragraphs:
                _hwpx_objects(paragraph, location, doc, counts=counts)


def _cell(doc, text, location):
    text = "\n".join(line for line in text.split("\n") if line.strip())
    doc.stats["table_cells"] += 1
    if not text.strip():
        doc.stats["empty_table_cells"] += 1
    doc.add("table_cell", text, location, track=False)


# --- DOCX -------------------------------------------------------------------

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"


def read_docx(archive, names, doc, budget):
    body = parse_xml(read_entry(archive, "word/document.xml", budget)).find(W + "body")
    if body is None:
        raise Stop("docx_no_body")
    ordinal = 0
    for element in _docx_blocks(body):
        if element.tag == W + "p":
            ordinal += 1
            pr = element.find(W + "pPr")
            doc.add("paragraph", _docx_text(element), {"paragraph": ordinal},
                    auto=pr is not None and pr.find(W + "numPr") is not None)
        else:
            _docx_table(element, {"after_paragraph": ordinal}, doc)


def _docx_blocks(container):
    """본문·칸의 문단과 표를 순서대로 낸다. 내용 컨트롤(sdt)은 풀어서 본다."""
    for child in container:
        if child.tag in (W + "p", W + "tbl"):
            yield child
        elif child.tag in (W + "sdt", W + "sdtContent", W + "customXml"):
            yield from _docx_blocks(child)


def _docx_text(element):
    parts = []
    for child in element:
        tag = child.tag
        if tag in (MC + "Fallback", W + "pPr", W + "tbl", W + "delText"):  # Fallback은 Choice의 사본
            continue
        if tag == W + "t":
            parts.append(child.text or "")
        elif tag == W + "tab":
            parts.append("\t")
        elif tag in (W + "br", W + "cr"):
            parts.append("\n")
        else:
            parts.append(_docx_text(child))
    return "".join(parts)


def _docx_table(table, anchor, doc):
    doc.tables += 1
    number = doc.tables
    for row_no, row in enumerate(table.findall(W + "tr"), 1):
        col = 1
        for cell in row.findall(W + "tc"):
            pr = cell.find(W + "tcPr")
            span = pr.find(W + "gridSpan") if pr is not None else None
            span = _number(span.get(W + "val")) if span is not None else 1
            merge = pr.find(W + "vMerge") if pr is not None else None
            location = {**anchor, "table": number, "row": row_no, "col": col, "col_span": span or 1}
            items = list(_docx_blocks(cell))
            text = "\n".join(_docx_text(p).strip() for p in items if p.tag == W + "p")
            if merge is None or merge.get(W + "val") == "restart":  # 세로 병합의 이어지는 칸은 세지 않는다
                _cell(doc, text, location)
            for nested in items:
                if nested.tag == W + "tbl":
                    _docx_table(nested, location, doc)
            col += span or 1


# --- XLSX -------------------------------------------------------------------

S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def read_xlsx(archive, names, doc, budget):
    book = parse_xml(read_entry(archive, "xl/workbook.xml", budget))
    targets = {}
    if "xl/_rels/workbook.xml.rels" in names:
        for rel in parse_xml(read_entry(archive, "xl/_rels/workbook.xml.rels", budget)).findall(PKG + "Relationship"):
            targets[rel.get("Id")] = rel.get("Target") or ""
    shared = []
    if "xl/sharedStrings.xml" in names:
        for item in parse_xml(read_entry(archive, "xl/sharedStrings.xml", budget)).findall(S + "si"):
            shared.append(_xlsx_string(item))
    dates = _date_styles(archive, names, budget)
    props = book.find(S + "workbookPr")
    epoch = date(1904, 1, 1) if props is not None and props.get("date1904") in ("1", "true") else date(1899, 12, 30)
    sheets = book.find(S + "sheets")
    for sheet in [] if sheets is None else sheets.findall(S + "sheet"):
        doc.check_time()
        target = targets.get(sheet.get(REL + "id"), "")
        path = target.lstrip("/") if target.startswith("/") else "xl/" + target
        if path not in names:
            doc.reason = "xlsx_missing_sheet"
            continue
        doc.stats["sheets"] += 1
        name = sheet.get("name")
        hidden = sheet.get("state") in ("hidden", "veryHidden")
        data = parse_xml(read_entry(archive, path, budget)).find(S + "sheetData")
        row_no = 0
        for row in [] if data is None else data.findall(S + "row"):
            row_no = _number(row.get("r")) or row_no + 1
            col_no = 0
            for cell in row.findall(S + "c"):
                ref = cell.get("r") or ""
                match = re.fullmatch(r"([A-Z]{1,3})(\d+)", ref)
                col_no = _column(match[1]) if match else col_no + 1
                text, raw = _xlsx_value(cell, shared, dates, epoch)
                location = {"sheet": name, "cell": f"{_letters(col_no)}{row_no}"}
                if hidden:
                    location["hidden"] = True
                if raw is None:
                    doc.add("sheet_cell", text, location, track=False)
                else:
                    doc.add("sheet_cell", text, location, track=False, raw=raw)


def _xlsx_string(item):
    # 윗주(rPh)는 제외하고 본문 글자만 모은다.
    return "".join(t.text or "" for t in [*item.findall(S + "t"), *item.findall(f"{S}r/{S}t")])


def _xlsx_value(cell, shared, dates, epoch):
    """보이는 값과, 날짜로 바꾼 경우의 원래 숫자를 돌려준다."""
    kind = cell.get("t")
    value = cell.find(S + "v")
    raw = None if value is None else (value.text or "")
    if kind == "inlineStr":
        item = cell.find(S + "is")
        return ("" if item is None else _xlsx_string(item)), None
    if raw is None:
        return "", None
    if kind == "s":
        index = _number(raw)
        return (shared[index] if index is not None and 0 <= index < len(shared) else ""), None
    if kind == "b":
        return ("TRUE" if raw == "1" else "FALSE"), None
    if kind in (None, "n") and _number(cell.get("s")) in dates:
        try:
            serial = float(raw)
        except ValueError:
            return raw, None
        if 0 <= serial < 1:  # 시각만 있는 칸에는 기준일을 붙이지 않는다
            moment = datetime.min + timedelta(days=serial)
            return moment.strftime("%H:%M"), raw
        if 1 <= serial < 2958466:
            moment = datetime.combine(epoch, datetime.min.time()) + timedelta(days=serial)
            moment = moment.replace(microsecond=0)
            text = moment.date().isoformat() if serial == int(serial) else moment.isoformat(timespec="minutes")
            return text, raw
    return raw, None


def _date_styles(archive, names, budget):
    """날짜·시각 서식을 쓰는 cellXfs 번호. 내장 14~22·27~36·45·47·50~58(한국어 로캘 포함)과 y·m·d·h·s가 든 사용자 서식.
    [h]·[m]·[s] 경과 시간(내장 46 포함)은 날짜가 아니다."""
    if "xl/styles.xml" not in names:
        return set()
    styles = parse_xml(read_entry(archive, "xl/styles.xml", budget))
    custom = {}
    formats = styles.find(S + "numFmts")
    for item in [] if formats is None else formats.findall(S + "numFmt"):
        raw = item.get("formatCode") or ""
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", raw).lower()
        elapsed = re.search(r"\[(h+|m+|s+)\]", raw, re.I)
        custom[_number(item.get("numFmtId"))] = bool(re.search(r"[ymdhs]", code)) and not elapsed
    builtin = set(range(14, 23)) | set(range(27, 37)) | {45, 47} | set(range(50, 59))
    xfs = styles.find(S + "cellXfs")
    result = set()
    for index, xf in enumerate([] if xfs is None else xfs.findall(S + "xf")):
        fmt = _number(xf.get("numFmtId"))
        if fmt in builtin or custom.get(fmt):
            result.add(index)
    return result


def _column(letters):
    number = 0
    for char in letters:
        number = number * 26 + ord(char) - 64
    return number


def _letters(number):
    out = ""
    while number > 0:
        number, rest = divmod(number - 1, 26)
        out = chr(65 + rest) + out
    return out
