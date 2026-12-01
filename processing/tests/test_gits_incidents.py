import contextlib
import hashlib
import io
import json
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from processing.collection import gits_incidents
from processing.collection.gits_incidents import (
    GITS_SECTION, NEAR_BOUNDARY, NO_COORDINATE, RESPONSE_MAX_BYTES, TEXT_CONFLICT, collect_incidents, fetch_incidents, main, parse_incidents,
    read_incidents,
)
from processing.collection.official_web import SourceHTTPError

# 합성 값. 실제 인증 키와 실제 API 응답이 아니다. 구조는 2026-12-01 첫 실제 응답의 요소 이름을 따른다.
KEY = "example/-_+=123"
ENCODED_KEY = "example%2F-_%2B%3D123"
_MODULE = "processing.collection.gits_incidents"


# 기본 좌표는 안성시청 부근(경계 안)이다.
def item_xml(regSeq="900000000001", place1="합성고속도로", place2="(합성방향) 가IC → 나IC", extra="", desc=None,
             x="127.2797", y="37.0080"):
    desc = f"[합성] {place1} {place2}  1,2차로 통제,  낙하물\n" if desc is None else desc
    return ("<itemList><routeId>\n</routeId><linkId>1000000001</linkId><spotId>\n</spotId>"
            f"<regSeq>{regSeq}</regSeq><confirmDate>2026-11-28 10:35:00</confirmDate>"
            "<startDate>2026-11-28 10:35:00</startDate><estEndDate>2026-11-28 11:05:00</estEndDate>"
            "<endDate>\n</endDate><restrictType>1,2차로</restrictType>"
            f"<inciDesc>{desc}</inciDesc>"
            f"<inciPlace1>{place1}</inciPlace1><inciPlace2>{place2}</inciPlace2>"
            f"<coord_x>{x}</coord_x><coord_y>{y}</coord_y>{extra}</itemList>")


def incidents_xml(*items, code="0", message="정상적으로 처리되었습니다.", count=None, common=" ",
                  root="ServiceResult", body=None):
    items = items if items or body is not None else (item_xml(),)
    count = str(len(items)) if count is None else count
    body = f"<msgBody>{''.join(items)}</msgBody>" if body is None else body
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f"<{root}><comMsgHeader>{common}</comMsgHeader><msgHeader><headerCd>{code}</headerCd>"
            f"<headerMsg>{message}</headerMsg><itemCount>{count}</itemCount></msgHeader>{body}</{root}>").encode()


