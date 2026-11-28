"""안성시 도서관 이용시간·정기휴관일과 생활쓰레기 구역별 수거요일 기준표를 원본과 함께 보관하고 표를 원문 그대로 읽는다."""

from datetime import UTC, datetime
import hashlib
import html
import json
import os
from pathlib import Path
import re
import stat
import sys
from time import sleep
from urllib.parse import urlencode

from . import robots
from .__main__ import decode_input
from .batch import LIST_MAX_BYTES, save_web
from .capture import (
    CAPTURE_ROOT, bundle_directory, capture_timestamp, open_archive, read_capture_file, read_receipt,
    validate_name, write_new, write_receipt,
)
from .cli import CollectionArguments
from .html_tokens import PinnedHTMLParser
from .official_web import DETAIL_MAX_BYTES, OFFICIAL_ORIGIN, _fetch

REFERENCE_SECTION = "collection-reference-tables"
REFERENCE_ROOT = CAPTURE_ROOT.with_name(REFERENCE_SECTION)
SCHEMA = "citizen-reference-table-capture-v1"
RECORD_SCHEMA = "citizen-reference-table-v1"
PARSER_VERSION = "library-hours-parser-v2"
GARBAGE = "garbage-schedule"
PAGES = ("library-hours", GARBAGE)
_PATH = "/library/contents.do?mId=0501040000"
SOURCE_URL = OFFICIAL_ORIGIN + _PATH
_LABEL = "도서관 이용시간"
_TITLE = "이용시간 및 정기휴관일"
_INVALID = "도서관 이용시간 페이지 HTML 구조가 올바르지 않습니다"
_INVALID_ARCHIVE = "완료된 도서관 이용시간 수집 기록을 확인할 수 없습니다."

# 생활쓰레기 구역별 수거요일(안성시시설관리공단). 1쪽은 메뉴 주소 GET, 2쪽부터는 목록 폼(`form#list`)처럼 `page`만 POST한다.
_ASIMC = "www.asimc.or.kr"
_GARBAGE_PATH = "/portal/garbageSchedule/list.do?mid=0103110700"
GARBAGE_URL = f"https://{_ASIMC}{_GARBAGE_PATH}"
GARBAGE_PARSER_VERSION = "garbage-schedule-parser-v1"
GARBAGE_MAX_PAGES = 40  # 2026-11-29 전체 28쪽
_GARBAGE_LABEL = "생활쓰레기 수거요일"
_GARBAGE_ROBOTS = {"url": f"https://{_ASIMC}/robots.txt", "source": "안성시시설관리공단 robots.txt", "check_url": GARBAGE_URL}
_GARBAGE_TITLE = "구역별 | 생활쓰레기일정표 | 환경시설 | 시설안내 | 안성 시설관리공단 홈페이지"
_GARBAGE_MISMATCH = "생활쓰레기 수거요일 수집 기록이 원본과 다릅니다."
# 머리글 글자 → 기록 키. 머리글이 이 순서와 글자 그대로가 아니면 형식 변경으로 거부한다.
_COLUMNS = {"번호": "number", "읍면동": "dong", "구주소": "old_address", "소각용": "incinerable", "음식물": "food",
            "재활용": "recyclable", "매립용": "landfill", "대형폐기물": "bulky"}
_BLANK = "원문 칸이 비어 있음"

# 허용 목록은 2026-11-28 보관 실제 원본 4개(해시가 같아 내용은 1종)의 div#conts에 쓰인 부모별 자식 요소와 속성 값뿐이다.
# 인라인 style은 한 번도 없어 받지 않는다. 숨김·배치 기법인지 가리지 않고 목록 밖 표기는 모두 형식 변경으로 거부한다.
_CHILDREN = {
    "conts": {"h4", "div"},
    "div": {"div", "p", "table"},
    "table": {"caption", "thead", "tbody"},
    "thead": {"tr"},
    "tbody": {"tr"},
    "tr": {"th", "td"},
    "td": {"br"},
}
_TEXT_TAGS = {"h4", "p", "caption", "th", "td"}
# 속성 이름별 허용 값(class는 값 전체). None은 병합 수다. 실제 값은 2·3이고 1~99 밖은 받지 않으며 격자 검사가 표 안으로 묶는다.
_ATTRS = {
    "div": {"class": {"tbl-respon", "tbl-box"}},
    "p": {"class": {"guide", "tip mT10"}},
    "table": {"class": {"tbl taC"}},
    "th": {"scope": {"col", "row"}, "rowspan": None, "colspan": None},
    "td": {"rowspan": None},
}
# 요소 사이에 둘 수 있는 HTML 공백. `\xa0`·`\u3000` 등은 글자로 보이고, 표 안에서는 브라우저가 표 앞으로 옮긴다.
_SPACE = "\t\n\f\r "
_SPAN = re.compile(r"[1-9][0-9]?")

