import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from processing.collection import road_closures as rc

# 합성 값. 실제 인증 키·API 응답이 아니다. 구조는 2026-11-29 실제 응답(최상위 data, 정수 봉투, 항목 null 두 개)을 따른다.
KEY = "synthetic+ex/key="
ENCODED_KEY = "synthetic%2Bex%2Fkey%3D"
DATES = {"cnstnStrtDates": "20261130"}
# 실제 응답은 100을 요청해도 99건 페이지였다.
SIZE = rc.PAGE_SIZE - 1


def item(section="남안성IC~안성IC", name="합성 구간", **override):
    row = {"pageNo": None, "numOfRows": None, **dict.fromkeys(rc.FIELDS, "")}
    row.update(limtPlanDates="20261201", limtPlanSeq="1", routeCd="0010", useRotnm=section, icNm=name,
               cnstnStrtDates="20261201", cnstnStrtTimes="09", blcCtnt=" 1차로 차단\n우회 안내 ")
    return {**row, **override}


def page(rows, *, page=1, total=None, code="SUCCESS", size=SIZE, wrap=True, **override):
    count = len(rows) if total is None else total
    body = {"count": count, "list": rows, "pageNo": page, "numOfRows": size, "pageSize": -(-count // max(size, 1)),
            "message": "합성 메시지", "code": code, **override}
    return json.dumps({"data": body} if wrap else body, ensure_ascii=False).encode()


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch("processing.collection.official_web.HTTPSConnection"))
        self.response = self.connect.return_value.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.getheader.side_effect = {}.get

    def test_fixed_host_path_and_query_without_key_in_record(self):
        self.response.read.return_value = page([])
        dates = {"cnstnEndDates": "20261201", **DATES}
        self.assertEqual(rc.fetch_page("0010", 2, KEY, dates), page([]))
        self.assertEqual(self.connect.call_args.args[0], "data.ex.co.kr")
        method, target = self.connect.return_value.request.call_args.args
        parts = urlsplit(target)
        self.assertEqual((method, parts.path), ("GET", "/openapi/safeDriving/construction"))
        self.assertEqual(parse_qs(parts.query), {"key": [KEY], "type": ["json"], "routeCd": ["0010"],
                                                 "cnstnStrtDates": ["20261130"], "cnstnEndDates": ["20261201"],
                                                 "numOfRows": ["100"], "pageNo": ["2"]})
        self.assertEqual(rc.source_url("0010", 2, dates).split("?")[1],
                         "type=json&routeCd=0010&cnstnStrtDates=20261130&cnstnEndDates=20261201&numOfRows=100&pageNo=2")

    def test_invalid_inputs_do_not_connect(self):
        for route, number, key in (("10", 1, KEY), ("００１０", 1, KEY), ("0010", 0, KEY), ("0010", 1, "short")):
            with self.subTest(route=route, page=number, key=key), self.assertRaises(ValueError):
                rc.fetch_page(route, number, key, DATES)
        for dates in ({"cnstnStrtDates": "2026-11-30"}, {"cnstnStrtDates": "20261131"}, {"cnstnStrtDates": "２０２６１１３０"},
                      {"cnstnStrtDates": 20261130}, {"limtPlanDates": "20261130"}, None):
            with self.subTest(dates=dates), self.assertRaisesRegex(ValueError, "공사 일자"):
                rc.fetch_page("0010", 1, KEY, dates)
        self.connect.assert_not_called()

    def test_key_echo_is_rejected(self):
        for body in (KEY, ENCODED_KEY, KEY.replace("/", "\\/"), "synthetic\\u002Bex/key=", "synthetic ex/key=",
                     "synthetic&#43;ex&#47;key=", ENCODED_KEY.replace("%", "%25")):
            with self.subTest(body=body):
                self.response.read.return_value = ('{"message":"' + body + '"}').encode()
                with self.assertRaisesRegex(ValueError, "인증 키"):
                    rc.fetch_page("0010", 1, KEY, DATES)
        for raw in ("{}".encode("utf-16"), b"\xff{}"):
            self.response.read.return_value = raw
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "인증 키 포함 여부"):
                rc.fetch_page("0010", 1, KEY, DATES)


