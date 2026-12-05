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
    """EOCD에서 항목 수·중앙 디렉터리 크기·시작 위치를 읽는다. zipfile과 같게, EOCD 바로 앞에 zip64 로케이터가
    있으면 옛 EOCD 값과 상관없이 그 앞 zip64 기록(EOCD−76)을 쓴다."""
    at = data.rfind(b"PK\x05\x06", max(0, len(data) - 65_557))
    if at < 0 or at + 22 > len(data):
        raise Stop("zip_malformed")
    entries, size = int.from_bytes(data[at + 10:at + 12], "little"), int.from_bytes(data[at + 12:at + 16], "little")
    start = at - size
    if at >= 20 and data[at - 20:at - 16] == b"PK\x06\x07":
        record = at - 76
        if record < 0 or data[record:record + 4] != b"PK\x06\x06":
            raise Stop("zip_malformed")
        entries = int.from_bytes(data[record + 32:record + 40], "little")
        size = int.from_bytes(data[record + 40:record + 48], "little")
        start = record - size
    if start < 0:
        raise Stop("zip_malformed")
    return entries, size, start


def _count_records(data, start, size, limit):
    """중앙 디렉터리 레코드를 실제로 세며(zipfile이 목록을 만드는 방식대로) 예산을 넘으면 그 자리에서 멈춘다."""
    count, at, end = 0, start, start + size
    while at < end:
        if data[at:at + 4] != b"PK\x01\x02" or at + 46 > len(data):
            raise Stop("zip_malformed")
        count += 1
        if count > limit:
            raise Stop("zip_entry_limit")
        at += 46 + sum(int.from_bytes(data[at + k:at + k + 2], "little") for k in (28, 30, 32))
    return count


def open_zip(data, doc, budget):
    """항목 이름·개수·암호·압축 방식을 검사하고, 매크로·실행 파일은 표시만 남긴다(판독기는 실행하지 않는다).
    중앙 디렉터리가 깨지면 문서 전체를 멈추고, 항목 하나만 읽히지 않으면 그 이름을 broken으로 돌려준다
    (문서의 그림 하나가 깨져도 본문은 읽는다. 묶음 ZIP은 부르는 쪽이 거부한다)."""
    entries, size, start = central_directory(data)
    if size > _CENTRAL_LIMIT:
        raise Stop("zip_entry_limit")
    if entries > budget.entries_left:
        raise Stop("zip_entry_limit")
    # 선언 개수를 믿지 않고 ZipFile이 목록을 만들기 전에 실제 레코드를 남은 예산까지만 센다
    if _count_records(data, start, size, budget.entries_left) != entries:
        raise Stop("zip_malformed")
    budget.take_entries(entries)  # 묶음 안 문서까지 항목 수 예산을 함께 쓴다
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        infos = archive.infolist()
    except (zipfile.BadZipFile, ValueError):
        raise Stop("zip_malformed") from None
    if len(infos) != entries:
        raise Stop("zip_malformed")
    names, broken = set(), set()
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
        if _EXECUTABLE.match(lower) and not _default_script(archive, info, budget):
            doc.flags.add("embedded_executable")  # 이름만으로도 표시한다(읽지 못하는 항목이어도). 한글 빈 기본 스크립트는 아님
        if not info.is_dir():
            # 선언 크기를 믿지 않고 앞 4바이트만 풀어 실행 파일 머리를 본다. zipfile은 한 번에
            # 최대 4KiB를 풀어 두므로 그만큼을 실제 판독과 같은 예산에서 뺀다.
            budget.take(4096)  # 선언 크기(file_size)는 믿지 않는다
            try:
                with archive.open(info) as stream:
                    head = stream.read(4)
            except _ZIP_ERRORS:
                broken.add(name)  # 이 항목만 깨졌다(지역 머리·압축 데이터). 읽으려 하면 그때 zip_malformed
                head = _raw_head(data, info)  # 검사 통과로 치지 않고, 관대한 압축 프로그램이 풀 자리를 직접 본다
            if head[:2] == b"MZ" or head == b"\x7fELF":
                doc.flags.add("embedded_executable")
    return archive, names, broken


