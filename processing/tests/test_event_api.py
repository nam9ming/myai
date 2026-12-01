import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from processing.collection import event_api as ev

# 합성 값. 실제 인증 키·행사가 아니다. 구조는 2026-12-01 실제 1·2쪽 응답을 따른다.
KEY = "0123456789abcdef0123456789abcdef"


def item(number, **override):
    # 실제 응답처럼 UPDATE_DATE는 수정된 행사에만 넣는다.
    row = {**{name: "" for name in ev.FIELDS if name != "UPDATE_DATE"}, "IDX": number, "CATEGORY": "6", "DEPT_ID": "1", "DEPT_NAME": "합성과",
           "TITLE": f" 합성 행사 {number}", "EVENT_SDATE": "2026-12-03", "EVENT_EDATE": "2026-12-03",
           "EVENT_TIME": "16:00 ~ 17:00", "EVENT_PLACE": "합성 회관", "EVENT_TARGET": "시민", "EVENT_FEE": "무료",
           "TEL": "031-000-0000", "CONTENTS": "합성 내용\n둘째 줄", "IS_DEL": "N", "CREATE_DATE": "2026-11-27 13:09:31"}
    return {**row, **override}


def page(rows, *, current=1, total=None, **override):
    body = {"success": True, "code": "RS-00", "totalCnt": len(rows) if total is None else total, "currentPage": current,
            "list": rows, **override}
    return json.dumps(body, ensure_ascii=False).encode()


def numbered(first, count):
    return [item(number) for number in range(first, first - count, -1)]


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch("processing.collection.official_web.HTTPSConnection"))
        self.response = self.connect.return_value.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.getheader.side_effect = {}.get

    def test_fixed_host_path_and_query_without_key_in_record(self):
        self.response.read.return_value = page([])
        self.assertEqual(ev.fetch_page(2, KEY), page([]))
        self.assertEqual(self.connect.call_args.args[0], "www.anseong.go.kr")
        method, target = self.connect.return_value.request.call_args.args
        parts = urlsplit(target)
        self.assertEqual((method, parts.path, parse_qs(parts.query)),
                         ("GET", "/api/v1/event/program/list.do", {"apiKey": [KEY], "currentPage": ["2"]}))
        self.assertEqual(ev.source_url(2), "https://www.anseong.go.kr/api/v1/event/program/list.do?currentPage=2")

    def test_key_echo_and_bad_inputs(self):
        self.response.read.return_value = page([item(1, CONTENTS=KEY)])
        with self.assertRaisesRegex(ValueError, "안성 행사 알리미 API"):
            ev.fetch_page(1, KEY)
        for number, key in ((0, KEY), (1, "short"), (True, KEY)):
            with self.subTest(number=number, key=key), self.assertRaises(ValueError):
                ev.fetch_page(number, key)


