"""ZIP 계열(HWPX·DOCX·XLSX) 판독. ACAREER DocumentWorker의 ZIP·HWPX 검사를 Python으로 옮겼다."""
import io
import re
import zipfile
import zlib
from collections import Counter
from datetime import date, datetime, timedelta

from . import base, pdf
from .base import Stop, box_heading, local, parse_xml

_EXECUTABLE = re.compile(r".*\.(exe|dll|com|scr|bat|cmd|ps1|msi|jar|sh|js|vbs)$")
_ZIP_ERRORS = (zipfile.BadZipFile, OSError, EOFError, NotImplementedError, zlib.error)


_CENTRAL_LIMIT = 8 * 1024 * 1024  # 중앙 디렉터리 크기(항목 1만 개 × 이름 수백 바이트)


def central_directory(data):
    """EOCD(필요하면 zip64)에서 항목 수·중앙 디렉터리 크기를 읽는다. ZipFile이 목록 전체를 만들기 전에 검사한다."""
    at = data.rfind(b"PK\x05\x06", max(0, len(data) - 65_557))
    if at < 0 or at + 22 > len(data):
        raise Stop("zip_malformed")
    entries, size = int.from_bytes(data[at + 10:at + 12], "little"), int.from_bytes(data[at + 12:at + 16], "little")
    if entries == 0xFFFF or size == 0xFFFFFFFF:  # zip64: 로케이터가 가리키는 zip64 EOCD를 본다
        locator = at - 20
        if locator < 0 or data[locator:locator + 4] != b"PK\x06\x07":
            raise Stop("zip_malformed")
        record = int.from_bytes(data[locator + 8:locator + 16], "little")
        if record + 56 > len(data) or data[record:record + 4] != b"PK\x06\x06":
            raise Stop("zip_malformed")
        entries = int.from_bytes(data[record + 32:record + 40], "little")
        size = int.from_bytes(data[record + 40:record + 48], "little")
    return entries, size


def open_zip(data, doc, budget):
    """항목 이름·개수·암호·압축 방식을 검사하고, 매크로·실행 파일은 표시만 남긴다(판독기는 실행하지 않는다)."""
    entries, size = central_directory(data)
    if size > _CENTRAL_LIMIT:
        raise Stop("zip_entry_limit")
    budget.take_entries(entries)  # 묶음 안 문서까지 항목 수 예산을 함께 쓴다
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = archive.infolist()
    except (zipfile.BadZipFile, ValueError):
        raise Stop("zip_malformed") from None
    if len(infos) != entries:
        raise Stop("zip_malformed")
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
            # 선언 크기를 믿지 않고 앞 4바이트만 풀어 실행 파일 머리를 본다. zipfile은 한 번에
            # 최대 4KiB를 풀어 두므로 그만큼을 실제 판독과 같은 예산에서 뺀다.
            budget.take(4096)  # 선언 크기(file_size)는 믿지 않는다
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


def zip_format(archive, names, budget):
    if "mimetype" in names:
        budget.take(64)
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
HC = "{http://www.hancom.co.kr/hwpml/2011/core}"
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
    binaries = {}  # 그림 참조 id → BinData 경로
    if "Contents/content.hpf" in names:
        for item in parse_xml(read_entry(archive, "Contents/content.hpf", budget)).iter():
            if local(item.tag) == "item" and (item.get("href") or "").startswith("BinData/"):
                binaries[item.get("id")] = item.get("href")
            kind = (item.get("media-type") or "").lower()
            if local(item.tag) == "item" and (item.get("id") in ("headersc", "sourcesc") or "javascript" in kind
                                              or "ecmascript" in kind):
                if (item.get("href") or "").lower() not in _SCRIPT_NAMES:
                    doc.flags.add("active_script")
    auto, fills = set(), {}
    if "Contents/header.xml" in names:
        header = parse_xml(read_entry(archive, "Contents/header.xml", budget))
        for shape in header.iter(HH + "paraPr"):
            heading = shape.find(HH + "heading")
            if heading is not None and heading.get("type") in ("NUMBER", "OUTLINE"):
                auto.add(shape.get("id"))
        for fill in header.iter(HH + "borderFill"):  # 표 칸 배경을 그림으로 채운 경우
            image = fill.find(f".//{HC}img")
            if image is not None:
                fills[fill.get("id")] = image.get("binaryItemIDRef")
    doc.media = {"archive": archive, "names": names, "budget": budget, "binaries": binaries, "fills": fills,
                 "seen": set()}
    sections = sorted((int(m[1]), m[0]) for n in names if (m := re.fullmatch(r"Contents/section(\d{1,6})\.xml", n)))
    if not sections:
        raise Stop("hwpx_no_section")
    for number, (_, name) in enumerate(sections, 1):
        doc.check_time()
        doc.stats["sections"] += 1
        doc.reset()  # 구역이 바뀌면 앞 구역의 번호를 물려주지 않는다
        ordinal = 0
        for paragraph in parse_xml(read_entry(archive, name, budget)):
            if paragraph.tag != HP + "p":
                continue
            ordinal += 1
            location = {"section": number, "paragraph": ordinal}
            doc.add("paragraph", _hwpx_text(paragraph), location, auto=paragraph.get("paraPrIDRef") in auto,
                    **({"page_break": True} if paragraph.get("pageBreak") == "1" else {}))
            _hwpx_objects(paragraph, location, doc)
    doc.reset()
    doc.form = None  # 문서 끝 그림이 마지막 문단의 번호·서식 구간을 물려받지 않게
    for reference, href in binaries.items():  # 위치를 잇지 못한 그림(그리기 개체 채우기 등). OLE 개체는 제외
        if href not in doc.media["seen"] and not href.lower().endswith(".ole"):
            _hwpx_picture(doc, {"unplaced": True}, reference, None)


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
        elif name == "pic":
            image = child.find(f".//{HC}img")
            size = child.find(HP + "sz")
            _hwpx_picture(doc, anchor, None if image is None else image.get("binaryItemIDRef"),
                          None if size is None else (size.get("width"), size.get("height")))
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