def _default_script(archive, info, budget):
    """한글이 저장할 때 넣는 빈 기본 스크립트(Scripts/sourceScripts.js 등)인지. HWPX 판독의 빈 스크립트 판정과 같다.
    64KiB를 넘거나 읽지 못하면 기본 스크립트가 아니다."""
    if info.filename.lower() not in _SCRIPT_NAMES:
        return False
    budget.take(65537)
    try:
        with archive.open(info) as stream:
            data = stream.read(65537)
    except _ZIP_ERRORS:
        return False
    return not _hwpx_script_active(info.filename, data)


def _raw_head(data, info):
    """zipfile이 지역 머리를 거부한 항목(이름 불일치·머리 서명 손상 등)도 다른 압축 프로그램은 풀 수 있다. 지역 머리의
    이름·부가 길이로 자료 시작을 잡아 앞 4바이트를 본다. 무압축은 그대로, deflate는 앞 4바이트만 푼다. 못 보면 b""."""
    at = info.header_offset
    if at < 0 or at + 30 > len(data):
        return b""
    start = at + 30 + int.from_bytes(data[at + 26:at + 28], "little") + int.from_bytes(data[at + 28:at + 30], "little")
    raw = data[start:start + 4096]
    if info.compress_type == zipfile.ZIP_STORED:
        return raw[:4]
    try:
        return zlib.decompressobj(-15).decompress(raw, 4)
    except zlib.error:
        return b""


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
        for fill in header.iter(HH + "borderFill"):  # 표 칸 배경을 그림으로 채운 경우(그림 참조, 채우기 방식)
            image, brush = fill.find(f".//{HC}img"), fill.find(f".//{HC}imgBrush")
            if image is not None:
                fills[fill.get("id")] = (image.get("binaryItemIDRef"), None if brush is None else brush.get("mode"))
    doc.media = {"archive": archive, "names": names, "budget": budget, "binaries": binaries, "fills": fills,
                 "seen": set(), "hidden": set()}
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
    doc.reset()  # 문서 끝 그림이 마지막 문단의 번호·서식 구간을 물려받지 않게
    # 위치를 잇지 못한 그림(그리기 개체 채우기 등)은 표시만 한다(보이는 영역을 몰라 읽지 않음). OLE 개체와
    # 숨은 설명 안에서만 쓴 그림은 화면에 없으므로 표시하지 않는다.
    for reference, href in binaries.items():
        if href not in doc.media["seen"] and reference not in doc.media["hidden"] and not href.lower().endswith(".ole"):
            _hwpx_picture(doc, {"unplaced": True}, reference, None, "unplaced")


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


def _hwpx_objects(element, anchor, doc, container=None, counts=None, heading=True):
    """문단(칸) 안의 표·글상자·머리말·각주. 같은 종류 컨테이너는 container_index로 구별한다.
    heading이 거짓이면(캡션 안) 표의 머리글 상자 판정으로 바깥 본문 번호를 바꾸지 않는다."""
    counts = Counter() if counts is None else counts
    for child in element:
        name = local(child.tag)
        if name == "t":
            continue
        if name == "hiddenComment":  # 숨은 설명은 화면에 보이지 않는다: 그 안 그림은 위치 미상으로도 되살리지 않는다
            (doc.media or {}).setdefault("hidden", set()).update(
                ref for item in child.iter() if (ref := item.get("binaryItemIDRef")))
            continue
        if name == "tbl":
            _hwpx_table(child, anchor, doc, heading)
        elif name == "pic":
            image = child.find(HC + "img")  # 그림 자신의 그림 참조만(캡션 등 하위 트리 안 그림은 따로)
            size = child.find(HP + "sz")
            spot = _hwpx_picture(doc, anchor, None if image is None else image.get("binaryItemIDRef"),
                                 None if size is None else (size.get("width"), size.get("height")), _cropped(child))
            _hwpx_caption(child, spot, doc)  # 그림 캡션은 그림 위치에 잇는다
        elif name == "subList":
            kind = container or "other"
            counts[kind] += 1
            for index, paragraph in enumerate(child.findall(HP + "p"), 1):
                location = {**anchor, "container": kind, "container_index": counts[kind], "container_paragraph": index}
                doc.add("paragraph", _hwpx_text(paragraph), location, track=False)
                _hwpx_objects(paragraph, location, doc, heading=heading)
        else:
            _hwpx_objects(child, anchor, doc, _CONTAINERS.get(name, container), counts, heading)