# 수거요일 허용 목록은 2026-11-29 실제 1쪽 원본의 div#conts에 쓰인 부모별 자식 요소와 속성 값뿐이다(인라인 style 없음).
# 쪽 이동 링크·숨은 `page` 값만 쪽 번호가 바뀌므로 번호 자리를 숫자로 둔 정규식이다.
_PAGE_NUMBER = "[1-9][0-9]{0,3}"
_GARBAGE_CHILDREN = {
    "conts": {"h4", "p", "form"},
    "form": {"input", "div"},
    "div": {"p", "fieldset", "div", "table", "a", "span"},
    "p": {"em"},
    "fieldset": {"legend", "label", "select", "input", "button"},
    "select": {"option"},
    "table": {"caption", "thead", "tbody"},
    "thead": {"tr"},
    "tbody": {"tr"},
    "tr": {"th", "td"},
}
_GARBAGE_ATTRS = {
    "h4": {"class": {"blind"}},
    "p": {"class": {"tips", "page_num", "tbl_guide"}},
    "form": {"name": {"list", "dataViewForm"}, "id": {"list", "dataViewForm"}, "method": {"post"},
             "action": {_GARBAGE_PATH, _GARBAGE_PATH.replace("list.do", "view.do")}, "autocomplete": {"off"}},
    # 이름별 값 조합(빈 searchTxt·숨은 page 번호)은 _GarbageParser._check_attrs가 본다.
    "input": {"type": {"hidden", "text"}, "name": {"page", "searchTxt"}, "id": {"searchTxt"}, "title": {"검색어 입력"},
              "value": re.compile(f"(?:{_PAGE_NUMBER})?")},
    "div": {"class": {"bod_head", "taR mB10", "bod_wrap", "tbl_wrap", "bod_page"}},
    "fieldset": {"class": {"bod_search clFix"}},
    "legend": {"class": {"hidden"}},
    "label": {"for": {"searchType", "searchTxt"}, "class": {"blind"}},
    "select": {"id": {"searchType"}, "name": {"searchType"}},
    "option": {"value": {"DONG1", "ADDRESS1", "GARB1", "GARB2", "GARB3", "GARB4", "GARB5"}},
    "button": {"type": {"submit"}, "name": {"searchBt"}, "title": {"검색"}, "class": {"btn search"},
               "onclick": {"document.list.page.value = 1;"}},
    "table": {"class": {"bod_maintain"}},
    "caption": {"class": {"blind"}},
    "th": {"scope": {"col"}, "class": {"w6", "w10", "w15"}},
    "td": {"class": {"taC"}},
    "a": {"href": {"#"}, "class": {"btn_first", "btn_10prev", "btn_10next", "btn_end"},
          "onclick": re.compile(rf"goPage\({_PAGE_NUMBER}\); return false; ?"),
          "title": re.compile(f"이전 10페이지|다음 10페이지|끝 페이지|{_PAGE_NUMBER}페이지로 이동")},
}
_SEARCH_INPUT = {"type": "text", "id": "searchTxt", "name": "searchTxt", "title": "검색어 입력", "value": ""}
# 값으로 남기지 않는 화면 요소(검색 폼·쪽 이동·숨은 안내)도 2026-11-29 실제 1~27쪽에 있던 (태그, class)와 글자만 받는다.
# 글자는 앞뒤 HTML 공백을 떼고 비교한다. 이 태그가 목록 밖 class(없음 포함)로 오면 글자가 빠지므로 거부한다.
_GARBAGE_FIXED_TEXT = {key: re.compile(pattern) for key, pattern in {
    ("h4", "blind"): "구역별",
    ("p", "tbl_guide"): r"모바일 사용 시 표를 좌우로 이동하여 내용을 확인 할 수 있습니다\.",
    ("caption", "blind"): r"구역별 목록을 번호, 읍면동, 구주소, 소각용, 음식물, 재활용, 매립용, 대형폐기물[\t\n\f\r ]+"
                          r"항목별 상세히 안내하는 표입니다\.[\t\n\f\r -]*",
    ("legend", "hidden"): r"생활쓰레기일정표\(구역별\) 현황 검색",
    ("label", "blind"): "검색 영역 선택 항목|검색어 입력",
    ("option", None): "읍면동|구주소|소각용|음식물|재활용|매립용|대형폐기물",
    ("button", "btn search"): "검색",
    ("a", "btn_first"): "처음 페이지", ("a", "btn_10prev"): "이전 10페이지", ("a", "btn_10next"): "다음 10페이지",
    ("a", "btn_end"): "끝 페이지", ("a", None): _PAGE_NUMBER, ("span", None): _PAGE_NUMBER,
}.items()}
_GARBAGE_FIXED_TAGS = {tag for tag, _ in _GARBAGE_FIXED_TEXT}
# 바로 위 요소가 이 class일 때만 받는 태그. em의 글자는 쪽 표시 값에 들어간다.
_GARBAGE_PARENT = {"a": "bod_page", "span": "bod_page", "em": "page_num"}
# 값을 읽는 요소: (태그, class) → 모을 이름. th·td는 칸이다.
_GARBAGE_FIELDS = {("p", "page_num"): "page_num", ("p", "tips"): "notice", ("div", "taR mB10"): "registered"}
_GARBAGE_TABLE_PARTS = ("table", "caption", "thead", "tbody")