class GitsParseTest(unittest.TestCase):
    def test_example_shape_keeps_text_verbatim_and_blank_values_as_null(self):
        record = parse_incidents(incidents_xml())
        self.assertEqual((record["result_code"], record["result_message"], record["item_count"]),
                         ("0", "정상적으로 처리되었습니다.", "1"))
        item = record["items"][0]
        self.assertEqual(item["fields"]["inciDesc"], "[합성] 합성고속도로 (합성방향) 가IC → 나IC  1,2차로 통제,  낙하물\n")
        self.assertEqual((item["fields"]["startDate"], item["fields"]["estEndDate"], item["fields"]["coord_x"]),
                         ("2026-11-28 10:35:00", "2026-11-28 11:05:00", "127.2797"))
        self.assertEqual((item["fields"]["routeId"], item["fields"]["endDate"]), (None, None))
        self.assertEqual(item["unknown"], {"routeId": "empty", "spotId": "empty", "endDate": "empty"})
        self.assertEqual(item["undocumented"], {})

    def test_anseong_relevance_uses_place_text_without_coordinates(self):
        cases = (("경부고속도로", "(서울방향) 안성IC → 합성IC", "location_text", ["inciPlace2"]),
                 ("안성대로", "(합성방향) 가 → 나", "location_text", ["inciPlace1"]),
                 ("경부고속도로", "(안성방향) 합성IC → 합성JC", "needs_review", []),
                 ("합성로", "(안성 방면) 가 → 나", "needs_review", []),
                 ("합성로", "(안성\u3000방향) 가 → 나", "needs_review", []),
                 ("합성로", "(안성\n방향) 가 → 나", "needs_review", []),
                 ("합성로", "(안성·평택방향) 가 → 나", "needs_review", []),
                 ("합성로", "(평택·안성 방면) 가 → 나", "needs_review", []),
                 ("합성로", "안성IC (평택방향) 가 → 나", "location_text", ["inciPlace2"]),
                 ("합성로", "(합성방향) 가 → 나", "needs_review", []))
        for place1, place2, status, fields in cases:
            relevance = parse_incidents(incidents_xml(item_xml(place1=place1, place2=place2, x="", y="")))["items"][0][
                "anseong_relevance"]
            with self.subTest(place2=place2):
                self.assertEqual((relevance["status"], relevance["matched_fields"]), (status, fields))
                self.assertEqual(relevance.get("reason"), None if fields else NO_COORDINATE)
        # 돌발 내용에만 안성이 있으면 위치로 보지 않는다.
        relevance = parse_incidents(incidents_xml(item_xml(desc="안성시 합성읍 우회", x="", y="")))["items"][0]["anseong_relevance"]
        self.assertEqual(relevance["status"], "needs_review")

    def test_anseong_relevance_uses_legal_boundary_coordinates(self):
        # 경계 파일의 첫 꼭짓점은 경계 위라 사람이 본다.
        boundary = json.loads((Path(gits_incidents.__file__).with_name("anseong_boundary.json")).read_text(encoding="utf-8"))
        vx, vy = boundary["rings"][0][0]
        edge = (f"{math.degrees(vx / 6378137.0):.7f}",
                f"{math.degrees(2 * math.atan(math.exp(vy / 6378137.0)) - math.pi / 2):.7f}")
        cases = (("합성로", ("127.2797", "37.0080"), "inside_boundary", None),  # 안성시청
                 ("합성로", ("127.4337", "37.0761"), "inside_boundary", None),  # 죽산면
                 ("오산시 서부로", ("127.04216", "37.17"), "outside_boundary", None),
                 ("합성로", ("127.1125", "36.9921"), "outside_boundary", None),  # 평택시청
                 ("합성로", edge, "needs_review", NEAR_BOUNDARY),
                 ("합성로", ("127", "37.0"), "needs_review", NO_COORDINATE),
                 ("합성로", ("200.1", "37.1"), "needs_review", NO_COORDINATE),
                 ("안성대로", ("127.1125", "36.9921"), "needs_review", TEXT_CONFLICT),
                 ("안성대로", ("127.2797", "37.0080"), "location_text", None))
        for place1, (x, y), status, reason in cases:
            relevance = parse_incidents(incidents_xml(item_xml(place1=place1, x=x, y=y)))["items"][0]["anseong_relevance"]
            with self.subTest(place1=place1, x=x, y=y):
                self.assertEqual((relevance["status"], relevance.get("reason")), (status, reason))

    def test_no_result_code_is_an_empty_snapshot(self):
        record = parse_incidents(incidents_xml(code="4", message="결과가 존재하지 않습니다.", count="0", body=""))
        self.assertEqual((record["result_code"], record["items"]), ("4", []))
        no_count = incidents_xml(code="4", count="0", body="").replace(b"<itemCount>0</itemCount>", b"")
        self.assertEqual(parse_incidents(no_count)["item_count"], None)
        for raw in (incidents_xml(item_xml(), code="4"), incidents_xml(code="4", count="3", body="<msgBody/>"),
                    incidents_xml(code="4", count="", body=""), incidents_xml(code="4", count="00", body="")):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "결과 없음"):
                parse_incidents(raw)

    def test_undocumented_leaf_is_kept_verbatim(self):
        item = parse_incidents(incidents_xml(item_xml(extra="<newfield> 원문 </newfield>")))["items"][0]
        self.assertEqual(item["undocumented"], {"newfield": " 원문 "})

    def test_format_changes_and_service_errors_are_rejected(self):
        cases = {
            "결과 코드가 정상이 아닙니다\\(6: 등록되지 않은 키 입니다.\\)": incidents_xml(code="6", message="등록되지 않은 키 입니다."),
            "최상위 요소가 실제 응답과 다릅니다\\(serviceresult\\)": incidents_xml(root="serviceresult"),
            "itemCount": incidents_xml(item_xml(), count="2"),
            "정상 응답에 msgBody가 없습니다": incidents_xml(count="0", body=""),
            "itemCount\\)가": incidents_xml(item_xml(), count="x"),
            "comMsgHeader": incidents_xml(common="<returnreasoncode>30</returnreasoncode>"),
            "regSeq": incidents_xml(item_xml(regSeq=" ")),
            "반복": incidents_xml(item_xml(extra="<regSeq>2</regSeq>")),
            "하위 구조": incidents_xml(item_xml(extra="<coord><x>1</x></coord>")),
            # 명세 예시의 소문자 이름. 값이 있어도 endDate를 missing으로, enddate를 undocumented로 두지 않는다.
            "대소문자가 다른 요소가 있습니다\\(enddate\\)": incidents_xml(item_xml(extra="<enddate>2026-11-28 11:00:00</enddate>")),
            "대소문자가 다른 요소가 있습니다\\(REGSEQ\\)": incidents_xml(item_xml(extra="<REGSEQ>2</REGSEQ>")),
            # 접두어 붙은 문서 필드. 값이 있어도 endDate를 missing으로, '{urn:x}endDate'를 undocumented로 두지 않는다.
            "네임스페이스 요소가 있습니다\\(\\{urn:x\\}endDate\\)": incidents_xml(item_xml().replace(
                "<endDate>\n</endDate>", '<g:endDate xmlns:g="urn:x">2026-11-28 11:00:00</g:endDate>')),
            "하위 요소 밖의 글자": incidents_xml(body="<msgBody>글자<itemList><regSeq>1</regSeq></itemList></msgBody>"),
            "실제 응답과 다른 요소가 있습니다\\(item\\)": incidents_xml(body="<msgBody><item/></msgBody>"),
            "itemList 요소에 실제 응답에 없는 속성": incidents_xml(item_xml().replace("<itemList>", '<itemList status="cancelled">')),
            "regSeq 요소에 실제 응답에 없는 속성": incidents_xml(item_xml().replace("<regSeq>", '<regSeq deleted="Y">')),
            "headerCd 요소에 실제 응답에 없는 속성": incidents_xml().replace(b"<headerCd>", b'<headerCd real="6">'),
            "DOCTYPE": b'<!DOCTYPE x [<!ENTITY a "b">]><ServiceResult/>',
            "UTF-8이 아닙니다": '<?xml version="1.0" encoding="EUC-KR"?><ServiceResult/>'.encode(),
            "UTF-8 XML": "<ServiceResult>합성</ServiceResult>".encode("euc-kr"),
            "XML 형식": b"<ServiceResult><msgHeader></ServiceResult>",
            "msgHeader가 없습니다": b"<ServiceResult><msgBody/></ServiceResult>",
            "허용 크기": b" " * (RESPONSE_MAX_BYTES + 1),
        }
        for message, raw in cases.items():
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                parse_incidents(raw)


