"""안성시 도서관·시청·안성배움e·읍면동·문화도시 안성·축제포털 공지 목록의 페이지 정보와 게시물 번호를 읽는다."""

import re

from .html_tokens import PinnedHTMLParser
from .official_web import board as board_info, board_listing_path


_PAGE_LABEL = re.compile(
    r"현재 페이지\s+([1-9][0-9]{0,17})\s*/\s*전체 페이지\s+([1-9][0-9]{0,17})"
)
_LIBRARY_MENU = "0401010000"
_ROW_NUMBER = re.compile(r"[1-9][0-9]{0,17}")
_IGNORED_TAGS = {"script", "style", "template", "noscript"}
# 같은 페이지 이동 렌더러가 10쪽을 넘으면 처음·이전 10·다음 10·끝 버튼을 붙인다(2026-11-28 시청 143쪽 목록).
_PAGE_LINKS_MAX = 10


def _notice_link(menu: str, pt_idx: str) -> re.Pattern:
    return re.compile(r"goTo\.view\('list',\s*'([1-9][0-9]{0,17})',\s*'" + pt_idx + r"',\s*'" + menu
                      + r"'\);\s*return false;")


class _ListingParser(PinnedHTMLParser):
    """`detect_pins`가 거짓이면 기존 도서관 목록과 같은 기준으로만 행을 읽는다.

    태그·주석 경계는 공용 브라우저 기준 규칙을 따른다. 그래야 페이지 이동 영역 밖 주석(`<!-- -- >` 등)이
    Python 버전마다 다르게 닫혀 쪽 링크가 숨거나 드러나지 않는다.
    """

    def __init__(self, menu: str, invalid: str, *, detect_pins: bool, pt_idx: str = "16",
                 list_form: tuple[str, str] | None = None, page_links: bool = False):
        super().__init__()
        self.page_links = page_links
        self.attribute_page_links = 0
        # 읽는 중인 div.bod_page의 (현재 쪽 여부, 번호) 목록과 열린 span·a. 없으면 None이다.
        self.pager: list[tuple[bool, int]] | None = None
        self.pager_tag: tuple[str, list] | None = None
        self.pager_text: list[str] = []
        # (기대 action, 불일치 오류). 없으면 기존 게시판처럼 action을 보지 않는다.
        self.list_form = list_form
        self.link = _notice_link(menu, pt_idx)
        self.invalid = invalid
        self.detect_pins = detect_pins
        self.rows: list[tuple[str, bool]] = []
        self.seen: set[str] = set()
        self.number: list[str] | None = None
        self.number_open = False
        self.number_images: list[str] = []
        self.in_form = False
        self.form_closed = False
        self.table_sections: list[str] = []
        self.table_seen = False
        self.body_seen = False
        self.ignored_depth = 0
        self.page_text: list[str] | None = None
        self.page_info: tuple[int, int] | None = None
        self.row_id: str | None = None

    def markup_error(self) -> ValueError:
        return ValueError(self.invalid)

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        # 속성 값은 문자 참조를 푼 값이다. `&#103;oPage`처럼 원본 바이트로는 안 보이는 이동 링크도 센다.
        self.attribute_page_links += sum((value or "").lower().count("gopage") for _, value in attrs)
        if self.pager is not None:
            self._start_pager_tag(tag, attrs)
            return
        if tag in _IGNORED_TAGS:
            self.ignored_depth += 1
        if self.ignored_depth:
            return
        attributes = dict(attrs)
        if tag == "form":
            if self.in_form:
                raise ValueError(self.invalid)
            if attributes.get("id") == "list":
                if self.form_closed or sum(key == "id" for key, _ in attrs) != 1:
                    raise ValueError(self.invalid)
                if self.list_form and [value for key, value in attrs if key == "action"] != [self.list_form[0]]:
                    raise ValueError(self.list_form[1])
                self.in_form = True
            return
        if not self.in_form:
            return
        classes = (attributes.get("class") or "").split()
        if self.page_links and tag == "div" and "bod_page" in classes:
            # 실제 축제포털 목록 1·2쪽처럼 목록 표가 끝난 뒤 속성이 class 하나뿐인 영역만 받는다.
            if self.page_info is not None or not self.body_seen or self.table_sections or attrs != [("class", "bod_page")]:
                raise ValueError(self.invalid)
            self.pager = []
            return
        if tag == "p" and "page_num" in classes:
            if self.page_links or self.page_text is not None or self.page_info is not None or self.table_sections:
                raise ValueError(self.invalid)
            self.page_text = []
        if tag == "table":
            if self.table_sections or ("bod_list" in classes and self.table_seen):
                raise ValueError(self.invalid)
            if "bod_list" in classes:
                self.table_seen = True
                self.table_sections.append(tag)
        elif self.table_sections:
            self._start_table_tag(tag, attrs)

    def _start_table_tag(self, tag, attrs):
        current = self.table_sections[-1]
        if tag == "tbody":
            if current != "table" or self.body_seen:
                raise ValueError(self.invalid)
            self.body_seen = True
            self.table_sections.append(tag)
        elif tag == "tr" and "tbody" in self.table_sections:
            if current != "tbody":
                raise ValueError(self.invalid)
            self.row_id = None
            self.number, self.number_open, self.number_images = None, False, []
            self.table_sections.append(tag)
        elif tag == "a" and current == "tr":
            handlers = [(value or "").strip() for key, value in attrs if key == "onclick"]
            if not any(handler.startswith("goTo.view") for handler in handlers):
                return
            match = self.link.fullmatch(handlers[0]) if len(handlers) == 1 else None
            if match is None or self.row_id is not None:
                raise ValueError(self.invalid)
            self.row_id = match[1]
        if self.detect_pins and current == "tr":
            self._start_number_tag(tag, attrs)

    def _start_number_tag(self, tag, attrs):
        """번호 칸은 숫자 또는 `공지` 아이콘 하나만 허용해 고정 글을 추정하지 않는다."""
        if tag in ("td", "th"):
            self.number_open = False
            classes = [value for key, value in attrs if key == "class"]
            if len(classes) > 1:
                raise ValueError(self.invalid)
            if tag == "td" and "list_num" in ((classes[0] or "") if classes else "").split():
                if self.number is not None:
                    raise ValueError(self.invalid)
                self.number, self.number_open = [], True
        elif self.number_open:
            alts = [value for key, value in attrs if key == "alt"]
            if tag != "img" or len(alts) != 1:
                raise ValueError(self.invalid)
            self.number_images.append(alts[0])

    def _start_pager_tag(self, tag, attrs):
        """페이지 이동 영역에는 현재 쪽 `<span>`과 다른 쪽 `<a>`만 나란히 있어야 한다(버튼·숨김 요소 거부)."""
        if self.pager_tag is not None or tag not in ("span", "a"):
            raise ValueError(self.invalid)
        self.pager_tag, self.pager_text = (tag, attrs), []

    def _end_pager_tag(self, tag):
        if self.pager_tag is None:
            if tag != "div":
                raise ValueError(self.invalid)
            numbers = [number for _, number in self.pager]
            current = [number for is_current, number in self.pager if is_current]
            # 묶음 이동 버튼 없이 1쪽부터 빠짐없이 나열된 경우만 전체 페이지 수로 본다.
            if len(current) != 1 or numbers != list(range(1, len(numbers) + 1)) or len(numbers) > _PAGE_LINKS_MAX:
                raise ValueError(self.invalid)
            self.page_info = (current[0], len(numbers))
            self.pager = None
            return
        name, attrs = self.pager_tag
        number = "".join(self.pager_text)
        if tag != name or _ROW_NUMBER.fullmatch(number) is None:
            raise ValueError(self.invalid)
        expected = [] if name == "span" else [
            ("href", "#"), ("onclick", f"goPage({number}); return false;"), ("title", f"{number}페이지로 이동")]
        if attrs != expected:
            raise ValueError(self.invalid)
        self.pager.append((name == "span", int(number)))
        self.pager_tag = None

    def handle_data(self, data):
        super().handle_data(data)
        if self.pager is not None:
            if self.pager_tag is not None:
                self.pager_text.append(data)
            elif data.strip(" \t\n\r\f"):
                raise ValueError(self.invalid)
            return
        if self.page_text is not None and not self.ignored_depth:
            self.page_text.append(data)
        if self.number_open and self.number is not None and not self.ignored_depth:
            self.number.append(data)

    def _reject_in_pager(self, data):
        """페이지 이동 영역 안의 주석·선언·처리 지시·CDATA는 실제 목록에 없던 표기라 거부한다."""
        if self.pager is not None:
            raise ValueError(self.invalid)

    handle_comment = handle_decl = handle_pi = unknown_decl = _reject_in_pager

    def handle_endtag(self, tag):
        if self.pager is not None:
            self._end_pager_tag(tag)
            return
        if self.ignored_depth:
            if tag in _IGNORED_TAGS:
                self.ignored_depth -= 1
            return
        if not self.in_form:
            return
        if tag in ("td", "th"):
            self.number_open = False
        if tag == "form":
            if not self.body_seen or self.table_sections or self.page_info is None:
                raise ValueError(self.invalid)
            self.in_form = False
            self.form_closed = True
        elif tag == "p" and self.page_text is not None:
            label = " ".join("".join(self.page_text).split())
            match = _PAGE_LABEL.fullmatch(label)
            if match is None:
                raise ValueError(self.invalid)
            self.page_info = (int(match[1]), int(match[2]))
            self.page_text = None
        elif self.table_sections and tag in {"table", "tbody", "tr"}:
            current = self.table_sections[-1]
            if tag == "tr" and current == "table":
                return
            if tag != current:
                raise ValueError(self.invalid)
            if tag == "tr":
                self._end_row()
            self.table_sections.pop()

    def _end_row(self):
        self.number_open = False
        if self.row_id is None or len(self.rows) == 100:
            raise ValueError(self.invalid)
        pinned = False
        if self.detect_pins:
            number = "".join(self.number or []).strip()
            if self.number is None or not (
                (self.number_images == ["공지"] and not number)
                or (not self.number_images and _ROW_NUMBER.fullmatch(number))
            ):
                raise ValueError(self.invalid)
            pinned = bool(self.number_images)
        elif self.row_id in self.seen:
            raise ValueError(self.invalid)
        self.seen.add(self.row_id)
        self.rows.append((self.row_id, pinned))