class _PageParser(PinnedHTMLParser):
    """`head`의 제목과 유일한 `div#conts` 안의 제목·문단·표를 문서 순서대로 읽는다."""

    INVALID = _INVALID
    CONTS = [("class", "conts"), ("id", "conts")]  # div#conts가 가져야 할 속성 전체
    CHILDREN = _CHILDREN
    ATTRS = _ATTRS

    def __init__(self):
        super().__init__()
        self.in_head = False
        self.title: list[str] | None = None
        self.titles: list[str] = []
        self.stack: list[str] | None = None
        self.conts_seen = False
        self.blocks: list[dict] = []
        self.text: list[str] | None = None
        self.paragraph_class: str | None = None
        self.table: dict | None = None
        self.parts: list[str] = []
        self.group: list | None = None
        self.row: list | None = None
        self.cell: dict | None = None

    def fail(self, detail: str):
        raise ValueError(f"{self.INVALID} ({detail}).")

    def markup_error(self) -> ValueError:
        return ValueError(f"{self.INVALID} (브라우저·Python 버전마다 해석이 갈리는 태그·주석·스크립트 표기).")

    def _check_attrs(self, tag, attrs):
        names = [name for name, _ in attrs]
        if len(set(names)) != len(names):
            self.fail(f"{tag} 속성 중복")
        allowed = self.ATTRS.get(tag, {})
        for name, value in attrs:
            if name not in allowed:
                self.fail(f"허용하지 않은 속성 {tag}[{name[:40]}]")
            if allowed[name] is None or isinstance(allowed[name], re.Pattern):
                if value is None or (allowed[name] or _SPAN).fullmatch(value) is None:
                    self.fail(f"{tag} {name} 값")
            elif value not in allowed[name]:
                self.fail(f"허용하지 않은 {tag} {name} 값")

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if self.stack is None:
            if tag == "head":
                self.in_head = True
            elif tag == "title" and self.in_head:
                if attrs:
                    self.fail("title 속성")
                self.title = []
            elif tag == "div" and ("id", "conts") in attrs:
                # 브라우저는 중복 속성 중 앞의 값을 쓴다. 어느 쪽이든 conts면 본문 영역 후보로 보고 중복 속성을 거부한다.
                if self.conts_seen or sorted(attrs, key=lambda pair: pair[0]) != self.CONTS:
                    self.fail("본문 영역 div#conts")
                self.conts_seen = True
                self.stack = ["conts"]
            return
        if tag not in self.CHILDREN.get(self.stack[-1], ()):
            self.fail(f"{self.stack[-1]} 안의 {tag[:40]}")
        self._check_attrs(tag, attrs)
        if tag == "br":
            self.text.append("\n")
            return
        if tag == "input":  # 빈 요소
            return
        self.stack.append(tag)
        self.open_element(tag, dict(attrs))

    def open_element(self, tag, values):
        if tag in _TEXT_TAGS:
            self.text = []
        if tag == "p":
            self.paragraph_class = values.get("class")
        elif tag == "table":
            self.table, self.parts = {"kind": "table", "caption": None, "head": [], "body": []}, []
        elif tag in ("thead", "tbody"):
            self.group = self.table["head" if tag == "thead" else "body"]
        elif tag == "tr":
            self.row = []
        elif tag in ("th", "td"):
            self.cell = {"tag": tag, "scope": values.get("scope"), "rowspan": int(values.get("rowspan") or 1),
                         "colspan": int(values.get("colspan") or 1)}

    def handle_startendtag(self, tag, attrs):
        inside = self.stack is not None
        # 기반 클래스의 시작 태그 문법 검사를 먼저 거쳐야 Python 3.13·3.14가 같은 사유로 거부한다.
        super().handle_startendtag(tag, attrs)
        if inside and tag != "br":
            self.fail(f"스스로 닫는 {tag[:40]}")

    def parse_endtag(self, i):
        if self.stack is not None and re.match(r"</[a-zA-Z]", self.rawdata[i:i + 3]) is None:
            # 브라우저가 주석으로 읽는 `</ x>`와 버리는 `</>`를 기반 클래스는 콜백 없이 건너뛴다. 본문 영역에서는 주석처럼 거부한다.
            self.fail("본문 영역의 선언·처리 지시문·주석")
        return super().parse_endtag(i)

    def handle_endtag(self, tag):
        if self.title is not None:
            # title은 원문 텍스트 요소라 `</title`까지 원본 그대로 온다. 브라우저처럼 문자 참조만 푼다.
            title = html.unescape("".join(self.title))
            if "<" in title:
                # 태그·주석처럼 보이는 글자나 `&lt;`는 Python 버전·브라우저마다 제목을 다르게 만들 수 있어 받지 않는다.
                self.fail("제목 안의 마크업")
            self.titles.append(title)
            self.title = None
            return
        if self.stack is None:
            if tag == "head":
                self.in_head = False
            return
        top = self.stack[-1]
        # 종료 태그는 가장 안쪽 열린 요소만 닫는다(보관 원본 4개 모두 만족). 브라우저의 암묵적 닫기·재배치는 따라 하지 않는다.
        if tag != ("div" if top == "conts" else top):
            self.fail(f"{top} 안에서 닫는 {tag[:40]}")
        self.stack.pop()
        if not self.stack:
            self.stack = None
            return
        self.close_element(tag)

    def close_element(self, tag):
        text = None
        if tag in _TEXT_TAGS:
            text, self.text = "".join(self.text), None
        if tag == "h4":
            self.blocks.append({"kind": "heading", "text": text})
        elif tag == "p":
            self.blocks.append({"kind": "paragraph", "class": self.paragraph_class, "text": text})
        elif tag == "caption":
            self.table["caption"] = text
            self.parts.append(tag)
        elif tag in ("th", "td"):
            self.row.append({**self.cell, "text": text})
        elif tag == "tr":
            if not self.row:
                self.fail("빈 행")
            self.group.append(self.row)
        elif tag in ("thead", "tbody"):
            self.parts.append(tag)
        elif tag == "table":
            if self.parts != ["caption", "thead", "tbody"] or not self.table["head"] or not self.table["body"]:
                self.fail("표는 caption·thead·tbody 순서로 하나씩 있어야 함")
            width = sum(cell["colspan"] for cell in self.table["head"][0])
            _check_grid(self, self.table["head"], width)
            _check_grid(self, self.table["body"], width)
            self.blocks.append(self.table)

    def handle_data(self, data):
        super().handle_data(data)
        if self.title is not None:
            self.title.append(data)
        if self.stack is not None:
            self.body_data(data)

    def body_data(self, data):
        if self.text is not None:
            # 원본 줄바꿈은 화면에서 공백이 되므로, 남기면 `br`에서 온 줄바꿈과 구별할 수 없다.
            if "\n" in data or "\r" in data:
                self.fail("글자 안의 원본 줄바꿈")
            self.text.append(data)
        elif data.strip(_SPACE):
            self.fail(f"{self.stack[-1]} 안의 글자")

    def _reject_in_body(self, *_):
        # 2026-11-28 실제 본문 영역에는 주석·선언이 없었다. 화면에 없는 표기도 허용 목록 밖의 형식 변경으로 본다.
        if self.stack is not None:
            self.fail("본문 영역의 선언·처리 지시문·주석")

    handle_decl = handle_pi = unknown_decl = handle_comment = _reject_in_body