class GitsTransportTest(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch("processing.collection.official_web.HTTPSConnection"))
        self.connection = self.connect.return_value
        self.response = self.connection.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.headers = {}
        self.response.getheader.side_effect = self.headers.get

    def reply(self, raw):
        self.response.read.return_value = raw
        self.headers["Content-Length"] = str(len(raw))

    def test_request_uses_fixed_host_path_and_only_the_key(self):
        self.reply(incidents_xml())
        self.assertEqual(fetch_incidents(KEY), incidents_xml())
        self.connect.assert_called_once_with("openapigits.gg.go.kr", timeout=15)
        method, target = self.connection.request.call_args.args
        parts = urlsplit(target)
        self.assertEqual((method, parts.path, parse_qs(parts.query)), ("GET", "/api/rest/getIncidentInfo",
                                                                       {"serviceKey": [KEY]}))
        self.assertIn(f"serviceKey={ENCODED_KEY}", target)
        self.assertEqual(self.connection.request.call_args.kwargs["headers"]["User-Agent"],
                         "yeogi-it/official-source-capture")
        self.response.read.assert_called_once_with(RESPONSE_MAX_BYTES + 1)

    def test_invalid_key_does_not_connect(self):
        for key in ("", "short", "key&x=evil", "키값은한글12345", None):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "GITS 인증 키"):
                fetch_incidents(key)
        self.connect.assert_not_called()

    def test_http_errors_use_gits_label(self):
        self.response.status = 302
        with self.assertRaises(SourceHTTPError) as caught:
            fetch_incidents(KEY)
        self.assertEqual(str(caught.exception), "GITS 돌발 API HTTP 응답 오류(302).")

    def test_key_echo_is_rejected_with_gits_message(self):
        for echoed in (KEY, ENCODED_KEY, "example&#47;-_&#43;&#61;123", "exam<!-- 나눔 -->ple/-_+=123"):
            self.reply(incidents_xml(message=echoed))
            with self.subTest(echoed=echoed), self.assertRaises(ValueError) as caught:
                fetch_incidents(KEY)
            self.assertEqual(str(caught.exception), "GITS 돌발 API 응답에 인증 키가 포함되어 수집을 중단했습니다.")
        self.reply(incidents_xml().decode().encode("utf-16"))
        with self.assertRaisesRegex(ValueError, "GITS 돌발 API 응답에 NUL 바이트"):
            fetch_incidents(KEY)


