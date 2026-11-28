import contextlib
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch

from processing.collection import reference_tables
from processing.collection.official_web import SourceHTTPError
from processing.collection.reference_tables import (
    GARBAGE_PARSER_VERSION, GARBAGE_URL, REFERENCE_SECTION, capture_reference, content_sha256, fetch_garbage_page,
    fetch_garbage_robots, main, parse_garbage_page, read_reference_capture,
)

COLUMNS = ["번호", "읍면동", "구주소", "소각용", "음식물", "재활용", "매립용", "대형폐기물"]
# 2026-11-29 실제 robots.txt 응답(HTTP 200, 서버 점검 안내 HTML)과 같은 꼴의 합성 본문이다.
MAINTENANCE = b'<!DOCTYPE html>\n<html lang="en">\n<head>\n</head>\n<body>\n   \xec\xa0\x90\xea\xb2\x80<br>\n</body>\n</html>'
_TITLE = ("\r\n\t구역별 \r\n\r\n\t\t\t| 생활쓰레기일정표\r\n\t\t\t| 환경시설\r\n\t\t\t| 시설안내\r\n"
          "\t| 안성 시설관리공단 홈페이지\r\n")
# 값으로 남기지 않는 요소의 글자는 실제 원본과 같아야 하므로 실제 문구를 쓴다.
GUIDE = "모바일 사용 시 표를 좌우로 이동하여 내용을 확인 할 수 있습니다."
CAPTION = ("구역별 목록을 번호, 읍면동, 구주소, 소각용, 음식물, 재활용, 매립용, 대형폐기물\r\n\t\t\r\n\t\t"
           "항목별 상세히 안내하는 표입니다.")


def cell(text):
    # 실제 원본처럼 칸 글자 앞뒤에 템플릿 들여쓰기(CRLF·탭)가 붙는다.
    return f'<td class="taC">\r\n\t\t\t\t\t\t{text}\r\n\t\t\t\t\t</td>'


def row(number, area, days=("매일", "월/수/금", "화", "x", "수/금")):
    return "<tr>\r\n\t" + f'<td class="taC">{number}</td>' + "".join(cell(text) for text in (*area, *days)) + "\r\n</tr>"


def body_rows(page, total=3, size=2, count=5):
    first = count - size * (page - 1)
    return [row(number, ("가동", f"나리 제{number}통")) for number in range(first, max(first - size, 0), -1)]


def page(number=1, total=3, rows=None, *, title=_TITLE, registered="2026-11-02", extra="", head=COLUMNS,
         paging=None):
    rows = body_rows(number, total) if rows is None else rows
    links = paging if paging is not None else (
        '<a href="#" onclick="goPage(1); return false;" class="btn_first">처음 페이지</a>'
        f'<span>{number}</span><a href="#" onclick="goPage(2); return false;" title="2페이지로 이동">2</a>'
        '<a href="#" onclick="goPage(11); return false; " class="btn_10next" title="다음 10페이지">다음 10페이지</a>'
        f'<a href="#" onclick="goPage({total}); return false; " class="btn_end" title="끝 페이지">끝 페이지</a>&#160;')
    th = "".join(f'<th scope="col" class="w{6 if index == 0 else 15}">{text}</th>' for index, text in enumerate(head))
    return f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>{title}</title>