def _check_grid(parser: _PageParser, rows: list[list[dict]], width: int) -> None:
    """행 병합·열 병합을 펼쳤을 때 모든 행이 머리글 너비를 빈칸 없이 채우는지 확인한다. 값은 펼치지 않는다."""
    pending = [0] * width
    for row in rows:
        column = 0
        for cell in row:
            while column < width and pending[column]:
                column += 1
            end = column + cell["colspan"]
            if end > width or any(pending[column:end]):
                parser.fail("표의 칸 수가 머리글과 다름")
            pending[column:end] = [cell["rowspan"]] * cell["colspan"]
            column = end
        if not all(pending):
            parser.fail("표의 칸 수가 머리글과 다름")
        pending = [count - 1 for count in pending]
    if any(pending):
        parser.fail("행 병합이 표 구역을 넘음")


def _feed(parser: _PageParser, text: str) -> _PageParser:
    invalid = parser.INVALID
    if not isinstance(text, str):
        raise ValueError(f"{invalid}.")
    if "\x00" in text:
        # 태그 이름 안의 NUL을 3.13.5는 글자로, 3.14.6은 태그 이름으로 읽어 결과가 갈리므로 문서 어디서든 거부한다.
        raise ValueError(f"{invalid} (NUL 문자).")
    if any(html.unescape(ref) == "" for ref in re.findall(r"&#(?:[xX][0-9a-fA-F]+|[0-9]+);?", text)):
        # html.unescape는 C0 제어·U+007F·비문자 참조를 지우고 브라우저는 남겨 속성 값·글자가 달라진다(실제 원본 4개에는 숫자 참조가 없다).
        raise ValueError(f"{invalid} (브라우저와 다르게 지워지는 숫자 문자 참조).")
    try:
        parser.feed(text)
        parser.close()
    except AssertionError:
        raise ValueError(f"{invalid}.") from None
    if not parser.conts_seen or parser.stack is not None or parser.title is not None:
        raise ValueError(f"{invalid} (본문 영역 div#conts가 없거나 닫히지 않음).")
    return parser


def parse_library_hours(text: str) -> dict:
    """제목·문단·표 칸 글자를 원문 그대로(`br`만 줄바꿈으로) 남긴다. 글자 안의 원본 줄바꿈은 거부한다.

    요일·시간·휴관일을 해석하지 않는다.
    """
    parser = _feed(_PageParser(), text)
    # 제목 안의 원본 줄바꿈(`&#10;` 포함)은 칸 글자처럼 거부하고, 가운데 구간은 공백만이어서는 안 된다.
    # 공백 검사를 정규식 안(`\S`)에 두면 긴 제목에서 되추적이 O(n²)이라 strip()으로 밖에서 한다.
    middle = re.fullmatch(rf"{_TITLE} \| ([^\r\n]*) \| 안성시 도서관", parser.titles[0]) if len(parser.titles) == 1 else None
    if middle is None or not middle[1].strip():
        raise ValueError("도서관 이용시간 및 정기휴관일 페이지가 아닌 응답입니다.")
    if not any(block["kind"] == "table" for block in parser.blocks):
        raise ValueError("도서관 이용시간 페이지에 표가 없습니다.")
    return {"source_url": SOURCE_URL, "page_title": parser.titles[0], "blocks": parser.blocks}