def _parse(raw: bytes, page: int, menu: str, label: str, *, detect_pins: bool,
           pt_idx: str = "16", list_action: str | None = None,
           page_links: bool = False) -> tuple[int, list[tuple[str, bool]]]:
    invalid = f"{label} 목록 HTML 구조가 올바르지 않습니다."
    if type(page) is not int or page < 1 or not isinstance(raw, bytes) or b"\x00" in raw:
        raise ValueError(invalid)
    mismatch = f"{label} 목록의 게시판이 요청과 일치하지 않습니다."
    parser = _ListingParser(menu, invalid, detect_pins=detect_pins, pt_idx=pt_idx,
                            list_form=(list_action, mismatch) if list_action else None, page_links=page_links)
    try:
        parser.feed(raw.decode("utf-8-sig"))
        parser.close()
    except (UnicodeDecodeError, AssertionError):
        raise ValueError(invalid) from None
    if not parser.form_closed or parser.ignored_depth or not parser.rows or parser.page_info is None:
        raise ValueError(invalid)
    current_page, total_pages = parser.page_info
    # 영역 밖 쪽 링크·묶음 버튼·두 번째 영역을 놓치지 않도록, 원본의 goPage와 문자 참조를 푼 속성 값의 goPage가 모두
    # 영역의 이동 링크 수와 같아야 받는다. shortcut: 스크립트가 글자를 조립해 만든 링크는 못 센다.
    if page_links and (raw.lower().count(b"gopage") != total_pages - 1 or parser.attribute_page_links != total_pages - 1):
        raise ValueError(invalid)
    if current_page != page or current_page > total_pages:
        raise ValueError(f"{label} 목록의 페이지 번호가 요청과 일치하지 않습니다.")
    return total_pages, parser.rows