class ParseTest(unittest.TestCase):
    def test_real_shape_keeps_values_and_marks_blanks(self):
        total, items = ev.parse_page(page([item(7, URL="", THUMBNAIL=None, NEW=" 원문 ")]), 1)
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["fields"]["TITLE"], " 합성 행사 7")
        self.assertEqual(items[0]["unknown"], {"URL": "empty", "THUMBNAIL": "empty", "ATTACH_ID": "empty",
                                               "IS_CHUSEOK": "empty", "UPDATE_DATE": "missing"})
        edited = item(9, UPDATE_DATE="2026-11-24 14:28:02")
        del edited["UPDATE_DATE"]
        self.assertEqual(ev.parse_page(page([edited]), 1)[1][0]["unknown"]["UPDATE_DATE"], "missing")
        self.assertEqual(ev.parse_page(page([item(9, UPDATE_DATE="2026-11-24 14:28:02")]), 1)[1][0]["fields"]["UPDATE_DATE"],
                         "2026-11-24 14:28:02")
        self.assertEqual(items[0]["undocumented"], {"NEW": " 원문 "})
        missing = item(8)
        del missing["TEL"]
        self.assertEqual(ev.parse_page(page([missing]), 1)[1][0]["unknown"]["TEL"], "missing")

    def test_format_changes_are_rejected(self):
        cases = {
            "구조": page([item(1)], extra=1),
            "성공이 아닙니다": page([item(1)], code="RS-99"),
            "성공이 아닙니다\\(False": page([item(1)], success=False),
            "쪽 번호": page([item(1)], currentPage=2),
            "전체 건수 또는": page([item(1)], totalCnt="1"),
            "항목 수": page([item(1)], total=2),
            "IDX": page([item(1, IDX="1")]),
            "값 형식": page([item(1, TITLE=["x"])]),
            "UTF-8 JSON": b"\xff",
        }
        for message, raw in cases.items():
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                ev.parse_page(raw, 1)

    def test_deleted_or_unreadable_items_go_to_review(self):
        rows, review = [], []
        _, items = ev.parse_page(page([item(4), item(3, IS_DEL="Y"), item(2, TITLE="안<b></b>성"),
                                       item(1, EVENT_PLACE="합성​회관")]), 1)
        ev.select_items(1, items, rows, review)
        self.assertEqual([row["position"] for row in rows], [1])
        self.assertEqual([(entry["position"], entry["reason"]) for entry in review],
                         [(2, "deleted_flag"), (3, "markup"), (4, "invisible")])


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.private = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.private / ev.EVENT_SECTION
        self.enterContext(patch.object(ev, "sleep"))
        self.fetch = self.enterContext(patch.object(ev, "fetch_page"))

    def collect(self, name, responses, **options):
        self.fetch.side_effect = responses
        return ev.collect_events(name, self.root, KEY, **options)

    def test_complete_pages_are_stored_and_read_back(self):
        first, second = numbered(30, 20), numbered(10, 3)
        summary = self.collect("run", [page(first, total=23), page(second, current=2, total=23)])
        self.assertEqual(summary, {"snapshot_id": "run", "status": "complete", "pages": 2, "items": 23})
        self.assertEqual([call.args for call in self.fetch.call_args_list], [(1, KEY), (2, KEY)])
        selection, receipt = ev.read_event_snapshot(self.private, "run")
        self.assertEqual(len(json.loads(selection)["rows"]), 23)
        self.assertEqual([entry["source_url"] for entry in receipt["responses"]], [ev.source_url(1), ev.source_url(2)])
        self.assertNotIn(KEY, (self.root / "run" / "event_api.json").read_text(encoding="utf-8"))
        stored = self.root / "run" / "page-2.json"
        stored.chmod(0o600)
        stored.write_bytes(page(second[:2], current=2, total=22))
        with self.assertRaisesRegex(ValueError, "해시"):
            ev.read_event_snapshot(self.private, "run")

    def test_full_last_page_stops_without_extra_request(self):
        for total, pages in ((20, 1), (40, 2)):
            with self.subTest(total=total):
                responses = [page(numbered(100 - 20 * index, 20), current=index + 1, total=total) for index in range(pages)]
                summary = self.collect(f"full-{total}", responses + [AssertionError("다음 쪽을 요청함")])
                self.assertEqual((summary["status"], summary["pages"], summary["items"]), ("complete", pages, total))
                self.assertEqual(ev.read_event_snapshot(self.private, f"full-{total}")[1]["status"], "complete")

    def test_page_shift_and_limits(self):
        # 새 행사가 등록되어 쪽이 밀리면 앞 쪽 행사 번호가 다시 온다.
        shifted = self.collect("shift", [page(numbered(30, 20), total=40), page(numbered(25, 20), current=2, total=40)])
        self.assertEqual(shifted["status"], "failed")
        self.assertIn("같은 행사 번호", json.loads((self.root / "shift" / "event_api.json").read_bytes())["error"])
        limited = self.collect("limit", [page(numbered(30, 20), total=40)], max_pages=1)
        self.assertEqual(limited["status"], "partial")
        later = self.collect("later", [page(numbered(20, 20), current=2, total=40)], start=2, max_pages=1)
        self.assertEqual(later["status"], "partial")
        for name in ("limit", "later"):
            self.assertEqual(ev.read_event_snapshot(self.private, name)[1]["status"], "partial")
        with self.assertRaisesRegex(ValueError, "확인할 수 없습니다"):
            ev.read_event_snapshot(self.private, "shift")
        with self.assertRaisesRegex(ValueError, "쪽 수"):
            ev.collect_events("many", self.root, KEY, max_pages=ev.MAX_PAGES + 1)

    def test_main_exit_codes(self):
        with (patch("sys.argv", ["x", "--name", "cli"]), patch.dict("os.environ", {ev.SERVICE_KEY_ENV: ""}),
              contextlib.redirect_stderr(io.StringIO()) as error):
            self.assertEqual(ev.main(), 1)
        self.assertIn(ev.SERVICE_KEY_ENV, error.getvalue())
        self.fetch.side_effect = [page(numbered(3, 3))]
        with (patch("sys.argv", ["x", "--name", "cli"]), patch.dict("os.environ", {ev.SERVICE_KEY_ENV: KEY}),
              patch.object(ev, "EVENT_ROOT", self.root), contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(ev.main(), 0)


if __name__ == "__main__":
    unittest.main()