class _GarbageParser(_PageParser):
    """유일한 `div#conts`(속성은 `id`뿐)의 쪽 표시·최근 등록일·안내 문단·표 칸을 읽고 나머지 글자는 실제 원본 값과 대조한다."""

    INVALID = "생활쓰레기 수거요일 페이지 HTML 구조가 올바르지 않습니다"
    CONTS = [("id", "conts")]
    CHILDREN = _GARBAGE_CHILDREN
    ATTRS = _GARBAGE_ATTRS

    def __init__(self):
        super().__init__()
        self.classes: list[str | None] = []
        self.fields: dict[str, list[str]] = {name: [] for name in _GARBAGE_FIELDS.values()}
        self.head: list[list[str]] = []
        self.body: list[list[str]] = []
        self.page_inputs: list[str] = []

    def _check_attrs(self, tag, attrs):
        super()._check_attrs(tag, attrs)
        values = dict(attrs)
        if tag != "input" or values == _SEARCH_INPUT:
            return
        # 실제 input은 빈 검색어 칸과 숨은 쪽 번호 둘뿐이다. 쪽 번호가 요청한 쪽인지는 parse_garbage_page가 본다.
        if (values.keys() != {"type", "name", "value"} or (values["type"], values["name"]) != ("hidden", "page")
                or not values["value"]):
            self.fail("input 속성 조합")
        self.page_inputs.append(values["value"])

    def open_element(self, tag, values):
        key = (tag, values.get("class"))
        if tag in _GARBAGE_PARENT and self.classes[-1:] != [_GARBAGE_PARENT[tag]]:
            self.fail(f"{tag} 위치")
        if tag in _GARBAGE_FIXED_TAGS and key not in _GARBAGE_FIXED_TEXT and key not in _GARBAGE_FIELDS:
            self.fail(f"허용하지 않은 {tag} class 조합")
        self.classes.append(key[1])
        if tag in _GARBAGE_TABLE_PARTS:
            # 실제 1~27쪽은 표가 하나이고 table·caption·thead·tbody가 이 순서로 하나씩 열린다.
            # 둘째 표나 tbody의 행이 머리글 검사 없이 본 표 행에 합쳐지지 않게 한다.
            self.parts.append(tag)
            if self.parts != list(_GARBAGE_TABLE_PARTS[:len(self.parts)]):
                self.fail("표는 table·caption·thead·tbody 순서로 하나씩 있어야 함")
        if tag in ("th", "td") or key in _GARBAGE_FIELDS or key in _GARBAGE_FIXED_TEXT:
            if self.text is not None:
                self.fail(f"값 안의 {tag}")
            self.text = []
        elif tag in ("thead", "tbody"):
            self.group = self.head if tag == "thead" else self.body
        elif tag == "tr":
            self.row = []
            self.group.append(self.row)

    def close_element(self, tag):
        key = (tag, self.classes.pop())
        field = _GARBAGE_FIELDS.get(key)
        if tag in ("th", "td") or field or key in _GARBAGE_FIXED_TEXT:
            # 템플릿 들여쓰기(앞뒤 HTML 공백)만 떼고 글자는 그대로 둔다. 화면에서 공백이 되는 안쪽 줄바꿈·탭은 받지 않는다.
            text, self.text = "".join(self.text).strip(_SPACE), None
            if key in _GARBAGE_FIXED_TEXT:
                if _GARBAGE_FIXED_TEXT[key].fullmatch(text) is None:
                    self.fail(f"{tag} 글자가 실제 원본과 다름")
            elif re.search("[\t\n\f\r]", text):
                self.fail("값 안의 원본 줄바꿈·탭")
            elif field:
                self.fields[field].append(text)
            elif (tag == "th") != (self.group is self.head):
                self.fail(f"{tag} 위치")
            else:
                self.row.append(text)
        elif tag == "tr" and not self.row:
            self.fail("빈 행")

    def body_data(self, data):
        if self.text is not None:
            self.text.append(data)
        # 실제 쪽 이동 영역은 마지막 링크 뒤에 `&#160;`이 있다.
        elif data.strip(_SPACE + ("\xa0" if self.classes[-1:] == ["bod_page"] else "")):
            self.fail(f"{self.stack[-1]} 안의 글자")


def parse_garbage_page(text: str, page: int, previous: dict | None = None) -> dict:
    """목록 한 쪽의 칸 글자를 원문 그대로(앞뒤 HTML 공백만 떼고) 남긴다. 요일을 해석하거나 날짜로 바꾸지 않는다.

    `previous`(앞 쪽 결과)가 있으면 전체 쪽 수·등록일·안내가 같고 번호가 이어지는지 확인한다. 빈 칸은 `null`과 사유로 둔다.
    """
    parser = _feed(_GarbageParser(), text)
    if len(parser.titles) != 1 or " ".join(parser.titles[0].split()) != _GARBAGE_TITLE:
        raise ValueError("생활쓰레기 구역별 수거요일 페이지가 아닌 응답입니다.")
    fields = parser.fields
    if any(len(values) != 1 for values in fields.values()):
        parser.fail("쪽 표시·최근 등록일·안내 문단은 하나씩 있어야 함")
    shown = re.fullmatch(r"현재 페이지 ([1-9][0-9]{0,3}) / 전체 페이지 ([1-9][0-9]{0,3})", fields["page_num"][0])
    registered = re.fullmatch(r"최근 등록일 : ([0-9]{4}-[0-9]{2}-[0-9]{2})", fields["registered"][0])
    if shown is None or registered is None:
        parser.fail("쪽 표시 또는 최근 등록일 형식")
    if (parser.parts != list(_GARBAGE_TABLE_PARTS) or parser.head != [list(_COLUMNS)] or not parser.body
            or any(len(row) != len(_COLUMNS) for row in parser.body)):
        parser.fail("표 머리글 또는 칸 수")
    rows = []
    for cells in parser.body:
        if re.fullmatch(r"[1-9][0-9]{0,5}", cells[0]) is None:
            parser.fail("번호 칸")
        values = dict(zip(_COLUMNS.values(), cells))
        rows.append({**{key: value or None for key, value in values.items()},
                     "null_reasons": {key: _BLANK for key, value in values.items() if not value}})
    result = {"page": int(shown[1]), "total_pages": int(shown[2]), "registered": registered[1],
              "notice": fields["notice"][0], "rows": rows}
    # 번호는 전체 건수에서 하나씩 줄어드는 표시 순번이다. 이어지지 않으면 수집 중 표가 바뀐 것으로 보고 멈춘다.
    first = int(rows[0]["number"]) if previous is None else int(previous["rows"][-1]["number"]) - 1
    if (result["page"] != page or parser.page_inputs != [str(page)] or page > result["total_pages"]
            or [int(row["number"]) for row in rows] != list(range(first, first - len(rows), -1))
            or (page == result["total_pages"]) != (rows[-1]["number"] == "1")):
        parser.fail("요청한 쪽·번호 순서와 다름")
    if previous is not None and any(result[key] != previous[key] for key in ("total_pages", "registered", "notice")):
        parser.fail("앞 쪽과 전체 쪽 수·최근 등록일·안내가 다름")
    return result