def _hwpx_picture(doc, location, reference, size):
    media = doc.media or {}
    href = media.get("binaries", {}).get(reference)
    media.get("seen", set()).add(href)
    data = read_entry(media["archive"], href, media["budget"]) if href and href in media.get("names", ()) else None
    pdf.picture(doc, location, href or reference, data, base.hwp_size(*size) if size else None)


def _hwpx_table(table, anchor, doc):
    doc.tables += 1
    number = doc.tables
    for caption in table.findall(HP + "caption"):
        for index, paragraph in enumerate(caption.iter(HP + "p"), 1):
            location = {**anchor, "table": number, "container": "caption", "container_paragraph": index}
            doc.add("paragraph", _hwpx_text(paragraph), location, track=False)
    cells = []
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
            cells.append((location, "\n".join(_hwpx_text(p).strip() for p in paragraphs), paragraphs,
                          (doc.media or {}).get("fills", {}).get(cell.get("borderFillIDRef"))))
    box_heading(doc, [(loc["row"], loc["col"], text) for loc, text, _, _ in cells])
    for location, text, paragraphs, fill in cells:
        _cell(doc, text, location)
        if fill:
            _hwpx_picture(doc, location, fill, None)  # 칸 배경 그림(도면·포스터 등)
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
        if tag == W + "r" and _hidden(child):
            continue  # 숨김 글자(w:vanish)는 화면에 보이지 않는다
        if tag == W + "t":
            parts.append(child.text or "")
        elif tag == W + "tab":
            parts.append("\t")
        elif tag in (W + "br", W + "cr"):
            parts.append("\n")
        else:
            parts.append(_docx_text(child))
    return "".join(parts)


def _hidden(run):
    pr = run.find(W + "rPr")
    vanish = None if pr is None else pr.find(W + "vanish")
    return vanish is not None and vanish.get(W + "val") not in ("0", "false", "off")


def _docx_table(table, anchor, doc):
    doc.tables += 1
    number = doc.tables
    for row_no, row in enumerate(table.findall(W + "tr"), 1):
        before = row.find(f"{W}trPr/{W}gridBefore")
        col = 1 + max(0, (_number(before.get(W + "val")) or 0) if before is not None else 0)  # 행 앞 생략 열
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
                location = {"sheet": name, "cell": ref if match else f"{_letters(col_no)}{row_no}"}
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
    style = dates.get(_number(cell.get("s")))
    if kind in (None, "n") and style:
        try:
            serial = float(raw)
        except ValueError:
            return raw, None
        if not 0 <= serial < 2958466:
            return raw, None
        clock = (datetime.min + timedelta(days=serial % 1)).replace(microsecond=0).strftime("%H:%M")
        if style == "time" or serial < 1:  # 시각 서식이거나 시각만 있는 칸에는 날짜를 붙이지 않는다
            return clock, raw
        day = (datetime.combine(epoch, datetime.min.time()) + timedelta(days=serial)).date().isoformat()
        return (f"{day}T{clock}" if style == "datetime" else day), raw
    return raw, None


_BUILTIN_TIME = {"date": set(range(14, 18)) | set(range(27, 37)) | set(range(50, 59)),
                 "time": set(range(18, 22)) | {45, 47}, "datetime": {22}}


def _date_styles(archive, names, budget):
    """cellXfs 번호별 서식 종류(date·time·datetime). 내장 14~22·27~36·45·47·50~58(한국어 로캘 포함)과
    y·m·d·h·s가 든 사용자 서식. [h]·[m]·[s] 경과 시간(내장 46 포함)은 날짜·시각이 아니다."""
    if "xl/styles.xml" not in names:
        return {}
    styles = parse_xml(read_entry(archive, "xl/styles.xml", budget))
    custom = {}
    formats = styles.find(S + "numFmts")
    for item in [] if formats is None else formats.findall(S + "numFmt"):
        raw = item.get("formatCode") or ""
        code = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", raw).lower()
        if re.search(r"\[(h+|m+|s+)\]", raw, re.I):
            continue  # 경과 시간
        has_date = bool(re.search(r"[yd]", code)) or ("m" in code and not re.search(r"[hs]", code))
        has_time = bool(re.search(r"[hs]", code))
        if has_date or has_time:
            custom[_number(item.get("numFmtId"))] = "datetime" if has_date and has_time else ("date" if has_date else "time")
    xfs = styles.find(S + "cellXfs")
    result = {}
    for index, xf in enumerate([] if xfs is None else xfs.findall(S + "xf")):
        fmt = _number(xf.get("numFmtId"))
        kind = custom.get(fmt) or next((name for name, ids in _BUILTIN_TIME.items() if fmt in ids), None)
        if kind:
            result[index] = kind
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