def _hwpx_caption(owner, anchor, doc):
    """그림·표 캡션. 캡션 목록의 직속 문단만 읽고, 그 안 개체는 본문과 같이 다룬다(숨은 설명은 건너뜀)."""
    index = 0
    for caption in owner.findall(HP + "caption"):
        for sub in caption.findall(HP + "subList"):
            for paragraph in sub.findall(HP + "p"):
                index += 1
                location = {**anchor, "container": "caption", "container_paragraph": index}
                doc.add("paragraph", _hwpx_text(paragraph), location, track=False)
                _hwpx_objects(paragraph, location, doc, heading=False)  # 캡션 안 표 제목은 본문 번호가 아니다


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _cropped(pic):
    """그림 전체가 보인다고 확인되면 None, 아니면 "cropped". imgClip과 원본 크기(imgDim)가 모두 있고 자르기 사각형이
    원본 전체(0, 0, 너비, 높이)와 같을 때만 확인된 것이다. 하나라도 없거나 값이 이상하면 가려진 영역을 OCR로
    되살리지 않도록 잘린 것으로 본다."""
    clip, dim = pic.find(HP + "imgClip"), pic.find(HP + "imgDim")
    if clip is None or dim is None:
        return "cropped"
    width, height = _number(dim.get("dimwidth")), _number(dim.get("dimheight"))
    box = [_number(clip.get(key)) for key in ("left", "top", "right", "bottom")]
    return None if width and height and width > 0 and height > 0 and box == [0, 0, width, height] else "cropped"


def _hwpx_picture(doc, location, reference, size, hidden=None):
    """그림 참조를 BinData로 이어 공통 그림 판독으로 넘긴다. 바이트는 읽기로 정했을 때만 그림 예산으로 푼다."""
    media = doc.media or {}
    href = media.get("binaries", {}).get(reference)
    media.get("seen", set()).add(href)

    def load():
        if not href or href not in media.get("names", ()):
            return None
        try:
            return read_entry(media["archive"], href, media["budget"].pictures())
        except Stop as error:
            if error.reason == "timeout":
                raise
            if error.reason == "zip_malformed":
                doc.unreadable.add(href)  # 앞 4바이트 검사 뒤 전체를 읽다 드러난 손상(CRC·deflate)
                doc.stats["zip_unreadable_entries"] = len(doc.unreadable)
                doc.flags.add("zip_entry_unverified")
            return None  # 그림 하나가 깨지거나 크거나 그림 예산을 넘겨도 본문 판독은 계속한다

    return pdf.picture(doc, location, href or reference, load, base.hwp_size(*size) if size else None, hidden)


def _hwpx_table(table, anchor, doc, heading=True):
    doc.tables += 1
    number = doc.tables
    _hwpx_caption(table, {**anchor, "table": number}, doc)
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
    if heading:
        box_heading(doc, [(loc["row"], loc["col"], text) for loc, text, _, _ in cells])
    for location, text, paragraphs, fill in cells:
        _cell(doc, text, location)
        if fill:  # 칸 배경 그림(도면·포스터 등). "크기에 맞추어"(TOTAL)가 아니면 일부만 보일 수 있다
            _hwpx_picture(doc, location, fill[0], None, None if fill[1] == "TOTAL" else "fill_mode")
        counts = Counter()  # 칸 안 여러 문단의 각주·글상자는 칸 단위로 센다
        for paragraph in paragraphs:
            _hwpx_objects(paragraph, location, doc, counts=counts, heading=heading)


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
    styles = _docx_styles(archive, names, budget)
    pictures = sum(1 for item in body.iter() if item.tag in (W + "drawing", W + "pict", W + "object"))
    if pictures:  # DOCX 그림 속 글자는 읽지 않는다(사람 확인)
        doc.stats["pictures_unread_format"] += pictures
        doc.flags.add("picture_text_unread")
    ordinal = 0
    for element in _docx_blocks(body):
        if element.tag == W + "p":
            ordinal += 1
            pr = element.find(W + "pPr")
            doc.add("paragraph", _docx_text(element, styles), {"paragraph": ordinal},
                    auto=pr is not None and pr.find(W + "numPr") is not None)
        else:
            _docx_table(element, {"after_paragraph": ordinal}, doc, styles)