def content_sha256(record: dict) -> str:
    """원본 HTML의 메뉴·화면 요소 변경과 구별해 표 내용 변경만 보는 해시."""
    encoded = json.dumps(record["blocks"] if "blocks" in record else record["rows"],
                         ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def fetch_page() -> bytes:
    return _fetch("GET", _PATH, None, DETAIL_MAX_BYTES, source=_LABEL)


def fetch_garbage_robots() -> bytes:
    return _fetch("GET", "/robots.txt", None, robots.MAX_BYTES, host=_ASIMC, source=_GARBAGE_ROBOTS["source"])


def fetch_garbage_page(page: int) -> bytes:
    # 쪽 이동 함수(goPage)는 받지 않은 외부 스크립트에 있다. 폼의 숨은 `page`만 보내고 받은 쪽 표시로 확인한다.
    body = None if page == 1 else urlencode({"page": page}).encode()
    return _fetch("GET" if body is None else "POST", _GARBAGE_PATH, body, LIST_MAX_BYTES, host=_ASIMC,
                  source=_GARBAGE_LABEL)


def _walk_garbage(get_page, max_pages: int) -> tuple[list[dict], dict | None, str]:
    """`get_page(쪽)`의 (가져온 기록, 원본 또는 None)으로 쪽 상태·멈출 곳·기록을 낸다. 수집과 재검증이 같은 규칙을 쓴다."""
    pages, parsed = [], []
    for number in range(1, max_pages + 1):
        fetched, raw = get_page(number)
        entry = {"page": number, "method": "GET" if number == 1 else "POST", "source_url": GARBAGE_URL, **fetched}
        pages.append(entry)
        if raw is None:
            entry["status"] = "fetch_failed"
            break
        try:
            text = decode_input(raw, f"{_GARBAGE_LABEL} 원본")[0]
            parsed.append(parse_garbage_page(text, number, parsed[-1] if parsed else None))
        except ValueError as error:
            entry.update(status="parse_failed", error=str(error))
            break
        entry["status"] = "parsed"
        if number == parsed[-1]["total_pages"]:
            break
    if pages[-1]["status"] != "parsed":
        return pages, None, "failed"
    first = parsed[0]
    record = {"source_url": GARBAGE_URL, "registered": first["registered"], "notice": first["notice"],
              "total_pages": first["total_pages"], "columns": list(_COLUMNS),
              "rows": [row for result in parsed for row in result["rows"]]}
    return pages, record, "complete" if len(parsed) == first["total_pages"] else "page_limit"


def _capture_garbage(name: str, root: Path, max_pages: int) -> dict:
    """robots.txt를 먼저 받아 기록하고, 따를 규칙이 있으면 1쪽부터 마지막 쪽 또는 `max_pages`까지 받는다."""
    with bundle_directory(root, name) as directory:
        robots_entry, rules = robots.fetch_rules(directory, fetch_garbage_robots, **_GARBAGE_ROBOTS)

        def get_page(number):
            sleep(max(1.5, rules["delay"]))  # robots.txt Crawl-delay가 더 길면 그 간격을 쓴다.
            try:
                raw = fetch_garbage_page(number)
            except ValueError as error:
                return {"error": str(error)}, None
            return save_web(directory, f"list-{number}.html", raw), raw

        pages, record, status = ([], None, "robots_not_allowed") if rules is None else _walk_garbage(get_page, max_pages)
        if record is not None:
            write_receipt(directory, "parsed.json", {"schema_version": RECORD_SCHEMA,
                                                     "parser_version": GARBAGE_PARSER_VERSION, "record": record})
        summary = {"capture_id": name, "status": status, "page_count": len(pages),
                   "rows": None if record is None else len(record["rows"])}
        write_receipt(directory, "capture.json", {
            **summary, "schema_version": SCHEMA, "page": GARBAGE, "source_url": GARBAGE_URL, "max_pages": max_pages,
            "parser_version": GARBAGE_PARSER_VERSION, "robots": robots_entry, "pages": pages,
            "parsed_file": None if record is None else "parsed.json",
            "content_sha256": None if record is None else content_sha256(record),
        })
    return summary


def _canonical(value) -> str:
    """값의 형까지 같은지 비교할 JSON 정규 문자열. 파이썬 `==`는 True == 1, Decimal("27.0") == 27을 같다고 본다."""
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except TypeError:  # 기록을 읽을 때만 생기는 소수(Decimal)는 다시 낸 값에 없으므로 기록이 바뀐 것이다.
        raise ValueError(_GARBAGE_MISMATCH) from None


def _read_garbage(directory: int, receipt: dict, name: str) -> dict | None:
    """robots 기록과 모든 쪽 원본에서 상태·멈춘 곳·파싱 결과를 다시 내 기록과 대조한다."""
    stored, limit = receipt.get("pages"), receipt.get("max_pages")
    if (set(receipt) != {"capture_id", "status", "page_count", "rows", "schema_version", "page", "source_url",
                         "max_pages", "parser_version", "robots", "pages", "parsed_file", "content_sha256"}
            or receipt["schema_version"] != SCHEMA or receipt["capture_id"] != name
            or receipt["source_url"] != GARBAGE_URL or not isinstance(stored, list)
            or type(limit) is not int or not 1 <= limit <= GARBAGE_MAX_PAGES):
        raise ValueError("생활쓰레기 수거요일 수집 기록의 규격·이름이 맞지 않습니다.")
    if receipt["parser_version"] != GARBAGE_PARSER_VERSION:
        raise ValueError("현재 파서와 다른 버전으로 만든 생활쓰레기 수거요일 기록입니다. 다시 수집해 주세요.")
    rules = robots.verify_rules(directory, receipt["robots"], **_GARBAGE_ROBOTS)

    def get_page(number):
        row = stored[number - 1] if number <= len(stored) else None
        if not isinstance(row, dict):
            raise ValueError(_GARBAGE_MISMATCH)
        if "file" not in row:
            if not isinstance(row.get("error"), str) or not row["error"]:
                raise ValueError(_GARBAGE_MISMATCH)
            return {"error": row["error"]}, None
        if row["file"] != f"list-{number}.html":
            raise ValueError(_GARBAGE_MISMATCH)
        capture_timestamp(row.get("fetched_at"))
        raw = read_capture_file(directory, row["file"], LIST_MAX_BYTES)
        if row.get("sha256") != hashlib.sha256(raw).hexdigest():
            raise ValueError("생활쓰레기 수거요일 원본 해시가 수집 기록과 다릅니다.")
        return {"file": row["file"], "sha256": row["sha256"], "fetched_at": row["fetched_at"]}, raw

    pages, record, status = ([], None, "robots_not_allowed") if rules is None else _walk_garbage(get_page, limit)
    parsed = None if record is None else {"schema_version": RECORD_SCHEMA, "parser_version": GARBAGE_PARSER_VERSION,
                                          "record": record}
    summary = [status, len(pages), None if record is None else len(record["rows"]), parsed and "parsed.json"]
    stored_summary = [receipt[key] for key in ("status", "page_count", "rows", "parsed_file")]
    if (_canonical(pages) != _canonical(stored) or _canonical(summary) != _canonical(stored_summary)
            or receipt["content_sha256"] != (record and content_sha256(record))
            or (parsed is not None and _canonical(read_receipt(directory, "parsed.json")) != _canonical(parsed))):
        raise ValueError(_GARBAGE_MISMATCH)
    return record


def read_reference_capture(root: Path, name: str) -> tuple[dict, dict]:
    """보관 원본을 다시 파싱해 해시·파싱 결과·수집 기록과 대조한다. `root`는 수집 구역 디렉터리다."""
    validate_name(name)
    with open_archive(root.parent, Path(root.name) / name) as directory:
        receipt = read_receipt(directory, "capture.json")
        if receipt.get("page") == GARBAGE:
            return _read_garbage(directory, receipt, name), receipt
        if (receipt.get("schema_version") != SCHEMA or receipt.get("capture_id") != name
                or receipt.get("page") != PAGES[0] or receipt.get("source_url") != SOURCE_URL
                or receipt.get("status") != "parsed" or not isinstance(receipt.get("raw"), dict)
                or receipt["raw"].get("file") != "page.html" or receipt.get("parsed_file") != "parsed.json"):
            raise ValueError(_INVALID_ARCHIVE)
        capture_timestamp(receipt.get("fetched_at"))
        raw = read_capture_file(directory, "page.html", DETAIL_MAX_BYTES)
        text, digest = decode_input(raw, f"{_LABEL} 원본")
        if receipt["raw"].get("sha256") != digest:
            raise ValueError("도서관 이용시간 원본 해시가 수집 기록과 다릅니다.")
        parsed = read_receipt(directory, "parsed.json")
        if parsed.get("parser_version") != PARSER_VERSION:
            raise ValueError("현재 파서와 다른 버전으로 만든 도서관 이용시간 기록입니다. 다시 수집해 주세요.")
        record = parse_library_hours(text)
        if (parsed != {"schema_version": RECORD_SCHEMA, "parser_version": PARSER_VERSION, "sha256": digest,
                       "record": record} or receipt.get("content_sha256") != content_sha256(record)):
            raise ValueError("도서관 이용시간 파싱 결과가 원본 또는 수집 기록과 다릅니다.")
    return record, receipt


def capture_reference(page: str, name: str, root: Path, *, previous: str | None = None,
                      max_pages: int | None = None) -> dict:
    """원본·파싱 결과·`capture.json`을 남기고, 이전 수집이 있으면 원본·표 내용 해시 변화를 기록한다.

    `max_pages`(1~40, 기본 40)와 수거요일의 쪽 묶음은 `garbage-schedule`에만 쓴다. 수거요일은 `previous` 비교를 하지 않는다.
    """
    validate_name(name)
    if page not in PAGES:
        raise ValueError("지원하지 않는 기준표입니다.")
    if page == GARBAGE:
        max_pages = GARBAGE_MAX_PAGES if max_pages is None else max_pages
        if previous is not None or type(max_pages) is not int or not 1 <= max_pages <= GARBAGE_MAX_PAGES:
            raise ValueError("생활쓰레기 수거요일은 이전 수집 비교 없이 1~40쪽 한도로만 받습니다.")
    elif max_pages is not None:
        raise ValueError("쪽 한도는 생활쓰레기 수거요일에만 씁니다.")
    earlier = None
    if previous is not None:
        if previous == name:
            raise ValueError("비교할 이전 수집은 이번 수집과 이름이 달라야 합니다.")
        _, earlier = read_reference_capture(root, previous)
        if earlier.get("page") != page:
            raise ValueError("이전 수집이 다른 기준표입니다.")
    # 받은 원본을 버리지 않도록 저장할 수 없는 경우는 요청 전에 거부한다. 묶음은 요청이 성공한 뒤에 만든다.
    if root.resolve() != root:
        raise ValueError("수집 디렉터리에 심볼릭 링크를 사용할 수 없습니다.")
    try:  # 일반 파일이거나 상위에 만들 수 없으면 여기서 막힌다.
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
    except OSError:
        raise ValueError("수집 디렉터리를 만들 수 없습니다.") from None
    info = root.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077
            or not os.access(root, os.R_OK | os.W_OK | os.X_OK)):  # bundle_directory가 읽기로 연다
        raise ValueError("수집 디렉터리는 실행 사용자만 접근하고 쓸 수 있어야 합니다.")
    if (root / name).exists() or (root / name).is_symlink():
        raise ValueError("이미 사용 중인 수집 이름입니다.")
    if page == GARBAGE:
        return _capture_garbage(name, root, max_pages)
    raw = fetch_page()
    fetched_at = datetime.now(UTC).isoformat()
    digest = hashlib.sha256(raw).hexdigest()
    record = parse_error = content = None
    try:
        record = parse_library_hours(decode_input(raw, f"{_LABEL} 원본")[0])
        content = content_sha256(record)
    except ValueError as error:
        parse_error = str(error)
    status = "parsed" if record is not None else "parse_failed"
    change = None
    if earlier is not None:
        change = {"capture_id": previous, "fetched_at": earlier["fetched_at"],
                  "raw_sha256": earlier["raw"]["sha256"], "content_sha256": earlier["content_sha256"],
                  "raw_changed": digest != earlier["raw"]["sha256"],
                  "content_changed": None if content is None else content != earlier["content_sha256"]}
    with bundle_directory(root, name) as directory:
        write_new(directory, "page.html", raw)
        if record is not None:
            write_receipt(directory, "parsed.json", {"schema_version": RECORD_SCHEMA, "parser_version": PARSER_VERSION,
                                                     "sha256": digest, "record": record})
        write_receipt(directory, "capture.json", {
            "schema_version": SCHEMA, "capture_id": name, "page": page, "source_url": SOURCE_URL,
            "fetched_at": fetched_at, "status": status, "raw": {"file": "page.html", "sha256": digest},
            "parsed_file": "parsed.json" if record is not None else None, "parser_version": PARSER_VERSION,
            "content_sha256": content, "parse_error": parse_error, "previous": change,
        })
    return {"capture_id": name, "status": status,
            "content_changed": None if change is None else change["content_changed"]}


