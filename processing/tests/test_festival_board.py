import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from processing.collection import media
from processing.collection.libraries import board_parser_version, parse_board_media, parse_board_notice
from processing.collection.library_listing import parse_board_listing
from processing.collection.official_web import BOARDS, board_detail_url, board_listing_path
from processing.tests import test_ccas_board as ccas
from processing.tests import test_town_boards as town
from processing.tests.test_board_notices import _listing, _notice, _row as _city_row
from processing.tests.test_edu_board import ATTACH, ATTACHMENT, FILE_SN, _edu_row

# 2026-11-28·29 실제 축제포털 공지 목록·상세에서 확인한 메뉴 번호와 폼 주소(게시판 번호는 시청과 같은 16)
MENU = "0401000000"
VIEW = f"/festival/bbs/view.do?ptIdx=16&amp;mId={MENU}"
LIST = f"/festival/bbs/list.do?ptIdx=16&amp;mId={MENU}"
# 허용값 밖의 text-wrap 값(합성). 실제 글의 text-wrap: pretty는 받는다.
DISALLOWED_STYLE = '<p class="0" style="text-wrap: wrap;">붙여 넣은 본문</p>'


def _link(number):
    return f'<a href="#" onclick="goPage({number}); return false;" title="{number}페이지로 이동">{number}</a>'


def _pager(current=1, total=6):
    """실제 목록처럼 현재 쪽은 `<span>`, 나머지 쪽은 이동 링크로 1쪽부터 나열한다."""
    pages = "".join(f"<span>{n}</span>" if n == current else _link(n) for n in range(1, total + 1))
    return f'<div class="bod_page">\n\t\t{pages}\n\n\t</div>'


def _row(notice_id, number="52"):
    file = '<td class="list_file"><img src="/common/img/board/etc.gif" alt="기타 파일"/></td>'
    return _edu_row(notice_id, number, board="16", menu=MENU).replace("</tr>", file + "</tr>")


def _festival_listing(rows, *, current=1, total=6, pager=None, action=LIST):
    return (f'<form id="list" name="list" action="{action}" method="post">'
            '<input id="page" name="page" type="hidden" value="1"/><div class="table_responsive">'
            '<p class="guide p_notice">모바일 사용시 표를 좌우로 이동하여 내용을 확인 할 수 있습니다.</p>'
            '<table class="bod_list taC"><thead><tr><th scope="col" class="list_num">번호</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>{_pager(current, total) if pager is None else pager}</form>').encode()


def _festival_notice(notice_id="200586", body="<p>합성 교통통제 본문</p>", view=VIEW, attachment="", context=""):
    script = f'<script>var yh = {{"mId": "{MENU}", "contextPath": "{context}"}};</script>'
    page = _notice(notice_id, body, view=view).replace("합성 시청 공지", "합성 축제포털 공지")
    return script + page.replace("</div></div>", "</div>" + attachment + "</div>", 1)


ROWS = _row("201721") + _row("200586", "51")


class FestivalRegistryTest(unittest.TestCase):
    def test_board_uses_festival_path_and_city_board_number(self):
        info = BOARDS["festival"]
        self.assertEqual((info.label, info.source, info.pt_idx, info.title_class, info.context_path,
                          info.check_list_form, info.page_links),
                         ("축제포털 공지", "festival_notice", "16", None, "", True, True))
        self.assertEqual(board_listing_path("festival"), "/festival/bbs/list.do?ptIdx=16&mId=0401000000")
        self.assertEqual(board_detail_url("festival", "200586"),
                         "https://www.anseong.go.kr/festival/bbs/view.do?bIdx=200586&mId=0401000000&ptIdx=16")
        self.assertEqual(board_parser_version("festival"), "festival-notice-parser-v1")
        self.assertEqual([key for key, board in BOARDS.items() if board.page_links], ["festival"])