class GitsCollectTest(unittest.TestCase):
    def setUp(self):
        self.private = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.private / GITS_SECTION
        self.fetch = self.enterContext(patch(_MODULE + ".fetch_incidents"))

    def collect(self, raw):
        self.fetch.return_value = raw
        summary = collect_incidents("run", self.root, KEY)
        directory = self.root / "run"
        return summary, json.loads((directory / "capture.json").read_bytes()), directory

    def test_parsed_snapshot_keeps_raw_record_and_reads_back_without_key(self):
        raw = incidents_xml(item_xml("1", place2="(서울방향) 안성IC → 합성IC"), item_xml("2"))
        summary, receipt, directory = self.collect(raw)
        self.assertEqual(summary, {"capture_id": "run", "status": "parsed", "items": 2, "location_text": 1,
                                   "inside_boundary": 1})
        self.fetch.assert_called_once_with(KEY)
        self.assertEqual((directory / "incidents.xml").read_bytes(), raw)
        self.assertEqual(receipt["response"]["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(receipt["source_url"], "https://openapigits.gg.go.kr/api/rest/getIncidentInfo")
        stored, read_receipt = read_incidents(self.private, "run")
        self.assertEqual(read_receipt, receipt)
        self.assertEqual([item["fields"]["regSeq"] for item in stored["record"]["items"]], ["1", "2"])
        for path in directory.iterdir():
            self.assertNotIn(KEY.encode(), path.read_bytes())
            self.assertNotIn(b"serviceKey", path.read_bytes())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_parse_failure_keeps_raw_and_reason(self):
        raw = incidents_xml(code="8", message="요청 제한을 초과하였습니다.")
        summary, receipt, directory = self.collect(raw)
        self.assertEqual(summary["status"], "parse_failed")
        self.assertIn("8: 요청 제한을 초과하였습니다.", receipt["error"])
        self.assertEqual((directory / "incidents.xml").read_bytes(), raw)
        self.assertFalse((directory / "incidents.json").exists())
        with self.assertRaisesRegex(ValueError, "파싱이 완료된"):
            read_incidents(self.private, "run")

    def test_fetch_failure_records_reason_without_raw(self):
        self.fetch.side_effect = ValueError("GITS 돌발 API 응답에 인증 키가 포함되어 수집을 중단했습니다.")
        summary = collect_incidents("run", self.root, KEY)
        self.assertEqual(summary["status"], "fetch_failed")
        self.assertEqual(sorted(path.name for path in (self.root / "run").iterdir()), ["capture.json"])

    def test_missing_key_stops_before_request(self):
        with self.assertRaisesRegex(ValueError, "GITS_SERVICE_KEY"):
            collect_incidents("run", self.root, "")
        self.fetch.assert_not_called()

    def test_read_rejects_tampered_raw_record_and_old_parser(self):
        _, _, directory = self.collect(incidents_xml())
        parsed = directory / "incidents.json"
        stored = json.loads(parsed.read_bytes())
        for change, message in ((lambda data: data["record"]["items"][0]["fields"].update(inciDesc="변경"), "파싱 결과"),
                                (lambda data: data.update(parser_version="gits-incident-parser-v0"), "다른 파서 버전")):
            data = json.loads(json.dumps(stored))
            change(data)
            parsed.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                read_incidents(self.private, "run")
        raw = directory / "incidents.xml"
        raw.write_bytes(raw.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "원본 해시"):
            read_incidents(self.private, "run")

    def test_main_exit_codes(self):
        with (patch(_MODULE + ".GITS_ROOT", self.root), patch.dict(os.environ, {"GITS_SERVICE_KEY": KEY}),
              contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as error):
            self.fetch.return_value = incidents_xml()
            with patch("sys.argv", ["gits_incidents", "--name", "ok"]):
                self.assertEqual(main(), 0)
            self.fetch.return_value = b"<oops/>"
            with patch("sys.argv", ["gits_incidents", "--name", "bad"]):
                self.assertEqual(main(), 2)
            with patch.dict(os.environ, {"GITS_SERVICE_KEY": ""}), patch("sys.argv", ["gits_incidents", "--name", "x"]):
                self.assertEqual(main(), 1)
        self.assertIn("GITS_SERVICE_KEY", error.getvalue())
        self.assertNotIn(KEY, error.getvalue())


if __name__ == "__main__":
    unittest.main()