def main() -> int:
    parser = CollectionArguments(description=__doc__)
    parser.add_argument("page", choices=PAGES)
    parser.add_argument("--name", required=True)
    parser.add_argument("--previous")
    parser.add_argument("--max-pages", type=int, help="garbage-schedule이 받을 최대 쪽 수(1~40, 기본 40).")
    parser.add_argument("--verify", action="store_true", help="새로 요청하지 않고 보관한 수집을 다시 대조한다.")
    args = parser.parse_args()
    if args.verify:
        try:
            record, receipt = read_reference_capture(REFERENCE_ROOT, args.name)
            if receipt["page"] != args.page or args.previous is not None or args.max_pages is not None:
                raise ValueError("재검증은 수집한 기준표 키와 이름만 받습니다.")
        except ValueError as error:
            print(f"기준표 재검증 실패: {error}", file=sys.stderr)
            return 1
        print(json.dumps({"capture_id": args.name, "status": receipt["status"], "verified": True,
                          "rows": len(record["rows"]) if record and "rows" in record else None}, ensure_ascii=False))
        return 0
    try:
        summary = capture_reference(args.page, args.name, REFERENCE_ROOT, previous=args.previous,
                                    max_pages=args.max_pages)
    except ValueError as error:
        print(f"기준표 수집 실패: {error}", file=sys.stderr)
        return 1
    except OSError:
        print("기준표 원본 또는 완료 기록을 저장할 수 없습니다.", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["status"] in ("parsed", "complete") else 2


if __name__ == "__main__":
    raise SystemExit(main())