class FestivalListingTest(unittest.TestCase):
    def parse(self, fixture, page=1):
        return parse_board_listing(fixture, board="festival", page=page)

    def test_total_pages_come_from_page_links(self):
        self.assertEqual(self.parse(_festival_listing(ROWS)), (6, ["201721", "200586"], []))
        self.assertEqual(self.parse(_festival_listing(ROWS, current=2), page=2), (6, ["201721", "200586"], []))
        self.assertEqual(self.parse(_festival_listing(ROWS, total=1)), (1, ["201721", "200586"], []))
        self.assertEqual(self.parse(_festival_listing(ROWS, current=10, total=10), page=10)[0], 10)

    def test_unobserved_page_links_fail_closed(self):
        group = ('<a href="#" onclick="goPage(11); return false; " class="btn_10next" title="다음 10페이지">'
                 '다음 10페이지</a>')
        page_num = '<p class="page_num">현재 페이지 <span class="bold red">1</span> / 전체 페이지 6</p>'
        for pager in (
            "",  # 페이지 이동 영역 없음
            _pager(total=10).replace("\n\n", group),  # 10쪽 초과 묶음 이동 버튼(시청 목록 형태)
            _pager(total=11),
            _pager().replace(_link(3), ""),  # 빠진 쪽
            _pager().replace(_link(2), "<span>2</span>"),  # 현재 쪽 둘
            _pager().replace("<span>1</span>", _link(1)),  # 현재 쪽 없음
            _pager().replace("<span>1</span>", "<span> 1</span>"),
            _pager().replace("<span>1</span>", '<span class="on">1</span>'),
            _pager().replace("<span>1</span>", "<span><b>1</b></span>"),
            _pager().replace(_link(2), _link(2).replace(' title', ' style="display:none" title')),
            _pager().replace(_link(2), _link(2).replace("2페이지로", "3페이지로")),
            _pager().replace(_link(2), _link(2).replace("goPage(2)", "goPage(7)")),
            _pager().replace("\n\n", "&#160;"),
            _pager().replace("\n\n", "<script>goPage(9);</script>"),
            # 브라우저는 `<!-->`·`<!--->`·`--!>`에서 주석을 닫아 7쪽 링크를 보여 준다.
            _pager().replace("\n\n", "<!-->" + _link(7) + "<!-- -->"),
            _pager().replace("\n\n", "<!--->" + _link(7) + "<!-- -->"),
            _pager().replace("\n\n", "<!-- x --!>" + _link(7) + "<!-- -->"),
            _pager().replace("\n\n", "<!-- <a class='btn_10next'>x</a> -->"),
            _pager().replace("\n\n", "<!DOCTYPE x>"),
            _pager().replace("\n\n", "<?x ?>"),
            _pager().replace("\n\n", "<![CDATA[ 7 ]]>"),
            _pager().replace('class="bod_page"', 'class="bod_page" id="x"'),
            _pager() + _pager(),
            page_num,
            page_num + _pager(),
            # 영역 밖 주석: 3.13.5는 `--\s*>`에서 닫아 6쪽 영역을 읽었고, 브라우저는 7쪽 영역만(D) 또는 영역 없이(E) 보여 준다.
            "<!--> " + _pager(total=7) + " --> <!-- -- > " + _pager() + " -->",
            "<!-- -- > " + _pager() + " -->",
            # 영역 밖 쪽 링크: 바로 뒤 링크, 영역 밖으로 옮겨진 묶음 버튼, 숨긴 영역 뒤 다른 class의 영역
            _pager() + _link(7),
            # 문자 참조로 쓴 영역 밖 이동 링크도 브라우저에서는 7쪽 링크다.
            _pager() + _link(7).replace("goPage", "&#103;oPage"),
            _pager() + _link(7).replace("goPage", "&#x67;oPage"),
            _pager(total=10) + f'<div class="bod_btn">{group}</div>',
            '<div hidden>' + _pager() + '</div>' + _pager(total=7).replace("bod_page", "paging"),
        ):
            with self.subTest(pager=pager), self.assertRaisesRegex(ValueError, "^축제포털 공지 목록 HTML 구조"):
                self.parse(_festival_listing(ROWS, pager=pager))
        before_table = _festival_listing(ROWS, pager="").replace(b"<div", _pager().encode() + b"<div", 1)
        for page in (before_table, _festival_listing(ROWS) + _pager(total=7).encode()):  # 폼 뒤 두 번째 영역
            with self.subTest(page=page[-80:]), self.assertRaisesRegex(ValueError, "^축제포털 공지 목록 HTML 구조"):
                self.parse(page)
        with self.assertRaisesRegex(ValueError, "^축제포털 공지 목록의 페이지 번호가 요청과"):
            self.parse(_festival_listing(ROWS, current=2))

    def test_listing_needs_festival_links_and_list_form(self):
        with self.assertRaisesRegex(ValueError, "^축제포털 공지 목록 HTML 구조"):
            self.parse(_festival_listing(_city_row("201721")))
        for action in (ccas.LIST, ""):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "^축제포털 공지 목록의 게시판이 요청과"):
                self.parse(_festival_listing(ROWS, action=action))
        # 다른 게시판은 페이지 이동 영역으로 전체 페이지 수를 읽지 않는다.
        with self.assertRaisesRegex(ValueError, "^문화도시 안성 공지 목록 HTML 구조"):
            parse_board_listing(_festival_listing(ROWS, action=ccas.LIST).replace(MENU.encode(), ccas.MENU.encode())
                                .replace(b"'16'", b"'1363'"), board="ccas", page=1)