def _docx_styles(archive, names, budget):
    """styles.xml의 스타일별 (w:vanish 명시값 또는 None, basedOn), 기본 단락 스타일, 문서 기본 vanish."""
    table, paragraph, default = {}, None, None
    if "word/styles.xml" in names:
        root = parse_xml(read_entry(archive, "word/styles.xml", budget))
        default = _vanish(root.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr"))
        for style in root.findall(W + "style"):
            based = style.find(W + "basedOn")
            table[style.get(W + "styleId")] = (_vanish(style.find(W + "rPr")), None if based is None else based.get(W + "val"))
            if style.get(W + "type") == "paragraph" and style.get(W + "default") in ("1", "true"):
                paragraph = style.get(W + "styleId")
    return table, paragraph, default


def _vanish(pr):
    """rPr의 w:vanish. 켜면 True, 끄면 False, 없으면 None(상속)."""
    mark = None if pr is None else pr.find(W + "vanish")
    return None if mark is None else mark.get(W + "val") not in ("0", "false", "off")


def _style_vanish(table, style):
    """스타일 계층(basedOn)의 숨김. Word는 스타일 안의 vanish를 켜고 끄는 전환으로 다루고, 스타일 안의 false는
    물려받은 상태를 바꾸지 않는다. 겹쳐 켠 전환까지 따라 숨김을 풀면 숨긴 글자를 낼 수 있으므로, 계층 어디서든
    켜져 있으면 숨김으로 본다(보이는 글자를 잃을 수는 있어도 숨긴 글자를 내지 않는다)."""
    seen = set()
    while style in table and style not in seen:  # basedOn 순환에도 멈춘다
        seen.add(style)
        own, style = table[style]
        if own:
            return True
    return False


def _docx_blocks(container):
    """본문·칸의 문단과 표를 순서대로 낸다. 내용 컨트롤(sdt)은 풀어서 본다."""
    for child in container:
        if child.tag in (W + "p", W + "tbl"):
            yield child
        elif child.tag in (W + "sdt", W + "sdtContent", W + "customXml"):
            yield from _docx_blocks(child)


def _docx_text(element, styles, paragraph_style=None):
    if element.tag == W + "p":
        pr = element.find(f"{W}pPr/{W}pStyle")
        paragraph_style = pr.get(W + "val") if pr is not None else styles[1]
    parts = []
    for child in element:
        tag = child.tag
        if tag in (MC + "Fallback", W + "pPr", W + "tbl", W + "delText"):  # Fallback은 Choice의 사본
            continue
        if tag == W + "r" and _hidden(child, styles, paragraph_style):
            continue  # 숨김 글자(w:vanish)는 화면에 보이지 않는다
        if tag == W + "t":
            parts.append(child.text or "")
        elif tag == W + "tab":
            parts.append("\t")
        elif tag in (W + "br", W + "cr"):
            parts.append("\n")
        else:
            parts.append(_docx_text(child, styles, paragraph_style))
    return "".join(parts)


def _hidden(run, styles, paragraph_style):
    """글자의 숨김 여부. run에 직접 지정한 값은 절대값이라 그대로 따르고, 없으면 문서 기본값·단락 스타일·
    문자 스타일(rStyle) 계층 중 하나라도 켜져 있으면 숨김이다(스타일 안의 false는 숨김을 풀지 않는다)."""
    table, _, default = styles
    pr = run.find(W + "rPr")
    own = _vanish(pr)
    if own is not None:
        return own
    style = None if pr is None else pr.find(W + "rStyle")
    return bool(default) or _style_vanish(table, paragraph_style) or _style_vanish(
        table, None if style is None else style.get(W + "val"))


def _docx_table(table, anchor, doc, styles):
    doc.tables += 1
    number = doc.tables
    style = table.find(f"{W}tblPr/{W}tblStyle")
    if style is not None and _style_vanish(styles[0], style.get(W + "val")):
        styles = (styles[0], styles[1], True)  # 표 스타일이 숨김이면 그 표 글자는 숨김(run에 직접 지정한 false만 보임)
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
            text = "\n".join(_docx_text(p, styles).strip() for p in items if p.tag == W + "p")
            if merge is None or merge.get(W + "val") == "restart":  # 세로 병합의 이어지는 칸은 세지 않는다
                _cell(doc, text, location)
            for nested in items:
                if nested.tag == W + "tbl":
                    _docx_table(nested, location, doc, styles)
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
        if sheet.get("state") in ("hidden", "veryHidden"):
            doc.stats["hidden_sheets_skipped"] += 1  # 숨은 시트는 화면에 없으므로 내지 않는다
            continue
        doc.stats["sheets"] += 1
        name = sheet.get("name")
        root = parse_xml(read_entry(archive, path, budget))
        data = root.find(S + "sheetData")
        hidden_columns = [(_number(col.get("min")) or 0, _number(col.get("max")) or 0) for col in root.iter(S + "col")
                          if col.get("hidden") in ("1", "true")]
        row_no, sure = 0, True
        for row in [] if data is None else data.findall(S + "row"):
            cells = row.findall(S + "c")
            refs = [re.fullmatch(r"([A-Z]{1,3})(\d+)", cell.get("r") or "") for cell in cells]
            # 셀을 내기 전에 행 전체의 명시 주소(행의 r, 칸의 r)로 행 번호를 정한다. 서로 다르면 추정하지 않는다
            rows = {int(match[2]) for match in refs if match} | ({_number(row.get("r"))} if _number(row.get("r")) else set())
            if len(rows) == 1:
                row_no, sure = rows.pop(), True
            elif rows:
                sure = False  # 같은 행 안의 명시 주소가 충돌한다: 주소 없는 칸의 위치를 비운다
            else:
                row_no += 1  # 주소가 하나도 없으면 앞 행 다음(앞 행이 미정이면 이 행도 미정)
            if row.get("hidden") in ("1", "true"):
                doc.stats["hidden_cells_skipped"] += len(cells)  # 숨긴 행
                continue
            explicit = {match[0] for match in refs if match}
            col_no = 0
            for cell, match in zip(cells, refs):
                col_no = _column(match[1]) if match else col_no + 1
                if any(low <= col_no <= high for low, high in hidden_columns):
                    doc.stats["hidden_cells_skipped"] += 1  # 숨긴 열
                    continue
                text, raw = _xlsx_value(cell, shared, dates, epoch)
                guess = f"{_letters(col_no)}{row_no}" if sure else None
                # 추정 주소가 같은 행의 명시 주소와 겹치면 추정 칸의 위치만 비운다
                location = {"sheet": name, "cell": match[0] if match else None if guess in explicit else guess}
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
        kind, layout = style
        moment = datetime.combine(epoch, datetime.min.time()) + timedelta(seconds=round(serial * 86400))  # 초 단위 반올림
        clock = moment.strftime(layout)
        if kind == "time" or serial < 1:  # 시각 서식이거나 시각만 있는 칸에는 날짜를 붙이지 않는다
            return clock, raw
        return (f"{moment.date().isoformat()}T{clock}" if kind == "datetime" else moment.date().isoformat()), raw
    return raw, None


# 내장 서식 번호 → (종류, 시각 표기). 45 "mm:ss"·47 "mmss.0"은 분·초, 19·21은 초까지.
_BUILTIN_TIME = {**{number: ("date", "%H:%M") for number in [*range(14, 18), *range(27, 37), *range(50, 59)]},
                 18: ("time", "%H:%M"), 19: ("time", "%H:%M:%S"), 20: ("time", "%H:%M"), 21: ("time", "%H:%M:%S"),
                 45: ("time", "%M:%S"), 47: ("time", "%M:%S"), 22: ("datetime", "%H:%M")}


def _date_styles(archive, names, budget):
    """cellXfs 번호별 (서식 종류 date·time·datetime, 시각 표기). 내장 14~22·27~36·45·47·50~58(한국어 로캘 포함)과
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
        layout = "%M:%S" if "s" in code and "h" not in code else "%H:%M:%S" if "s" in code else "%H:%M"
        if has_date or has_time:
            kind = "datetime" if has_date and has_time else ("date" if has_date else "time")
            custom[_number(item.get("numFmtId"))] = (kind, layout)
    xfs = styles.find(S + "cellXfs")
    result = {}
    for index, xf in enumerate([] if xfs is None else xfs.findall(S + "xf")):
        fmt = _number(xf.get("numFmtId"))
        kind = custom.get(fmt) or _BUILTIN_TIME.get(fmt)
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
