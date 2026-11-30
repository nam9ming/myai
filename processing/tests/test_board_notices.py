import time
import unittest
from unittest.mock import patch

from processing.collection.libraries import (
    BOARD_PARSER_VERSIONS, board_parser_version, parse_board_media, parse_board_notice, parse_library_media,
    parse_library_notice,
)
from processing.collection.library_listing import parse_board_listing, parse_library_listing
from processing.collection.official_web import (
    BOARDS, SourceHTTPError, board_detail_url, fetch_board_detail, fetch_board_listing,
)


def _link(notice_id, menu="0501010000"):
    return f"""<a href="#" onclick="goTo.view('list','{notice_id}','16','{menu}'); return false;">공지</a>"""


def _row(notice_id, *, number="1", pinned=False, menu="0501010000"):
    cell = '<img src="/common/img/board/icon_notice.gif" alt="공지"/>' if pinned else number
    return (f'<tr><td class="list_num">{cell}</td><td class="list_tit taL">{_link(notice_id, menu)}</td>'
            '<td class="list_part">부서</td><td class="list_date">2026-11-27</td></tr>')


def _listing(rows, *, current=1, total=3):
    return f"""<form id="list">
      <p class="page_num">현재 페이지 <span class="bold red">{current}</span> / 전체 페이지 {total}</p>
      <table class="bod_list taC"><thead><tr><th>번호</th><th>제목</th></tr></thead>
      <tbody>{rows}</tbody></table></form>"""


CITY_VIEW = "/portal/bbs/view.do?ptIdx=16&amp;mId=0501010000"
LIBRARY_VIEW = "/library/bbs/view.do?ptIdx=16&amp;mId=0401010000"


IMAGE = "/common/imgView.do?attachId=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa&amp;fileSn=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb&amp;mode=origin"


def _notice(notice_id="203043", body="<p>합성 본문</p>", view=CITY_VIEW):
    form = f'<form id="viewForm" action="{view}" method="post"></form>' if view else ""
    return f"""{form}<input type="hidden" name="bIdx" value="{notice_id}"/>
    <div class="bod_wrap"><div class="bod_view"><h4>합성 시청 공지</h4>
      <div class="view_info"><ul class="clFix"><li class="view_date"><span>등록일</span> : 2026-11-27</li></ul></div>
      <div class="view_cont">{body}</div></div></div>"""