class FestivalNoticeTest(unittest.TestCase):
    def test_notice_uses_shared_parser_and_checks_view_form(self):
        self.assertEqual(parse_board_notice(_festival_notice(), board="festival", notice_id="200586"), {
            "source": "festival_notice",
            "external_id": "200586",
            "title": "합성 축제포털 공지",
            "official_url": board_detail_url("festival", "200586"),
            "fields": {"description": "합성 교통통제 본문", "published_date": "2026-11-27"},
        })
        # 2026-11-28 실측: 축제포털 상세 경로가 문화도시 글을 문화도시 viewForm으로 열었다.
        for page, board in ((_festival_notice(view=ccas.VIEW), "festival"), (_festival_notice(view=None), "festival"),
                            (_festival_notice(), "ccas"), (_festival_notice(), "city")):
            with self.subTest(board=board, page=page[:80]), self.assertRaisesRegex(ValueError, "게시판이 요청과"):
                parse_board_notice(page, board=board, notice_id="200586")

    def test_attachment_and_disallowed_style(self):
        page = _festival_notice(attachment=ATTACHMENT)
        self.assertEqual(parse_board_media(page, board="festival", notice_id="200586")[0]["source_url"],
                         f"https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId={ATTACH}&fileSn={FILE_SN}")
        for parse in (parse_board_notice, parse_board_media):
            with self.subTest(parse=parse.__name__), self.assertRaisesRegex(ValueError, "^축제포털 공지 .*숨김·미확인"):
                parse(_festival_notice(body=DISALLOWED_STYLE), board="festival", notice_id="200586")


class FestivalPipelineTest(unittest.TestCase):
    def setUp(self):
        self.private = Path(self.enterContext(TemporaryDirectory())).resolve() / "private"
        self.private.mkdir(mode=0o700)
        notices = {"201721": _festival_notice("201721", body=DISALLOWED_STYLE), "200586": _festival_notice()}
        self.summary = town._capture(self.private, "festival", "festival", _festival_listing(ROWS, total=1),
                                     notices.__getitem__)

    def test_disallowed_style_stays_parse_failed_and_parsed_record_has_its_version(self):
        self.assertEqual((self.summary["status"], self.summary["selected"], self.summary["parsed"]), ("partial", 2, 1))
        directory = self.private / town.BOARD_SECTION / "festival"
        receipt = json.loads((directory / "batch.json").read_bytes())
        self.assertEqual(receipt["pages"][0]["reported_pages"], 1)
        self.assertEqual({item["web_id"]: item["status"] for item in receipt["items"]},
                         {"201721": "parse_failed", "200586": "parsed"})
        parsed = json.loads((directory / "parsed-200586.json").read_bytes())
        self.assertEqual((parsed["parser_version"], parsed["record"]["source"]),
                         ("festival-notice-parser-v1", "festival_notice"))

    def test_media_inspect_needs_the_id_on_a_festival_listing(self):
        page = _festival_notice(attachment=ATTACHMENT).encode()
        with patch.object(media, "fetch_board_detail", return_value=page) as fetch:
            for web_id, batch, error in (("200586", None, "--batch"), ("202581", "festival", "목록 원본에 없는 공지 번호")):
                with self.subTest(web_id=web_id), self.assertRaisesRegex(ValueError, f"^축제포털 공지.*{error}"):
                    media.inspect_notice(self.private, web_id, "rejected", board="festival", batch=batch)
            fetch.assert_not_called()
            media.inspect_notice(self.private, "200586", "notice", board="festival", batch="festival")
        self.assertEqual(media._notice(self.private, "notice")["listing_batch"], "festival")


class FestivalDuplicateTest(unittest.TestCase):
    """축제포털도 ptIdx 16이므로 같은 bIdx는 시청·문화도시·읍면동과 한 번호 공간에서 대조한다."""

    prepare = town.TownDuplicateTest.prepare

    def setUp(self):
        self.private = Path(self.enterContext(TemporaryDirectory())).resolve() / "private"
        self.private.mkdir(mode=0o700)
        town._capture(self.private, "festival", "festival", _festival_listing(ROWS, total=1), _festival_notice)
        town._capture(self.private, "city", "city", _listing(_city_row("201721") + _city_row("200586"), total=1).encode(),
                      town._city_notice)
        town._capture(self.private, "ccas", "ccas", ccas._ccas_listing(ccas._row("201721") + ccas._row("200586", "25"),
                                                                       total=1), ccas._ccas_notice)
        town._capture(self.private, "town-gongdo", "gongdo",
                      town._town_listing(_city_row("201721", menu=town.MENU) + _city_row("200586", menu=town.MENU),
                                         "gongdo", total=1),
                      lambda notice_id: town._town_notice(notice_id, "gongdo"))

    def test_same_notice_id_from_festival_and_other_boards_is_rejected(self):
        self.prepare("festival-201721", "board", "festival", "201721", "festival", "201721", 201721)
        for board, archive in (("city", "city"), ("ccas", "ccas"), ("town-gongdo", "gongdo")):
            with self.subTest(board=board), \
                    self.assertRaisesRegex(ValueError, "^공지 번호 201721의 문서가 D03 준비본 festival-201721에 다른"):
                self.prepare(f"{archive}-201721", "board", archive, "201721", board, "201721", 1)
        self.prepare("city-200586", "board", "city", "200586", "city", "200586", 200586)
        with self.assertRaisesRegex(ValueError, "^공지 번호 200586의 문서가 D03 준비본 city-200586에 다른"):
            self.prepare("festival-200586", "board", "festival", "200586", "festival", "200586", 2)
        self.assertFalse((self.private / "collection-d03" / "festival-200586").exists())


if __name__ == "__main__":
    unittest.main()
