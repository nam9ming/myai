"""HWPML(한글 XML, .hml) 판독. BODY/SECTION/P/TEXT/CHAR 문단과 TABLE/ROW/CELL 표 칸을 위치와 함께 읽는다.

XML 안전 규칙은 base.parse_xml을 그대로 쓴다. HWPML 표준 머리의 DOCTYPE(내부 엔터티는 `nbsp` 하나)만
떼고 `&nbsp;`를 문자 참조로 바꾼다. 그 밖의 DOCTYPE·엔터티는 남겨 두어 parse_xml이 거부한다.
"""
import re
from collections import Counter

from .base import Stop, box_heading, parse_xml

# 공백 수량자가 이웃하지 않게 쓴다(이웃하면 긴 공백에서 제곱 시간).
_DTD = re.compile(rb'<!DOCTYPE\s+HWPML\s*(?:\[\s*(?:<!ENTITY\s+nbsp\s+"&#160;"\s*>\s*)?\]\s*)?>')
_PROLOG = re.compile(rb"(?:\xef\xbb\xbf)?\s*(?:<\?xml[^>]*\?>\s*)?")
_CONTAINERS = {"HEADER": "header", "FOOTER": "footer", "FOOTNOTE": "footnote", "ENDNOTE": "endnote",
               "DRAWTEXT": "shape"}
_INLINE = {"TAB": "\t", "LINEBREAK": "\n", "NBSPACE": " ", "FWSPACE": " ", "HYPHEN": "-"}


def without_dtd(data):
    """XML 선언 바로 뒤의 표준 HWPML DOCTYPE만 떼고 &nbsp;를 &#160;으로 바꾼다."""
    match = _DTD.search(data[:4096])
    if not match or not _PROLOG.fullmatch(data[:match.start()]):
        return data
    return data[:match.start()] + data[match.end():].replace(b"&nbsp;", b"&#160;")


def read_hwpml(data, doc):
    root = parse_xml(without_dtd(data))
    if root.tag != "HWPML":
        raise Stop("hwpml_malformed")
    auto = {shape.get("Id") for shape in root.iter("PARASHAPE") if shape.get("HeadingType") in ("Outline", "Number")}
    body = root.find("BODY")
    sections = [] if body is None else body.findall("SECTION")
    pictures = sum(1 for _ in root.iter("PICTURE"))
    if pictures:  # HWPML 그림 속 글자는 읽지 않는다(사람 확인)
        doc.stats["pictures_unread_format"] += pictures
        doc.flags.add("picture_text_unread")
    if not sections:
        raise Stop("hwpml_no_section")
    for number, section in enumerate(sections, 1):
        doc.check_time()
        doc.stats["sections"] += 1
        doc.reset()  # 구역이 바뀌면 앞 구역의 번호를 물려주지 않는다
        for ordinal, paragraph in enumerate(section.findall("P"), 1):
            location = {"section": number, "paragraph": ordinal}
            doc.add("paragraph", _text(paragraph), location, auto=paragraph.get("ParaShape") in auto,
                    **({"page_break": True} if paragraph.get("PageBreak") == "true" else {}))
            _objects(paragraph, location, doc)


def _text(paragraph):
    """문단 바로 아래 TEXT의 CHAR 글자만 모은다. 표·글상자 안 글자는 따로 블록이 된다."""
    parts = []
    for text in paragraph.findall("TEXT"):
        for char in text.findall("CHAR"):
            parts.append(char.text or "")
            for child in char:
                parts.append(_INLINE.get(child.tag, ""))
                parts.append(child.tail or "")
    return "".join(parts)


def _objects(element, anchor, doc, container=None, counts=None):
    """문단(칸) 안의 표·글상자·머리말·각주. 같은 종류 컨테이너는 container_index로 구별한다."""
    counts = Counter() if counts is None else counts
    for child in element:
        if child.tag in ("CHAR", "HIDDENCOMMENT"):  # 숨은 설명은 화면에 보이지 않는다
            continue
        if child.tag == "TABLE":
            _table(child, anchor, doc)
        elif child.tag == "PARALIST":
            kind = container or "other"
            counts[kind] += 1
            for index, paragraph in enumerate(child.findall("P"), 1):
                location = {**anchor, "container": kind, "container_index": counts[kind], "container_paragraph": index}
                doc.add("paragraph", _text(paragraph), location, track=False)
                _objects(paragraph, location, doc)
        else:
            _objects(child, anchor, doc, _CONTAINERS.get(child.tag, container), counts)


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _table(table, anchor, doc):
    doc.tables += 1
    number = doc.tables
    for caption in [*table.findall("CAPTION"), *table.findall("SHAPEOBJECT/CAPTION")]:
        for index, paragraph in enumerate(caption.iter("P"), 1):
            location = {**anchor, "table": number, "container": "caption", "container_paragraph": index}
            doc.add("paragraph", _text(paragraph), location, track=False)
    cells = []
    for row in table.findall("ROW"):
        for cell in row.findall("CELL"):
            row_no, col_no = _number(cell.get("RowAddr")), _number(cell.get("ColAddr"))
            location = {**anchor, "table": number, "row": None if row_no is None else row_no + 1,
                        "col": None if col_no is None else col_no + 1,
                        "row_span": _number(cell.get("RowSpan")), "col_span": _number(cell.get("ColSpan"))}
            paragraphs = [p for paralist in cell.findall("PARALIST") for p in paralist.findall("P")]
            cells.append((location, "\n".join(line for line in (_text(p).strip() for p in paragraphs) if line), paragraphs))
    box_heading(doc, [(loc["row"], loc["col"], text) for loc, text, _ in cells])
    for location, text, paragraphs in cells:
        doc.stats["table_cells"] += 1
        if not text:
            doc.stats["empty_table_cells"] += 1
        doc.add("table_cell", text, location, track=False)
        counts = Counter()  # 칸 안 여러 문단의 각주·글상자는 칸 단위로 센다
        for paragraph in paragraphs:
            _objects(paragraph, location, doc, counts=counts)