class BoardTransportTest(unittest.TestCase):
    def test_city_board_urls_are_fixed(self):
        self.assertEqual(board_detail_url("city", "203043"),
                         "https://www.anseong.go.kr/portal/bbs/view.do?bIdx=203043&mId=0501010000&ptIdx=16")
        for board, notice_id in (("library", "1"), ("other", "1"), ("city", "0"), ("city", "1" * 19), ("city", 1)):
            with self.subTest(board=board, notice_id=notice_id), self.assertRaises(ValueError):
                board_detail_url(board, notice_id)

    @patch("processing.collection.official_web.HTTPSConnection")
    def test_fetches_post_page_and_get_detail(self, connect):
        response = connect.return_value.getresponse.return_value.__enter__.return_value
        response.status, response.getheader.return_value, response.read.return_value = 200, None, b"ok"
        self.assertEqual(fetch_board_listing("city", 2, limit=64), b"ok")
        self.assertEqual(fetch_board_detail("city", "203043", limit=64), b"ok")
        listing, detail = connect.return_value.request.call_args_list
        self.assertEqual(listing.args, ("POST", "/portal/bbs/list.do?ptIdx=16&mId=0501010000"))
        self.assertEqual(listing.kwargs["body"], b"page=2")
        self.assertEqual(detail.args, ("GET", "/portal/bbs/view.do?bIdx=203043&mId=0501010000&ptIdx=16"))
        self.assertNotIn("body", detail.kwargs)
        for args in (("city", 0), ("city", True), ("library", 1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                fetch_board_listing(*args, limit=64)
        response.status = 403
        with self.assertRaises(SourceHTTPError):
            fetch_board_detail("city", "1", limit=64)


class BoardListingTest(unittest.TestCase):
    def test_pinned_rows_are_separated_from_numbered_rows(self):
        rows = _row("201926", pinned=True) + _row("185869", pinned=True) + _row("203066", number="1424")
        fixture = _listing(rows + _row("203062", number="1423"), current=2, total=143)
        self.assertEqual(parse_board_listing(fixture.encode(), board="city", page=2),
                         (143, ["203066", "203062"], ["201926", "185869"]))

    def test_pinned_notice_may_also_appear_as_a_numbered_row(self):
        fixture = _listing(_row("201926", pinned=True) + _row("201926", number="1300"))
        self.assertEqual(parse_board_listing(fixture.encode(), board="city", page=1), (3, ["201926"], ["201926"]))

    def test_reads_multiline_markup_with_omitted_cell_end_tags(self):
        rows = """
        <tr>
          <td class="list_num">
            <img src="/common/img/board/icon_notice.gif" alt="공지"/>
          <td class="list_tit taL ">
            <a href="#" onclick="goTo.view('list','201926','16','0501010000'); return false;">
              <b>합성 고정 글</b></a>
          <td class="list_file">
        </tr>
        <tr>
          <td class="list_num">
            1424
          <td class="list_tit taL ">
            <a href="#" onclick="goTo.view('list','203066','16','0501010000'); return false;">합성 글
              <span class="ico_new"><span class="blind">새 글</span></span></a>
          <td class="list_date">2026-11-27
        </tr>"""
        self.assertEqual(parse_board_listing(_listing(rows).encode(), board="city", page=1),
                         (3, ["203066"], ["201926"]))
        library = rows.replace("0501010000", "0401010000")
        self.assertEqual(parse_library_listing(_listing(library).encode(), page=1), (3, ["201926", "203066"]))

    def test_rejects_unrecognized_number_cells(self):
        number_cell = '<td class="list_num">1</td>'
        for replacement in (
            '<td class="list_num"><span>공지</span></td>', "", '<td class="list_num"></td>',
            '<td class="list_num">-</td>', '<td class="list_num"><img alt="공지"/><img alt="new"/></td>',
            '<td class="list_num" class="x">1</td>', '<td class="list_num"><img alt="x" alt="공지"/></td>',
            '<td class="list_num"><img alt="새글"/></td>', '<td class="list_num">1</td><td class="list_num">2</td>',
            '<td class>1</td>',
        ):
            fixture = _listing(_row("5").replace(number_cell, replacement))
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError, "^시청 공지 목록"):
                parse_board_listing(fixture.encode(), board="city", page=1)

    def test_rejects_page_with_only_pinned_rows(self):
        with self.assertRaisesRegex(ValueError, "번호가 붙은 글이 없습니다"):
            parse_board_listing(_listing(_row("5", pinned=True), current=2).encode(), board="city", page=2)

    def test_rejects_other_board_ambiguous_pin_or_duplicates(self):
        for rows in (
            _row("5", menu="0401010000"),
            _row("5").replace(">1<", '><img alt="공지"/>1<'),
            _row("5", pinned=True) * 2,
            _row("5") * 2,
        ):
            with self.subTest(rows=rows[:80]), self.assertRaises(ValueError):
                parse_board_listing(_listing(rows).encode(), board="city", page=1)
        with self.assertRaises(ValueError):
            parse_board_listing(_listing(_row("5")).encode(), board="library", page=1)

    def test_library_listing_keeps_previous_combined_result(self):
        rows = _row("9", pinned=True, menu="0401010000") + _row("8", menu="0401010000")
        self.assertEqual(parse_library_listing(_listing(rows).encode(), page=1), (3, ["9", "8"]))
        number_cell = '<td class="list_num">1</td>'
        for replacement in ('<td class="list_num"><img alt="새글"/></td>', '<td class="list_num"><img alt="공지"/>3</td>',
                            '<td class="list_num">1</td><td class="list_num">2</td>', ""):
            row = _row("7", menu="0401010000").replace(number_cell, replacement)
            with self.subTest(replacement=replacement):
                self.assertEqual(parse_library_listing(_listing(row).encode(), page=1), (3, ["7"]))
        duplicate = _listing(_row("9", menu="0401010000") * 2, current=2, total=1)
        with self.assertRaisesRegex(ValueError, "구조가 올바르지"):
            parse_library_listing(duplicate.encode(), page=2)
        with self.assertRaises(ValueError):
            parse_library_listing(_listing(_row("9", pinned=True, menu="0401010000")
                                           + _row("9", menu="0401010000")).encode(), page=1)


class BoardNoticeTest(unittest.TestCase):
    def test_city_notice_uses_board_url_and_source(self):
        record = parse_board_notice(_notice(), board="city", notice_id="203043")
        self.assertEqual({key: BOARD_PARSER_VERSIONS[key] for key in ("city", "edu")},
                         {"city": "city-notice-parser-v3", "edu": "edu-notice-parser-v3"},
                         "게시판의 출력·허용 규칙을 바꾸면 그 게시판의 파서 버전을 올린다.")
        self.assertEqual(set(BOARD_PARSER_VERSIONS), set(BOARDS), "모든 게시판에 파서 버전이 있어야 한다.")
        for board in ("library", "other", None):
            with self.subTest(board=board), self.assertRaises(ValueError):
                board_parser_version(board)
        flagged = parse_board_notice(_notice(body='<p>본문</p><p><img src="/x.png" alt=""></p>'),
                                     board="city", notice_id="203043")
        self.assertEqual(flagged["review_flags"], ["inline_image"])
        self.assertEqual(record, {
            "source": "city_notice",
            "external_id": "203043",
            "title": "합성 시청 공지",
            "official_url": board_detail_url("city", "203043"),
            "fields": {"description": "합성 본문", "published_date": "2026-11-27"},
        })

    def test_city_notice_checks_id_before_reading_html(self):
        with self.assertRaisesRegex(ValueError, "18자리"):
            parse_board_notice("\x00", board="city", notice_id="1" * 19)

    def test_city_notice_errors_name_the_board(self):
        with self.assertRaisesRegex(ValueError, "^시청 공지 .*번호"):
            parse_board_notice(_notice("1"), board="city", notice_id="203043")
        with self.assertRaisesRegex(ValueError, "^시청 공지 본문 텍스트.*이미지"):
            parse_board_notice(_notice(body='<p><img src="/x.png" alt=""></p>'), board="city", notice_id="203043")
        with self.assertRaises(ValueError):
            parse_board_notice(_notice(), board="library", notice_id="203043")

    def test_notice_html_must_belong_to_the_requested_board(self):
        for view in (None, LIBRARY_VIEW, "/portal/bbs/view.do?ptIdx=16&amp;mId=0501020000"):
            with self.subTest(view=view), self.assertRaisesRegex(ValueError, "게시판"):
                parse_board_notice(_notice(view=view), board="city", notice_id="203043")
        for fixture in (_notice() + _notice(), _notice().replace('id="viewForm"', 'id="viewForm" id="x"')):
            with self.assertRaises(ValueError):
                parse_board_notice(fixture, board="city", notice_id="203043")
        with self.assertRaisesRegex(ValueError, "^도서관 공지 .*게시판"):
            parse_library_notice(_notice(view=CITY_VIEW), notice_id="203043")
        for duplicated in ('id="viewForm" id="x"', 'id="x" id="viewForm"'):
            fixture = _notice(view=LIBRARY_VIEW).replace('id="viewForm"', duplicated)
            with self.subTest(duplicated=duplicated), self.assertRaisesRegex(ValueError, "속성이 중복"):
                parse_library_notice(fixture, notice_id="203043")
        self.assertEqual(parse_library_notice(_notice(view=LIBRARY_VIEW), notice_id="203043")["source"],
                         "library_notice")

    def test_hidden_elements_in_body_are_rejected(self):
        """브라우저 표시를 확정할 수 없으므로 hidden 요소가 있는 본문 영역은 추정하지 않고 거부한다."""
        pages = [
            _notice().replace("<h4>", "<h4 hidden>"),
            _notice().replace('<div class="bod_view">', '<div class="bod_view" hidden>'),
            _notice(body='<p>앞</p><p hidden>숨김<div>보이는 조건</div></p>'),
            _notice(body='<ul><li hidden>숨김<li>보임</ul>'),
            _notice(body='<p>본문<img hidden src="/common/imgView.do" alt=""></p>'),
            _notice(body='<p>앞</p><div hidden/><p>뒤</p>'),
            _notice(body='<p hidden style="display:block">보이는 조건</p>'),
            _notice(body='<dl><dd hidden><a href="#">첨부</a></dd></dl>'),
            _notice().replace("</div></div></div>",
                              '</div><dl class="view_file"><dd hidden><a href="#" onclick="x">첨부</a></dd></dl></div></div>'),
            _notice(body='<p>앞</p><svg><style><div hidden></style></svg><p>본문</p>'),
            _notice(body='<p>앞</p><math><style>x</style></math>'),
            _notice(body='<p>앞</p><!--><div hidden>--><p>본문</p>'),
            _notice(body='<p>앞</p><!-- a --!><p>본문</p>'),
            _notice(body='<p>앞</p><!-- a --!><div hidden>--><p>본문</p>'),
            _notice(body='<p>앞</p><![CDATA[><div hidden>]]><p>본문</p>'),
            _notice(body='<p style="display: none">숨김</p>'),
            _notice(body='<p style="color:red; VISIBILITY:hidden">숨김</p>'),
            _notice(body='<style>.x{display:none}</style><p class="x">숨김</p>'),
            _notice(body='<noscript>숨김</noscript>'),
            _notice(body='<iframe>숨김</iframe>'),
            _notice(body='<details><summary>요약</summary>숨김</details>'),
            _notice(body='<dialog>숨김</dialog>'),
            _notice(body='<title>숨김</title>'),
            _notice().replace('<div class="bod_view">', '<div class="bod_view" style="display:none">'),
            _notice(body='<p style="display:none" style="color:red">숨김</p>'),
            _notice(body='<p class="a" class="b">본문</p>'),
            _notice(body='<p style="display:/**/none">숨김</p>'),
            _notice(body='<p style="display:\\6e one">숨김</p>'),
            _notice(body='<p style="opacity: 0">숨김</p>'),
            _notice(body='<p style="opacity:0.0">숨김</p>'),
            _notice(body='<p style="font-size:0px">숨김</p>'),
            _notice(body='<p style="visibility: collapse">숨김</p>'),
            _notice(body='<p style="content-visibility:hidden">숨김</p>'),
            _notice(body='<svg><text>숨김</text></svg>'),
            _notice(body='<math><mi>숨김</mi></math>'),
            _notice(body='<p>앞</p><!--->보임-->'),
            _notice(body='<p>앞</p><script><!--<script></script>--><p>숨김</p>'),
            *(_notice(body=f'<{tag}>숨김</{tag}>') for tag in (
                'video', 'audio', 'canvas', 'object', 'noembed', 'noframes', 'datalist', 'rp', 'select', 'xmp',
                'textarea')),
            *(_notice(body=f'<p style="{style}">숨김</p>') for style in (
                'position:absolute;left:-9999px', 'text-indent:-9999px', 'margin-left: -120px',
                'width:0;height:0;overflow:hidden', 'transform:scale(0)', 'clip-path:inset(50%)',
                'color:transparent', 'color: rgba(0,0,0,0)', 'opacity:0.001', 'opacity:calc(0)',
                'font-size:calc(0px)')),
        ]
        for page in pages:
            with self.subTest(page=page[-90:]):
                with self.assertRaisesRegex(ValueError, "^시청 공지 .*(숨김|해석이 갈리는)"):
                    parse_board_notice(page, board="city", notice_id="203043")
                with self.assertRaisesRegex(ValueError, "숨김|해석이 갈리는"):
                    parse_board_media(page, board="city", notice_id="203043")
                library = page.replace(CITY_VIEW, LIBRARY_VIEW)
                with self.assertRaisesRegex(ValueError, "^도서관 공지 .*(숨김|해석이 갈리는)"):
                    parse_library_notice(library, notice_id="203043")
                with self.assertRaisesRegex(ValueError, "숨김|해석이 갈리는"):
                    parse_library_media(library, notice_id="203043")
        outside = ('<div hidden><span>메뉴</span></div><p style="display:none;position:absolute">메뉴</p>'
                   '<svg><title>아이콘</title></svg>' + _notice())
        self.assertEqual(parse_board_notice(outside, board="city", notice_id="203043")["title"], "합성 시청 공지")
        self.assertEqual(parse_board_media(outside, board="city", notice_id="203043"), [])
        library = outside.replace(CITY_VIEW, LIBRARY_VIEW)
        self.assertEqual(parse_library_notice(library, notice_id="203043")["title"], "합성 시청 공지")
        self.assertEqual(parse_library_media(library, notice_id="203043"), [])
        page_script = '<script>var x = "<div hidden>"; /*<!-- Al Chat -- >*/</script><template><p hidden>틀</p></template>'
        shown = page_script + _notice(
            body='<p>본문</p><!-- 정상 주석 --><!---->'
                 '<script src="/dwr/engine.js"></script><p style="color:red">강조</p>'
                 '<p style="opacity:0.95; font-size:16px; display:inline-block; font-family:\'맑은 고딕\';'
                 ' text-indent:-31.4pt; padding-left:31.4pt; letter-spacing:-0.57px; background-color: rgba(0,0,0,0.1);'
                 ' max-width:800px; overflow:hidden">글꼴</p>'
                 '<p style="overflow-wrap: break-word; text-wrap: pretty; margin-inline: 0px; margin-block: 0.75rem;'
                 ' white-space-collapse: collapse">붙여 넣은 서식</p>'
                 '<p style="text-size-adjust: none; line-height: inherit">축제 서식</p>'
                 '<div contenteditable="true" style="display: flex; flex-direction: column; gap: 10px">'
                 '<p style="print-color-adjust: exact"><span style="text-decoration: underline">밑줄</span></p></div>'
                 '<p>&lt;!-- 예시 문구</p><!-- 메모 -- ><p>숨은 내용</p> --><p>끝</p>') + (
            '<svg><title>마이크 권한이 필요합니다.</title></svg>')
        self.assertEqual(parse_board_notice(shown, board="city", notice_id="203043")["fields"]["description"],
                         "본문\n강조\n글꼴\n붙여 넣은 서식\n축제 서식\n밑줄\n<!-- 예시 문구\n끝")
        # 내어쓰기는 왼쪽 여백을 개별·단축·inline 속성 어느 것으로 줘도 받는다(자동 리뷰 지적).
        for style in ('text-indent:-24pt; padding:0 0 0 24pt', 'text-indent:-24pt; margin:0pt 0px 0pt 24pt',
                      'text-indent:-24pt; padding-left:24pt', 'text-indent:-24pt; margin-inline:24pt 0',
                      'text-indent:-24pt; margin-left:12pt; padding-left:12pt'):
            with self.subTest(style=style):
                self.assertEqual(parse_board_notice(_notice(body=f'<p style="{style}">내어쓴 문단</p>'), board="city",
                                                    notice_id="203043")["fields"]["description"], "내어쓴 문단")
        # 작은 <font size>는 줄 높이를 넘지 않아 받는다(`-0000`은 3단계).
        for size in ('1', '-0000', '-2'):
            self.assertEqual(parse_board_notice(_notice(body=f'<div style="line-height:16px"><font size="{size}">작은 글</font></div>'),
                                                board="city", notice_id="203043")["fields"]["description"], "작은 글")
        # 실제 HWP 빈 줄 문단(5pt &nbsp;)과 -1.4pt 자간 제목, inherit 크기 제목은 받는다(세 번째 독립 검토·자동 리뷰).
        for body, text in (('<p style="font-size: 5.0pt; line-height: 140%">&nbsp;</p><p>본문</p>', '본문'),
                           ('<p><span style="letter-spacing: -1.4pt; font-size: 18.0pt">공사 안내</span></p>', '공사 안내'),
                           ('<h1 style="font-size:inherit; line-height:16px">제목</h1>', '제목'),
                           ('<div style="border-radius: 8px; overflow: hidden"><p>카드 안 글</p></div>', '카드 안 글'),
                           # 잘림 상자 안이라도 블록이 끝나면 새 줄이라 이어 세지 않는다(자동 리뷰 지적).
                           ('<div style="overflow:hidden"><p>' + 'a' * 15 + '</p>' + 'b' * 15 + '</div>', 'a' * 15 + '\n' + 'b' * 15),
                           ('<div style="overflow:hidden">' + 'W' * 30 + '<wbr>' + 'W' * 30 + '</div>', 'W' * 60),
                           ('<div style="overflow:hidden"><span style="display:block">' + 'a' * 20 + '</span><span style="display:block">'
                            + 'b' * 20 + '</span></div>', 'a' * 20 + 'b' * 20),
                           ('<div style="overflow:hidden"><section>' + 'a' * 20 + '</section><section>' + 'b' * 20 + '</section></div>', 'a' * 20 + 'b' * 20),
                           ('<span style="opacity:0.95"><span style="opacity:0.95">두 겹</span></span>', '두 겹'),
                           ('<div style="overflow:hidden"><span style="padding:2px 10px; margin-right:6px">배지</span>본문</div>', '배지본문'),
                           # 12px·9pt 본문 안 위첨자·작은 글자는 브라우저에서 10px이다. BOM·전각 공백 빈 줄도 받는다.
                           ('<p style="font-size:12px">면적 100m<sup>2</sup></p>', '면적 100m2'),
                           ('<p style="font-size:9pt">표 안 글<sup>※</sup></p>', '표 안 글※'),
                           ('<p>\ufeff안내 문구</p>', '\ufeff안내 문구'),
                           ('<p style="font-size:5pt">&#12288;</p><p>본문</p>', '본문'),
                           # 기본 줄바꿈에서 한글은 글자 사이에서 줄을 바꾸므로 공백 없는 긴 한글도 받는다(자동 리뷰 지적).
                           ('<div style="overflow: hidden"><p>' + '가' * 60 + '</p></div>', '가' * 60)):
            with self.subTest(body=body):
                self.assertEqual(parse_board_notice(_notice(body=body), board="city", notice_id="203043")["fields"]
                                 ["description"].strip(), text)
        # 줄 높이 130% 문단 안의 큰 제목(실제 시청 202708, 줄 높이/글자 0.65)은 받는다.
        self.assertEqual(parse_board_notice(_notice(body='<p style="line-height:130%"><span style="font-size:24pt">제목</span></p>'),
                                            board="city", notice_id="203043")["fields"]["description"], "제목")
        # 표 바로 아래 줄바꿈은 받는다(실제 도서관 공지 202365). 글자는 칸 안의 것만 남는다.
        self.assertEqual(parse_board_notice(_notice(body='<table><br><tr><td>칸</td></tr></table>'), board="city",
                                            notice_id="203043")["fields"]["description"].split(), ["칸"])

    def test_comment_rules_do_not_depend_on_python_patch_version(self):
        """3.13.5와 3.14는 `--!>`·`-- >`·`<!-->`에서 주석을 닫는지가 달랐다. 결과가 같도록 종료 규칙을 고정한다."""
        for markup in ('<!-- a --!><p>본문</p>', '<!-- a --!><div hidden>--><p>본문</p>', '<!--><p>본문</p>',
                       '<!-- 끝나지 않는 주석<p>본문</p>'):
            for where in ('body', 'before'):
                page = _notice(body=markup) if where == 'body' else markup + _notice()
                with self.subTest(markup=markup, where=where), \
                        self.assertRaisesRegex(ValueError, "^시청 공지 페이지에 브라우저와 해석이 갈리는"):
                    parse_board_notice(page, board="city", notice_id="203043")
        swallowed = '<!-- x -- >' + _notice() + '-->'
        with self.assertRaisesRegex(ValueError, "본문 영역을 확인할 수 없습니다"):
            parse_board_notice(swallowed, board="city", notice_id="203043")

    def test_default_indents_cover_every_allowed_tag(self):
        """허용 태그를 늘릴 때 브라우저 기본 좌우 들여쓰기를 빠뜨리지 않도록, 기본 들여쓰기가 없다고 확인한 태그 밖은 표에 있어야 한다."""
        from processing.collection import libraries
        no_indent = set('a abbr address article aside b big br center cite code col colgroup del dfn div dl dt em '
                        'figcaption font footer form h1 h2 h3 h4 h5 h6 header hr i img input ins kbd label li main mark nav '
                        'p q s samp script section small span strike strong sub sup table tbody td th tr tt u var wbr'.split())
        self.assertEqual(libraries._BODY_TAGS - no_indent, set(libraries._UA_INDENT) & libraries._BODY_TAGS)

    def test_body_markup_outside_the_allowlist_is_rejected(self):
        """본문 영역은 허용한 태그·속성·인라인 스타일만 받는다. 목록 밖 표기는 숨김 여부를 추정하지 않는다."""
        bodies = [
            '<link rel="stylesheet" href="data:text/css,p{display:none}"><p>숨김</p>', '<div popover>숨김</div>',
            '<progress>숨김</progress>', '<meter>숨김</meter>', '<p inert>숨김</p>', '<p aria-hidden="true">숨김</p>',
            '<input type="text" value="숨김">', '<p style="font-size:0mm">숨김</p>', '<p style="font-size:0Q">숨김</p>',
            '<p style="font-size:0e0px">숨김</p>', '<p style="font:0/0 a">숨김</p>', '<p style="color:#0000">숨김</p>',
            '<p style="color:#ffffff00">숨김</p>', '<p style="text-indent:-1e3px">숨김</p>',
            '<p style="text-indent:calc(9999px * -1)">숨김</p>', '<p style="text-indent:9999px">숨김</p>',
            '<p style="padding-left:5000px">숨김</p>', '<p style="margin-left:-99em">숨김</p>',
            '<p style="width:0 !important;width:100px;height:0 !important;height:10px;overflow:hidden">숨김</p>',
            '<p style="display:none! important">숨김</p>', '<p style="background:url(/img/a.png)">보임</p>',
            '<p style="line-height:0">숨김</p>', '<p style="letter-spacing:-50px">숨김</p>',
            '<p style="opacity:0.4">숨김</p>',
            f'<img width="0" height="0" src="{IMAGE}" alt="숨은 그림">', f'<img height="0" src="{IMAGE}">',
            f'<img width="0" width="100" src="{IMAGE}">', '<p><font size="2" size="1">숨김</font></p>',
            '<table cellpadding="99999"><tr><td>밀린 문구</td></tr></table>', '<table width="9999"><tr><td>밀린 문구</td></tr></table>', '<p align="center" align="left">본문</p>', '<p style="-webkit-text-fill-color:transparent">숨김</p>',
            '<template><svg><style></template>보이는 문구</style></svg></template><p>끝</p>',
            '<p>앞</p><script>document.write(\'<div hidden>\')</script><span>숨은 문구</span>',
            '<script src="https://invalid.example/x.js"></script><p>본문</p>', '<script></script><p>본문</p>',
            '<details name="g" open><summary>요약1</summary>보이는 문구</details>'
            '<details name="g" open><summary>요약2</summary>닫힌 문구</details>',
            '<input type="text" type="hidden" value="보이는 입력값"><p>본문</p>',
            '<p style="letter-spacing:-0.99em">숨김</p>', '<p style="font-size:10px;letter-spacing:-9.9px">숨김</p>',
            '<p style="text-wrap: nowrap">숨김</p>', '<p style="white-space-collapse: preserve">숨김</p>',
            '<p style="overflow-wrap: anywhere">숨김</p>', '<p style="margin-block: 60rem">숨김</p>',
            '<p style="margin-inline: -200px">숨김</p>',
            '<p style="word-spacing:-0.99em">숨김</p>', '<p style="word-spacing:-2px">숨김</p>',
            '<p style="text-size-adjust:10%">숨김</p>', '<p style="line-height:initial">숨김</p>',
            '<p style="text-decoration: line-through">숨김</p>', '<p style="print-color-adjust: economy">숨김</p>',
            '<div style="display:flex; flex-direction: column-reverse"><p>둘</p><p>하나</p></div>',
            '<div style="display:flex; gap: 9999px"><p>밀린 문구</p></div>', '<div contenteditable="plaintext-only">숨김</div>',
            # 독립 검토(2026-11-30)가 재현한 덮기·역순: 음수 여백, 고정 높이·끝 정렬, 좁은 폭, 글자 방향
            '<div style="display:flex"><div style="max-width:900px">가린 글</div>'
            '<div style="margin-left:-90px; background-color:#ffffff">덮개</div></div>',
            '<div style="display:flex; flex-direction:column; gap:10px"><div>가린 글</div>'
            '<div style="margin-top:-30px; background-color:#ffffff">덮개</div></div>',
            '<p><span style="display:inline-block">가린 글</span>'
            '<span style="display:inline-block; margin-left:-5em; background-color:#ffffff">덮개</span></p>',
            '<div>가린 글</div><div style="display:flex; height:10px; align-items:flex-end"><div>덮개</div></div>',
            '<div style="display:flex; flex-direction:column; justify-content:flex-end"><div>숨김</div></div>',
            '<p style="max-width:100px; overflow:hidden">잘린 글</p>', '<p style="width:10px; overflow:hidden">잘린 글</p>',
            '<p><bdo dir="rtl">12월 31일</bdo></p>', '<div dir="rtl" style="display:flex"><span>하나</span><span>둘</span></div>',
            # 두 번째 독립 검토(2026-11-30)가 재현한 잘림·덮기·역순
            '<div style="overflow:hidden;white-space:nowrap"><span>앞</span><span style="padding-left:99px">숨김</span></div>',
            '<div style="overflow:hidden;line-height:5px"><span>숨김</span></div>',
            '<div style="display:flex"><span style="overflow:hidden">숨김</span><span>보이는 글</span></div>',
            '<div style="display:flex"><div><div style="overflow:auto">숨김</div></div></div>',
            '<p style="font-size:99px;line-height:5px;text-indent:-4.9em"><span>숨김</span></p>',
            '<p style="text-indent:-30pt">숨김</p>', '<p style="text-indent:-30pt; margin-left:10pt">숨김</p>',
            '<p><span>가린 글</span></p><p><span style="padding:60px 600px 0px 0px;background-color:white">숨김</span></p>',
            '<p><span style="border-top:9px solid white">숨김</span></p>',
            '<span style="float:left">가린 글</span><div style="opacity:0.99;background-color:white">숨김</div>',
            '<span style="opacity:0.5">숨김</span>', '<span style="font-size:4px">숨김</span>',
            '<span style="font-size:0.3em">숨김</span>', '<span style="font-size:smaller">숨김</span>',
            '<span style="font-size:10px;letter-spacing:-2.9px">숨김</span>',
            '<table><tbody><tr><td>둘</td></tr></tbody><thead><tr><td>숨김</td></tr></thead></table>',
            '<table><caption align="bottom">숨김</caption><tr><td>칸</td></tr></table>',
            '<p><span style="float:right">가능</span><span style="float:right">숨김</span></p>',
            '<table align="right"><tr><td>숨김</td></tr></table>', '<p align="right">숨김</p>',
            '<details open><p>앞</p><summary>숨김</summary></details>',
            '<table><tr>숨김<td>칸</td></tr></table>', '<table><tr><p>숨김</p><td>칸</td></tr></table>',
            '<p style="font-family: Webdings">숨김</p>', '<p>\u202e숨김</p>', '<p style="padding-left:999px">숨김</p>',
            '<p style="white-space:nowrap">숨김</p>', '<div style="overflow:hidden"><pre>숨김</pre></div>',
            # 자동 보안 검토(2026-11-30): 적용 순서·display·글꼴 이름 공백·상속된 줄 높이
            '<p style="margin-left:31.4pt; margin:0; text-indent:-31.4pt">숨김</p>',
            '<p style="padding-left:30pt; padding-inline:0; text-indent:-30pt">숨김</p>',
            '<p>가린 글</p><div style="display:inline; padding:60px 0px 0px 0px; background-color:white">숨김</div>',
            '<p style="font-family: Wingdings   2">숨김</p>', '<p style="font-family: \'  Webdings\'">숨김</p>',
            '<div style="font-size:60px; line-height:12px">숨김<br>덮개</div>',
            '<div style="line-height:12px"><span style="font-size:60px">숨김</span></div>',
            '<h1 style="line-height:12px">숨김</h1>', '<div style="line-height:12px"><font size="7">숨김</font></div>',
            '<div style="font-size:99px; line-height:12px; overflow:hidden">숨김</div>',
            # 자동 보안 검토(2026-11-30): <font size> 부호·공백 표기와 <font face> 기호 글꼴
            '<div style="line-height:12px"><font size="+4">숨김</font></div>',
            '<div style="line-height:12px"><font size=" 7">숨김</font></div>',
            '<div style="line-height:12px"><font size="0007">숨김</font></div>',
            '<div style="line-height:12px"><font size="+0004">숨김</font></div>',
            '<div style="line-height:12px"><font size="99999">숨김</font></div>',
            # 세 번째 독립 검토(2026-11-30): 잘림 상자와 내어쓰기·flex·넓은 표·긴 글자열, bdi·방향 표시 문자, 장식 글꼴
            '<p style="text-indent:-30pt; margin-left:30pt; overflow:hidden">숨김 문구</p>',
            '<div style="text-indent:-40px; padding-left:40px"><div style="overflow:hidden">숨김 문구</div></div>',
            '<div style="overflow:hidden"><p style="text-indent:-59px; margin-inline:59px 0px 0px">숨김</p></div>',
            '<div style="overflow:hidden; max-width:500px"><table width="999"><tr><td>칸</td><td>숨김</td></tr></table></div>',
            '<p style="overflow:hidden; word-break:keep-all">숨김</p>',
            '<div style="overflow:hidden">' + 'a' * 40 + '숨김</div>',
            '<div style="overflow:hidden; font-size:100px">WWWWWWW숨김</div>',
            '<div style="overflow:hidden; max-width:500px; padding:0 99px">' + 'W' * 19 + '숨김</div>',
            '<div style="overflow:hidden; letter-spacing:20px">' + 'W' * 9 + '숨김</div>',
            '<div style="overflow:hidden; font-size:99px; padding:0 5.9em">W숨김</div>',
            '<div style="overflow:hidden"><div style="padding:0 99px"><div style="padding:0 99px">' + 'W' * 10 + '숨김</div></div></div>',
            '<div style="overflow:hidden; padding-left:10%">숨김</div>',
            '<table><tr><td><div style="overflow:hidden">숨김</div></td></tr></table>',
            # 잘림 상자 바깥 조상의 좌우 여백도 쓸 수 있는 폭을 줄인다(자동 보안 검토).
            '<div style="padding:0 99px"><div style="overflow:hidden">' + 'W' * 19 + '숨김</div></div>',
            '<div style="margin:0 2em"><div style="overflow:hidden">숨김</div></div>',
            # 자동 리뷰: 반투명 중첩, 양수 들여쓰기가 첫 줄 폭을 줄임
            '<span style="opacity:0.95">' * 5 + '숨김' + '</span>' * 5,
            '<div style="overflow:hidden">' + '<span style="padding-left:99px">가</span>' * 6 + '숨김</div>',
            '<div style="overflow:hidden">' + '<span style="padding:0 19px">a</span>' * 10 + '숨김</div>',
            '<p><span style="border-top:thick solid white">숨김</span></p>', '<p><span style="border:solid white">숨김</span></p>',
            '<div style="overflow:hidden">' + '<span style="border:thick solid">a</span>' * 20 + '숨김</div>',
            '<div style="overflow:hidden; margin-inline:90px">' + 'W' * 21 + '숨김</div>',
            '<div style="overflow:hidden; font-size:600px">숨김</div>',
            '<div style="overflow:hidden; word-spacing:19px">' + '&nbsp;' * 24 + '숨김</div>',
            '<div style="overflow:hidden; font-size:100px; text-indent:99px">WWWWW숨김</div>',
            '<blockquote><blockquote><blockquote><div style="overflow:hidden">' + 'W' * 17 + '숨김</div></blockquote></blockquote></blockquote>',
            '<ul><li><ul><li><div style="overflow:hidden">' + 'W' * 27 + '숨김</div></li></ul></li></ul>',
            '<div style="word-break:keep-all"><p style="overflow:hidden; font-size:32px">' + '가' * 20 + '숨김</p></div>',
            *(f'<div style="word-break:keep-all"><p style="{reset}; overflow:hidden">' + '가' * 20 + '숨김</p></div>'
              for reset in ('word-break:inherit', 'word-break:unset', 'word-break:foo', '-ms-word-break:normal')),
            # 마지막 독립 검증(2026-11-30): 브라우저의 암묵적 닫힘·무시되는 종료 태그로 상속 검사를 우회
            '<div style="font-size:4px"><p><span style="font-size:16px">안내<p>숨김</span></p></div>',
            '<ul style="font-size:4px"><li><span style="font-size:16px">항목<li>숨김</li></span></li></ul>',
            '<div style="font-size:4px"><a href="#"><span style="font-size:16px">링크<a href="#">숨김</a></span></a></div>',
            '<div style="font-size:4px"><h2><h1>숨김</h1></h2></div>', '<p><li>숨김</li></p>', '<dd>숨김</dd>',
            '<div style="font-size:4px"><form><form style="font-size:16px">숨김</form></form></div>',
            *(f'<div style="font-size:4px"><p><span style="font-size:16px">안내<{tag}>숨김</{tag}></span></p></div>'
              for tag in ('center', 'main', 'figure', 'figcaption')),
            '<div><span style="font-size:4px"><p>&nbsp;</span>숨김</div>',
            '<div style="overflow:hidden">' + '<span>a</span>' * 40 + '숨김</div>',
            '<div style="overflow:hidden">' + 'a<!--x-->' * 40 + '숨김</div>',
            '<div style="overflow:hidden"><table><tr>' + '<td>칸</td>' * 30 + '<td>숨김</td></tr></table></div>',
            '<div style="overflow:hidden">' + '<p style="display:inline">가가</p>' * 25 + '숨김</div>',
            '<div style="overflow:hidden"><div style="display:table"><div style="display:table-cell">숨김</div></div></div>',
            '<div style="overflow:hidden"><div style="display:flex"><span>숨김</span></div></div>',
            # 미배정이어도 오른쪽에서 왼쪽 범위인 문자(U+07FB, NKo 블록)
            '<p>\u07fb 숨김</p>', '<p>\u08c9 숨김</p>',
            '<div style="display:flex; overflow:hidden; max-width:500px"><span>가</span><span>숨김</span></div>',
            '<p><bdi>숨김</bdi></p>', '<p>문의 \u200f031 678 2114 숨김</p>', '<p>금액 \u061c1 000 숨김</p>',
            '<p>\u05d0 031 숨김</p>', '<p>문의 \u0660\u0663\u0661 \u0666\u0667\u0668 숨김</p>',
            '<p style="font-family:\'Bodoni Ornaments\'">숨김</p>',
            '<p style="font-size:5pt">숨김</p>', '<p><small><small><small>숨김</small></small></small></p>',
            '<p><font face="Wingdings">숨김</font></p>', '<p><font face="Arial, \'Web dings\', Webdings">숨김</font></p>',
            # 위치 지정 요소는 나중에 그려져 음수 여백·배경색으로 앞 글자를 덮을 수 있다.
            '<p>가린 글</p><div style="position:relative; margin-top:-1em; background-color:#ffffff">덮개</div>',
            '<p style="word-spacing:-0.5em">숨김</p>', '<p style="-webkit-text-stroke-width:4.9px">숨김</p>',
        ]
        for body in bodies:
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "^시청 공지 본문 영역에 .*숨김"):
                parse_board_notice(_notice(body=body), board="city", notice_id="203043")

    def test_tokenizer_boundaries_follow_the_browser_in_every_python_version(self):
        """3.13.5·3.14.6에서 결과가 같아야 한다. 원문 텍스트 요소·종료 태그·CDATA 경계를 고정했다.

        3.12는 지원 대상이 아니다. `;` 없는 개체가 붙은 속성 값(`&ampx=`)을 3.13 이상·브라우저와 다르게 푼다.
        """
        def description(page):
            return parse_board_notice(page, board="city", notice_id="203043")["fields"]["description"]

        footer = '<script>footer()</script>'
        with self.assertRaises(ValueError):  # `</ script>`는 종료 태그가 아니라 스크립트가 하단까지 이어진다.
            description(_notice(body='<p>본문</p><script>x</ script><p>숨김</p>') + footer)
        # 3.13.5는 `</script foo>`를 끝으로 보지 않아 뒤따르는 본문을 삼켰다.
        self.assertEqual(description('<script>x</script foo>' + _notice()), "합성 본문")
        # `/>`가 붙어도 script는 열린 채로 다음 `</script>`까지 이어진다.
        self.assertEqual(description('<script src="a.js"/>' + _notice(body='<p>숨김</p>') + '</script>'
                                     + _notice(body='<p>뒤</p>')),
                         "뒤")
        self.assertEqual(description(_notice(body='<p>앞</p></ div><p>뒤</p>')), "앞\n뒤")
        self.assertEqual(description(_notice(body='<p title="a"class="b">본문</p>')), "본문")
        self.assertEqual(description(_notice(body='<p style="display:inline !important; opacity:0.95">본문</p>')), "본문")
        old_script = '<script><!-- document.write(\'<script src=x><\\/script>\'); //--></script>'
        self.assertEqual(description(old_script + _notice(body='<p>본문</p>')), "본문")
        for prefix in ('<title>제목 <!-- a --!></title>', '<textarea><!--</textarea>', '<iframe><!--></iframe>',
                       '<noembed><div class="bod_view"><div class="view_cont">가짜</div></div></noembed>'):
            with self.subTest(prefix=prefix):
                self.assertEqual(description(prefix + _notice()), "합성 본문")
        for page in ('<script><!--<script></script>--><p>숨김</p></script>' + _notice(),
                     '<!--><p>앞</p>-->' + _notice(), '<![CDATA[ > ' + _notice(body='<p>A</p>') + ' ]]>',
                     _notice(body='<p>앞</p></p title="a>b">'), _notice(body='<p class=a/>본문</p>'),
                     _notice(body='<plaintext>숨김'), _notice() + '<p',
                     '<svg><style>' + _notice(body='<p>진짜 본문</p>') + '</style></svg>' + _notice(body='<p>가짜</p>'),
                     '<svg><title><!--</title>' + _notice() + '--></svg>', '<math><style><!--</style></math>' + _notice(),
                     '<svg><foreignObject><div></div></foreignObject><style><!--</style></svg>' + _notice(),
                     '<svg></math><style><!--</style>' + _notice(), '<math></svg><style><!--</style>' + _notice(),
                     '<svg><foreignObject><div></svg></div></foreignObject><style><!--</style>' + _notice(),
                     '<math><mi></svg></mi><style><!--</style>' + _notice(),
                     '<svg><template/></svg>' + _notice(body='<p>진짜</p>') + '</template>' + _notice(body='<p>가짜</p>'),
                     _notice() + '<?x<b', _notice() + '<!x<b', _notice() + '<!DOCTYPE x<b',
                     '<!DOCTYPE html PUBLIC "x>' + _notice().replace('"', "'") + '">' + _notice(body='<p>가짜</p>'),
                     '<svg><foreignObject><style/>' + _notice(body='<p>숨김</p>') + '</style></foreignObject></svg>'
                     + _notice(body='<p>뒤</p>'),
                     _notice(body='<details title="x"\xa0open><summary>요약</summary><p>숨김</p></details>'),
                     _notice(body='<p class="a"\u3000title="b">본문</p>'),
                     _notice(body='<img alt="x"\xa0src="/common/imgView.do"><p>본문</p>')):
            with self.subTest(page=page[:60]), \
                    self.assertRaisesRegex(ValueError, "^시청 공지 페이지에 브라우저와 해석이 갈리는"):
                description(page)

    def test_script_escape_scan_is_linear(self):
        started = time.monotonic()
        with self.assertRaisesRegex(ValueError, "숨김"):
            parse_board_notice(_notice(body='<p style="color:a' + ' ' * 80000 + 'b">x</p>'), board="city",
                               notice_id="203043")
        self.assertLess(time.monotonic() - started, 2)
        deep = '<script>var yh = {"a": ' + '[' * 100000 + ']' * 100000 + '};</script>'
        nested = '<script>var yh = {"a": ' + '[' * 1100 + ']' * 1100 + '};</script>'  # 4096자 안의 깊은 중첩
        for script in (deep, nested):
            with self.subTest(size=len(script)), self.assertRaisesRegex(ValueError, "페이지 설정"):
                parse_board_media(script + _notice(), board="city", notice_id="203043")
        started = time.monotonic()
        attrs = ' '.join(f'data-a{n}="1"' for n in range(40000))
        self.assertEqual(parse_board_notice(_notice(body=f'<p {attrs}>본문</p>'), board="city",
                                            notice_id="203043")["fields"]["description"], "본문")
        self.assertLess(time.monotonic() - started, 3)  # 속성 중복 검사가 속성 수에 비례해야 한다.
        for unit in ('<!--', '<!---->', '<!-- -->'):
            script = '<script>' + unit * 80000 + '</script>'
            started = time.monotonic()
            with self.subTest(unit=unit):
                self.assertEqual(parse_board_notice(script + _notice(), board="city", notice_id="203043")["title"],
                                 "합성 시청 공지")
                self.assertLess(time.monotonic() - started, 2)

    def test_library_notice_is_unchanged(self):
        record = parse_library_notice(_notice(view=None), notice_id="203043")
        self.assertEqual(record["source"], "library_notice")
        self.assertEqual(record["official_url"],
                         "https://www.anseong.go.kr/library/bbs/view.do?bIdx=203043&mId=0401010000&ptIdx=16")
        with self.assertRaisesRegex(ValueError, "^도서관 공지 "):
            parse_library_notice(_notice("1", view=None), notice_id="203043")


if __name__ == "__main__":
    unittest.main()