def parse_library_listing(raw: bytes, *, page: int) -> tuple[int, list[str]]:
    """요청 페이지와 대조한 전체 페이지 수 및 원래 순서의 게시물 번호를 반환한다."""
    total_pages, rows = _parse(raw, page, _LIBRARY_MENU, "도서관 공지", detect_pins=False)
    return total_pages, [notice_id for notice_id, _ in rows]


def parse_board_listing(raw: bytes, *, board: str, page: int) -> tuple[int, list[str], list[str]]:
    """전체 페이지 수와 번호가 붙은 글, 매 페이지에 반복되는 상단 고정 글을 원래 순서로 나누어 반환한다."""
    info = board_info(board)
    label = info.label
    total_pages, rows = _parse(raw, page, info.menu, label, detect_pins=True, pt_idx=info.pt_idx,
                               list_action=board_listing_path(board) if info.check_list_form else None,
                               page_links=info.page_links)
    numbered = [notice_id for notice_id, pinned in rows if not pinned]
    pinned = [notice_id for notice_id, pinned in rows if pinned]
    if not numbered:
        raise ValueError(f"{label} 목록에 번호가 붙은 글이 없습니다.")
    for ids in (numbered, pinned):
        if len(set(ids)) != len(ids):
            raise ValueError(f"{label} 목록에 같은 게시물 번호가 있습니다.")
    return total_pages, numbered, pinned