class ParseTest(unittest.TestCase):
    def test_keeps_values_verbatim_and_blank_as_null(self):
        total, size, items = rc.parse_page(page([item(extra="원문")]), "0010", 1)
        self.assertEqual((total, size), (1, SIZE))
        fields = items[0]["fields"]
        self.assertEqual(fields["blcCtnt"], " 1차로 차단\n우회 안내 ")
        self.assertIsNone(fields["cnstnEndDates"])
        self.assertEqual(items[0]["unknown"]["cnstnEndDates"], "empty")
        self.assertEqual(items[0]["undocumented"], {"extra": "원문"})
        row = item()
        del row["hveqUseYn"]
        self.assertEqual(rc.parse_page(page([row]), "0010", 1)[2][0]["unknown"]["hveqUseYn"], "missing")

    def test_rejects_error_codes_and_changed_structure(self):
        rows = [item()]
        body = json.loads(page(rows))
        envelope = body["data"]
        cases = {
            "결과 코드": (page(rows, code="ERROR"), page(rows, code=None)),
            # 문서만 보고 만든 v7 구조(봉투 최상위)·data 밖 키·빠진 봉투 항목·목록 키 변경.
            "구조": (page(rows, wrap=False), json.dumps({**body, "extra": 1}).encode(), b'{"data":[]}',
                   json.dumps({"data": {k: v for k, v in envelope.items() if k != "pageSize"}}).encode(),
                   page(rows, other=[]), page(rows, list=None), page(rows, list={"0": rows[0]}),
                   json.dumps({"data": {**{k: v for k, v in envelope.items() if k != "list"}, "items": rows}}).encode()),
            "페이지": (page(rows, page=2), page(rows, size=rc.PAGE_SIZE + 1), page(rows, size=0, pageSize=1)),
            "전체 페이지 수": (page(rows, pageSize=2), page(rows, pageSize=None)),
            "항목 수": (page(rows, total=2), page([], total=1), page([item()] * 2, total=1)),
            "형식": (page(rows, count="1.0"), page(rows, numOfRows=True), page([item(totCrgwCnt=2.5)]),
                   page([item(blcForm=["a"])]), page([item(hveqUseYn=True)]), page(rows, message=None),
                   page(rows, message={"x": 1})),
            # 실제 응답은 두 키를 늘 null로 담았다. 빠진 키도 다른 구조로 거부한다.
            "null": (page([item(pageNo=1)]), page([item(numOfRows="99")]),
                     *(page([{k: v for k, v in item().items() if k != name}]) for name in rc.ITEM_NULLS)),
            "노선코드": (page([item(routeCd="10")]), page([item(routeCd=None)])),
            "JSON": (b"<html></html>", b"\xef\xbb\xbf{}", b'{"code":"SUCCESS","code":"SUCCESS"}', b"[]"),
        }
        for message, raws in cases.items():
            for raw in raws:
                with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, message):
                    rc.parse_page(raw, "0010", 1)

    def test_accepts_returned_page_size_and_last_page(self):
        # 정수 봉투가 실제 형식이고, 항목표의 string 표기도 받는다. 마지막 페이지는 남은 건수만 온다.
        self.assertEqual(rc.parse_page(page(rows := [item()] * 3, total=SIZE + 3, page=2), "0010", 2)[:2], (SIZE + 3, SIZE))
        raw = page(rows, count="3", numOfRows="5", pageNo="1", pageSize="1")
        self.assertEqual(rc.parse_page(raw, "0010", 1)[:2], (3, 5))

    def test_selects_only_explicit_section_text(self):
        # 3.2 뒤 문자(Garay, 3.14 casefold가 바꾸는 U+A7CB)도 판과 관계없이 검토로 간다.
        # 반각·첫가끝·호환 채움, 'ㅡ', NFD '수원'은 자모뿐이라 자리표시다.
        names = ("-", "없음", "\U00010D50", "\ua7cb", "ㅡ", "\uffa0", "\uffda", "\u115f\u1160", "\u1173",
                 "\u1109\u116e\u110b\u116f\u11ab", " \u3164 ")
        rows = [item(), item(section="서울TG~수원IC", name=""), item(section="안성선", name=""),
                item(section="안성면 부근", name="합성"), item(section="합성", name="합성", cnstnCtnt="북안성 방면 공사"),
                item(section="", name="", mtnofKorNm="안성지사"), *[item(section="안성선", name=n) for n in names]]
        matched, review = [], []
        rc.select_items(3, rc.parse_page(page(rows), "0010", 1)[2], matched, review)
        self.assertEqual([(m["position"], m["match"]) for m in matched], [(1, {"useRotnm": "남안성IC~안성IC"})])
        self.assertEqual([(r["position"], r["reason"], r["mentions"]) for r in review],
                         [(2, "blank_section", []), (3, "blank_section", ["useRotnm"]), (4, "mention", ["useRotnm"]),
                          (5, "other_mention", ["cnstnCtnt"]), (6, "blank_section", ["mtnofKorNm"]),
                          *[(n, "blank_section", ["useRotnm"]) for n in range(7, 18)]])
        self.assertEqual(review[5]["record"]["fields"]["icNm"], "-")
        self.assertFalse(rc._no_location("\uffa0수원IC"))
        self.assertEqual(matched[0]["page"], 3)

    def test_markup_goes_to_review_before_matching(self):
        # 태그·문자 참조가 있으면 화면 글자를 알 수 없다.
        rows = [item(section="안성IC&lt;"), item(section="경부선", name="&#xC548;성IC"),
                item(section="경부선", name="평택IC", cnstnCtnt="안<b></b>성 방면"), item(blcCtnt="1차로<br>차단")]
        matched, review = [], []
        rc.select_items(1, rc.parse_page(page(rows), "0010", 1)[2], matched, review)
        self.assertEqual(matched, [])
        self.assertEqual([(r["position"], r["reason"], r["mentions"]) for r in review],
                         [(1, "markup", ["useRotnm"]), (2, "markup", []), (3, "markup", []),
                          (4, "markup", ["useRotnm"])])

    def test_invisible_characters_go_to_review_before_matching(self):
        # 보이지 않는 문자는 일치를 만들거나(`안성`+ZWSP+`면`) 지운다(`안`+ZWSP+`성IC`). JSON `\u0000`도 같다.
        chars = "\x00\x08\x0b\x0c\x0e\x1f\x7f\x9f\u00ad\u034f\u061c\u17b4\u17b5\u180b\u180f\u200b\u200f\u202a\u202e" \
                "\u2060\u206f\ufe00\ufe0f\ufeff\U0001bca0\U0001bca3\U0001d173\U0001d17a\U000e0000\U000e0fff"
        rows = [item(section="무주 안성\u200b면 부근"), item(section="안성\ufe0f면"),
                *[item(section="경부선", name=f"안{c}성IC") for c in chars], item(section="경부선", name="\uffa0수원IC"),
                item(section="경부선", name="평택IC", cnstnCtnt="안\u00ad성 방면"),
                # 채움 문자 앞 제어 문자도 invisible이다.
                item(section="경부선", name="\x1c\u3164"), item(section="\x0b\u3164", name="평택IC"),
                # strip이 지우는 제어 문자만 있어도 빈 값이 아니다.
                item(section="경부선", name="\x1c"), item(section="경부선", name="\x85 "), item(section="\x0b", name="평택IC"),
                item(section="경부선", name="평택IC", blcCtnt="\x0b"),
                item(blcCtnt="1차로\t차단\r\n")]
        matched, review = [], []
        rc.select_items(1, rc.parse_page(page(rows), "0010", 1)[2], matched, review)
        self.assertEqual([m["position"] for m in matched], [len(rows)])
        self.assertEqual([(r["position"], r["reason"]) for r in review], [(n, "invisible") for n in range(1, len(rows))])
        self.assertEqual([r["mentions"] for r in review[:3]], [["useRotnm"], ["useRotnm"], []])


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.temporary = self.enterContext(TemporaryDirectory())
        self.root = Path(self.temporary).resolve() / rc.CLOSURE_SECTION
        self.enterContext(patch.object(rc, "sleep"))

    def collect(self, *responses, name="closures-1", dates=DATES):
        with patch.object(rc, "fetch_page", side_effect=list(responses)) as fetch:
            result = rc.collect_road_closures("0010", name, self.root, KEY, dates)
        return result, fetch

    def test_collects_pages_and_rereads_archive(self):
        first = [item(limtPlanSeq=str(n)) for n in range(SIZE)]
        result, fetch = self.collect(page(first, total=SIZE + 1), page([item(section="합성")], page=2, total=SIZE + 1))
        self.assertEqual(result, {"snapshot_id": "closures-1", "status": "complete", "pages": 2, "rows": SIZE + 1})
        self.assertEqual([call.args for call in fetch.call_args_list], [("0010", 1, KEY, DATES), ("0010", 2, KEY, DATES)])
        bundle = self.root / "closures-1"
        receipt = (bundle / "closures.json").read_text(encoding="utf-8")
        self.assertNotIn(KEY, receipt)
        self.assertNotIn(ENCODED_KEY, receipt)
        selection, record = rc.read_road_closure_snapshot(self.root.parent, "closures-1")
        document = json.loads(selection)
        self.assertEqual((len(document["rows"]), len(document["needs_review"]), document["filters"]), (SIZE, 0, DATES))
        self.assertEqual((record["num_of_rows"], record["filters"], record["selection"]["rows"]), (SIZE, DATES, SIZE))
        self.assertIn("cnstnStrtDates=20261130", record["responses"][1]["source_url"])
        # 기록의 조건을 바꾸면 요청 주소와 맞지 않는다.
        (bundle / "closures.json").chmod(0o600)
        (bundle / "closures.json").write_text(json.dumps({**json.loads(receipt), "filters": {"cnstnStrtDates": "20261201"}}),
                                               encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "페이지가 맞지"):
            rc.read_road_closure_snapshot(self.root.parent, "closures-1")
        (bundle / "closures.json").write_text(receipt, encoding="utf-8")
        (bundle / "page-2.json").chmod(0o600)
        (bundle / "page-2.json").write_bytes(page([item()], page=2, total=SIZE + 1))
        with self.assertRaisesRegex(ValueError, "해시"):
            rc.read_road_closure_snapshot(self.root.parent, "closures-1")

    def test_selection_limit_is_checked_at_write(self):
        # 긴 구간명이 match·record에 겹친 20페이지.
        total = rc.MAX_PAGES * SIZE
        pages = [page([item(section="안성IC" * 50, limtPlanSeq=f"{p}-{n}") for n in range(SIZE)], page=p,
                      total=total) for p in range(1, rc.MAX_PAGES + 1)]
        self.collect(*pages)
        size = len(rc.read_road_closure_snapshot(self.root.parent, "closures-1")[0])
        with patch.object(rc, "SELECTION_MAX_BYTES", size):
            self.collect(*pages, name="fit")
            self.assertEqual(len(rc.read_road_closure_snapshot(self.root.parent, "fit")[0]), size)
        with patch.object(rc, "SELECTION_MAX_BYTES", size - 1):
            self.assertEqual(self.collect(*pages, name="over")[0]["status"], "failed")
        self.assertIn("한도", json.loads((self.root / "over" / "closures.json").read_bytes())["error"])
        self.assertFalse((self.root / "over" / "anseong.json").exists())

    def test_failure_keeps_raw_and_reason(self):
        raw = page([item()], code="LIMIT")
        result, _ = self.collect(raw)
        self.assertEqual(result["status"], "failed")
        bundle = self.root / "closures-1"
        self.assertEqual((bundle / "page-1.json").read_bytes(), raw)
        self.assertIn("LIMIT", json.loads((bundle / "closures.json").read_text(encoding="utf-8"))["error"])
        self.assertFalse((bundle / "anseong.json").exists())
        with self.assertRaisesRegex(ValueError, "완료된"):
            rc.read_road_closure_snapshot(self.root.parent, "closures-1")

    def test_repeated_rows_zero_count_and_page_limit_fail_closed(self):
        first = [item(limtPlanSeq=str(n)) for n in range(SIZE)]
        rest = [item(limtPlanSeq=str(n)) for n in range(SIZE, SIZE + 4)]
        # 조건 없는 실제 노선 0010 1페이지처럼 133006건(1344페이지)이면 첫 페이지에서 멈춘다.
        cases = {"앞 페이지": (page(first, total=SIZE + 1), page([first[0]], page=2, total=SIZE + 1)),
                 "0건": (page([]),), "한도": (page(first, total=133006),),
                 "페이지당 건수가 달라": (page(first, total=SIZE + 3), page(rest, page=2, total=SIZE + 3, size=SIZE - 1))}
        for message, responses in cases.items():
            with self.subTest(message=message):
                result, _ = self.collect(*responses, name=message.encode().hex())
                bundle = self.root / message.encode().hex()
                self.assertEqual((result["status"], result["pages"]), ("failed", len(responses)))
                self.assertIn(message, json.loads((bundle / "closures.json").read_text(encoding="utf-8"))["error"])
                self.assertFalse((bundle / "anseong.json").exists())

    def test_missing_key_and_cli_exit_codes(self):
        with self.assertRaisesRegex(ValueError, rc.SERVICE_KEY_ENV):
            rc.collect_road_closures("0010", "closures-1", self.root, "", DATES)
        with self.assertRaisesRegex(ValueError, "공사 일자"):
            rc.collect_road_closures("0010", "closures-1", self.root, KEY, {"cnstnStrtDates": "20261130", "x": "1"})
        self.assertFalse(self.root.exists())
        argv = ["x", "--route-cd", "0010", "--name", "x", "--cnstn-strt-dates", "20261130"]
        for status, code in (("complete", 0), ("failed", 2)):
            summary = {"snapshot_id": "x", "status": status, "pages": 1, "rows": 0}
            with (self.subTest(status=status), patch("sys.argv", argv),
                  patch.object(rc, "collect_road_closures", return_value=summary) as collect,
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(rc.main(), code)
                self.assertEqual(collect.call_args.args[4], DATES)
        # 공사 일자 조건 없이는 요청하지 않는다.
        with (patch("sys.argv", argv[:-2]), patch.object(rc, "collect_road_closures") as collect,
              contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught):
            rc.main()
        self.assertEqual(caught.exception.code, 1)
        collect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