<script>var marker = "<div id='conts'>";</script></head><body><!-- 본문 밖 주석 -->
<div id="conts">
<h4 class="blind">구역별</h4>
<p class="tips">합성 안내 문단입니다.</p>
<form name="list" id="list" action="/portal/garbageSchedule/list.do?mid=0103110700" method="post" autocomplete="off">
\t<input type="hidden" name="page" value="{number}">
\t<div class="bod_head">
\t\t<p class="page_num">\r\n\t\t\t현재 페이지 <em>{number}</em> / 전체 페이지 {total}\r\n\t\t</p>
\t\t<fieldset class="bod_search clFix"><legend class="hidden">생활쓰레기일정표(구역별) 현황 검색</legend>
\t\t<label for="searchType" class="blind">검색 영역 선택 항목</label><select id="searchType" name="searchType">
\t\t<option value="DONG1" >읍면동</option><option value="GARB5" >대형폐기물</option></select>
\t\t<label for="searchTxt" class="blind">검색어 입력</label>
\t\t<input type="text" id="searchTxt" name="searchTxt" title="검색어 입력" value="">
\t\t<button type="submit" name="searchBt" title="검색" class="btn search" onclick="document.list.page.value = 1;">검색</button>
\t\t</fieldset>
\t</div>
\t<div class="taR mB10">최근 등록일 : {registered}</div>{extra}
\t<div class="bod_wrap"><div class="tbl_wrap"><p class="tbl_guide">{GUIDE}</p>
\t<table class="bod_maintain"><caption class="blind">\r\n\t{CAPTION}\r\n\t-\r\n\t-\r\n</caption>
\t<thead><tr>{th}</tr></thead>
\t<tbody>{"".join(rows)}</tbody>
\t</table></div></div>
\t<div class="bod_page">{links}\r\n\t</div>
</form>
<form id="dataViewForm" name="dataViewForm" method="post" action="/portal/garbageSchedule/view.do?mid=0103110700"></form>
</div><svg><title>아이콘</title></svg></body></html>"""


def parsed_pages(count=3, total=3):
    results = []
    for number in range(1, count + 1):
        results.append(parse_garbage_page(page(number, total), number, results[-1] if results else None))
    return results


class GarbageParserTest(unittest.TestCase):
    def test_keeps_cells_verbatim_and_marks_blank_cells(self):
        rows = [row(5, ("가동", "나리 (다리)"), ("화 금", "", "화목", "x", "월/수")), *body_rows(1)[1:]]
        result = parse_garbage_page(page(rows=rows), 1)
        self.assertEqual({key: result[key] for key in ("page", "total_pages", "registered", "notice")},
                         {"page": 1, "total_pages": 3, "registered": "2026-11-02", "notice": "합성 안내 문단입니다."})
        self.assertEqual(result["rows"][0], {
            "number": "5", "dong": "가동", "old_address": "나리 (다리)", "incinerable": "화 금", "food": None,
            "recyclable": "화목", "landfill": "x", "bulky": "월/수", "null_reasons": {"food": "원문 칸이 비어 있음"}})
        self.assertEqual(result["rows"][1]["null_reasons"], {})
        last = parsed_pages()[-1]
        self.assertEqual([item["number"] for item in last["rows"]], ["1"])

    def test_rejects_format_changes(self):
        cases = {
            "style": page().replace('<td class="taC">5', '<td class="taC" style="display:none">5'),
            "td_class": page().replace('<td class="taC">5', '<td class="taC blind">5'),
            "inline_tag": page().replace("나리 제5통", "<span>나리 제5통</span>"),
            "selected_option": page().replace('"DONG1" >', '"DONG1" selected>'),
            "self_closing_input": page().replace('value="">', 'value=""/>'),
            "inner_newline": page().replace("나리 제5통", "나리\n제5통"),
            "text_between": page().replace("<div class=\"bod_wrap\">", "<div class=\"bod_wrap\">흩어진 글"),
            "nbsp_in_form": page().replace("\t<div class=\"bod_page\">", "&#160;<div class=\"bod_page\">"),
            "comment": page().replace("<h4 ", "<!-- 주석 --><h4 "),
            "conts_class": page().replace('<div id="conts">', '<div id="conts" class="conts">'),
            "onclick": page().replace("goPage(2); return false;", "goPage(2); x();"),
            "extra_column": page(head=COLUMNS + ["비고"]),
            "renamed_column": page(head=["번호", "동", *COLUMNS[2:]]),
            "short_row": page(rows=[row(5, ("가동",))]),
            "th_in_body": page().replace('<td class="taC">5</td>', '<th scope="col" class="w6">5</th>'),
            "number_text": page(rows=[row("공지", ("가동", "나리"))]),
            "number_gap": page(rows=[row(5, ("가동", "나")), row(3, ("가동", "다"))]),
            "early_one": page(rows=[row(2, ("가동", "나")), row(1, ("가동", "다"))]),
            "no_rows": page(rows=[]),
            "duplicate_registered": page(extra='<div class="taR mB10">최근 등록일 : 2026-11-02</div>'),
            "registered_format": page(registered="2026.11.02"),
            "page_mismatch": page(2),
            # 값으로 남기지 않는 요소에 넣은 화면 글자가 조용히 빠지지 않아야 한다.
            "p_without_class": page().replace("문단입니다.</p>", "문단입니다.</p><p>2026-12-01부터 안성3동 수거요일이 바뀝니다.</p>"),
            "h4_without_class": page().replace("구역별</h4>", "구역별</h4><h4>12월 임시 수거 중단</h4>"),
            "tbl_guide_text": page().replace(GUIDE, "12월 임시 수거 중단"),
            "em_in_tbl_guide": page().replace(GUIDE, GUIDE + "<em>12월 임시 수거 중단</em>"),
            "span_in_bod_wrap": page().replace('<div class="bod_wrap">', '<div class="bod_wrap"><span>임시 수거 중단 안내</span>'),
            "a_in_bod_head": page().replace('<div class="bod_head">', '<div class="bod_head"><a href="#">공동주택은 별도 일정</a>'),
            "caption_text": page().replace("표입니다.", "표입니다. 12월 임시 수거 중단"),
            "page_link_text": page().replace('title="2페이지로 이동">2', 'title="2페이지로 이동">2 임시 중단'),
            "option_text": page().replace('"DONG1" >읍면동', '"DONG1" >읍면동 임시 중단'),
            "search_value": page().replace('title="검색어 입력" value=""', 'title="검색어 입력" value="12"'),
            "page_input": page().replace('name="page" value="1"', 'name="page" value="2"'),
            # 머리글 없는 둘째 표·tbody의 행이 본 표 머리글 키로 기록되지 않아야 한다.
            "second_table": page().replace('\t<table class="bod_maintain">', '\t<table class="bod_maintain"><tbody>'
                                           f'{row(6, ("임시", "안내"))}</tbody></table><table class="bod_maintain">'),
            "second_tbody": page().replace("\t</table>", f"<tbody>{row(3, ('임시', '안내'))}</tbody>\t</table>"),
            "tbody_first": page().replace("\t<thead>", f"<tbody>{row(6, ('임시', '안내'))}</tbody>\t<thead>"),
            "no_caption": page().replace(f'<caption class="blind">\r\n\t{CAPTION}\r\n\t-\r\n\t-\r\n</caption>', ""),
        }
        for name, fixture in cases.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "HTML 구조가 올바르지 않습니다"):
                self.assertNotEqual(fixture, page())  # 바꿀 글자를 못 찾아 원본 그대로인 사례를 막는다.
                parse_garbage_page(fixture, 1)
        with self.assertRaisesRegex(ValueError, "번호 순서"):  # 마지막 쪽을 넘은 쪽
            parse_garbage_page(page(2, total=1, rows=[row(1, ("가동", "나"))]), 2)
        with self.assertRaisesRegex(ValueError, "페이지가 아닌 응답"):
            parse_garbage_page(page(title="점검 중"), 1)

    def test_pages_must_continue_previous_page(self):
        first = parse_garbage_page(page(), 1)
        for name, fixture in {
            "registered": page(2, registered="2026-11-03"),
            "total": page(2, total=4, rows=body_rows(2)),
            "shifted": page(2, rows=[row(4, ("가동", "나")), row(3, ("가동", "다"))]),
        }.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "앞 쪽|번호 순서"):
                parse_garbage_page(fixture, 2, first)


class GarbageCaptureTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve() / "private"
        self.root.mkdir(mode=0o700)
        self.section = self.root / REFERENCE_SECTION
        self.sleep = self.enterContext(patch("processing.collection.reference_tables.sleep"))
        self.robots = self.enterContext(patch("processing.collection.reference_tables.fetch_garbage_robots"))
        self.robots.return_value = MAINTENANCE
        self.fetch = self.enterContext(patch("processing.collection.reference_tables.fetch_garbage_page"))
        self.pages = {number: page(number).encode() for number in (1, 2, 3)}
        self.fetch.side_effect = lambda number: self.pages[number]

    def receipt(self, name):
        return json.loads((self.section / name / "capture.json").read_text(encoding="utf-8"))

    def test_not_robots_body_proceeds_and_capture_rereads(self):
        self.assertEqual(capture_reference("garbage-schedule", "full", self.section),
                         {"capture_id": "full", "status": "complete", "page_count": 3, "rows": 5})
        self.assertEqual(self.fetch.call_args_list, [call(1), call(2), call(3)])
        self.assertEqual(self.sleep.call_args_list, [call(1.5)] * 3)
        directory = self.section / "full"
        receipt = self.receipt("full")
        self.assertEqual(receipt["robots"]["status"], "not_robots")
        self.assertEqual((directory / "robots.txt").read_bytes(), MAINTENANCE)
        self.assertEqual(receipt["robots"]["sha256"], hashlib.sha256(MAINTENANCE).hexdigest())
        self.assertEqual([(entry["page"], entry["method"], entry["status"]) for entry in receipt["pages"]],
                         [(1, "GET", "parsed"), (2, "POST", "parsed"), (3, "POST", "parsed")])
        self.assertEqual((directory / "list-2.html").read_bytes(), self.pages[2])
        record = json.loads((directory / "parsed.json").read_text(encoding="utf-8"))["record"]
        self.assertEqual((record["source_url"], record["columns"], [item["number"] for item in record["rows"]]),
                         (GARBAGE_URL, COLUMNS, ["5", "4", "3", "2", "1"]))
        self.assertEqual(receipt["content_sha256"], content_sha256(record))
        self.assertEqual(read_reference_capture(self.section, "full"), (record, receipt))
        self.assertEqual(oct((directory / "list-1.html").stat().st_mode & 0o777), "0o600")

    def test_robots_outcomes(self):
        self.robots.side_effect = SourceHTTPError(404, "안성시시설관리공단 robots.txt")
        self.assertEqual(capture_reference("garbage-schedule", "missing", self.section)["status"], "complete")
        self.assertEqual(self.receipt("missing")["robots"]["http_status"], 404)
        self.robots.side_effect = None
        self.robots.return_value = b"User-agent: *\nCrawl-delay: 3\n"
        capture_reference("garbage-schedule", "slow", self.section)
        self.assertEqual(self.sleep.call_args_list[-1], call(3.0))
        self.fetch.reset_mock()
        for name, text in {"blocked": b"User-agent: *\nDisallow: /portal/\n", "unclear": b"User-agent: *\nDisalow: /\n"}.items():
            with self.subTest(name=name):
                self.robots.return_value = text
                self.assertEqual(capture_reference("garbage-schedule", name, self.section),
                                 {"capture_id": name, "status": "robots_not_allowed", "page_count": 0, "rows": None})
                self.assertEqual(read_reference_capture(self.section, name)[0], None)
        self.fetch.assert_not_called()

    def test_page_limit_and_failures_keep_raws_and_reverify(self):
        with (patch.object(reference_tables, "REFERENCE_ROOT", self.section),
              patch("sys.argv", ["reference_tables", "garbage-schedule", "--name", "short", "--max-pages", "2"]),
              contextlib.redirect_stdout(io.StringIO()) as output):
            self.assertEqual(main(), 2)
        self.assertEqual(json.loads(output.getvalue()),
                         {"capture_id": "short", "status": "page_limit", "page_count": 2, "rows": 4})
        self.pages[2] = page(2, registered="2026-11-03").encode()
        self.assertEqual(capture_reference("garbage-schedule", "changed", self.section)["status"], "failed")
        failed = self.receipt("changed")["pages"][-1]
        self.assertEqual((failed["status"], failed["file"]), ("parse_failed", "list-2.html"))
        self.assertIn("앞 쪽과", failed["error"])
        self.fetch.side_effect = [self.pages[1], ValueError("생활쓰레기 수거요일 응답을 받지 못했습니다.")]
        capture_reference("garbage-schedule", "offline", self.section)
        self.assertEqual(self.receipt("offline")["pages"][-1],
                         {"page": 2, "method": "POST", "source_url": GARBAGE_URL, "status": "fetch_failed",
                          "error": "생활쓰레기 수거요일 응답을 받지 못했습니다."})
        for name in ("short", "changed", "offline"):
            with self.subTest(name=name):
                self.assertFalse((self.section / name / "parsed.json").exists() and name != "short")
                read_reference_capture(self.section, name)
        with (patch.object(reference_tables, "REFERENCE_ROOT", self.section),
              patch("sys.argv", ["reference_tables", "garbage-schedule", "--name", "short", "--verify"]),
              contextlib.redirect_stdout(io.StringIO()) as output):
            self.assertEqual(main(), 0)
        self.assertEqual(json.loads(output.getvalue()),
                         {"capture_id": "short", "status": "page_limit", "verified": True, "rows": 4})

    def test_reader_rejects_tampered_archives(self):
        capture_reference("garbage-schedule", "full", self.section)
        directory = self.section / "full"
        original = {name: (directory / name).read_bytes() for name in ("list-2.html", "parsed.json", "capture.json")}
        receipt = json.loads(original["capture.json"])
        edited = json.loads(original["parsed.json"])
        edited["record"]["rows"][0]["food"] = "화"
        float_record = json.loads(original["parsed.json"])
        float_record["record"]["total_pages"] = 3.0
        robots_allowed = dict(receipt, robots=dict(receipt["robots"], status="allowed"))
        cases = {
            "raw": ("list-2.html", page(2).replace("나리 제3통", "나리 제9통").encode(), "원본 해시"),
            "record": ("parsed.json", json.dumps(edited).encode(), "원본과 다릅니다"),
            "status": ("capture.json", json.dumps(dict(receipt, status="page_limit")).encode(), "원본과 다릅니다"),
            "dropped_page": ("capture.json", json.dumps(dict(receipt, pages=receipt["pages"][:2])).encode(), "원본과"),
            "robots": ("capture.json", json.dumps(robots_allowed).encode(), "robots.txt 기록이 원본과"),
            "version": ("capture.json", json.dumps(dict(receipt, parser_version="garbage-schedule-parser-v0")).encode(),
                        "다른 버전"),
            "extra_key": ("capture.json", json.dumps(dict(receipt, note="x")).encode(), "규격"),
            # 파이썬 `==`로는 같은 값(Decimal("3.0") == 3, True == 1)도 형이 다르면 기록이 바뀐 것으로 본다.
            "float_count": ("capture.json", json.dumps(dict(receipt, page_count=3.0)).encode(), "원본과 다릅니다"),
            "float_rows": ("capture.json", json.dumps(dict(receipt, rows=5.0)).encode(), "원본과 다릅니다"),
            "bool_page": ("capture.json", json.dumps(dict(receipt, pages=[dict(receipt["pages"][0], page=True),
                                                                         *receipt["pages"][1:]])).encode(),
                          "원본과 다릅니다"),
            "float_record": ("parsed.json", json.dumps(float_record).encode(), "원본과 다릅니다"),
        }
        for name, (filename, content, message) in cases.items():
            with self.subTest(name=name):
                (directory / filename).write_bytes(content)
                with self.assertRaisesRegex(ValueError, message):
                    read_reference_capture(self.section, "full")
                (directory / filename).write_bytes(original[filename])
        self.assertEqual(read_reference_capture(self.section, "full")[1], receipt)

    def test_rejects_inputs_before_requests(self):
        for page_key, options, message in (
                ("garbage-schedule", {"previous": "x"}, "이전 수집 비교 없이"),
                ("garbage-schedule", {"max_pages": 41}, "1~40쪽"),
                ("garbage-schedule", {"max_pages": 0}, "1~40쪽"),
                ("library-hours", {"max_pages": 2}, "쪽 한도는")):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, message):
                capture_reference(page_key, "x", self.section, **options)
        self.robots.assert_not_called()


class GarbageFetchTest(unittest.TestCase):
    @patch("processing.collection.official_web.HTTPSConnection")
    def test_fetch_uses_fixed_host_get_then_form_post(self, connect):
        response = connect.return_value.getresponse.return_value.__enter__.return_value
        response.status, response.getheader.return_value = 200, None
        response.read.return_value = b"<html></html>"
        fetch_garbage_robots()
        self.assertEqual(connect.call_args.args[0], "www.asimc.or.kr")
        self.assertEqual(connect.return_value.request.call_args.args, ("GET", "/robots.txt"))
        fetch_garbage_page(1)
        request = connect.return_value.request.call_args
        self.assertEqual(request.args, ("GET", "/portal/garbageSchedule/list.do?mid=0103110700"))
        self.assertNotIn("body", request.kwargs)
        fetch_garbage_page(2)
        request = connect.return_value.request.call_args
        self.assertEqual((request.args, request.kwargs["body"]),
                         (("POST", "/portal/garbageSchedule/list.do?mid=0103110700"), b"page=2"))
        self.assertEqual(request.kwargs["headers"]["User-Agent"], "yeogi-it/official-source-capture")
        response.status = 302
        with self.assertRaisesRegex(SourceHTTPError, r"생활쓰레기 수거요일 HTTP 응답 오류\(302\)"):
            fetch_garbage_page(3)


if __name__ == "__main__":
    unittest.main()
