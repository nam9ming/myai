import contextlib
import csv
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from processing.collection import tcs_works as tcs

# 합성 행. 시공사가 붙은 13열이며 실제 신고 자료가 아니다. 12열은 `row()[:12]`다.


def row(number=1, police="합성", road="합성로", control="", name="합성 공사", builder="합성건설", code="9999"):
    seq = f"{number:06d}"
    return [f"{code}-2026-{seq}", code, "2026", seq, police, "20261201", "20261231", "0900", "1800",
            road, control, name, builder]


def csv_bytes(*rows, encoding="utf-8"):
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\r\n").writerows(rows)
    return buffer.getvalue().encode(encoding)


class DecodeTest(unittest.TestCase):
    def test_utf8_bom_and_cp949_are_detected(self):
        raw = csv_bytes(row(road="경기도 안성시 합성로"))
        self.assertEqual(tcs.decode_csv(raw)[1], "utf-8")
        self.assertEqual(tcs.decode_csv(b"\xef\xbb\xbf" + raw), tcs.decode_csv(raw))
        self.assertEqual(tcs.decode_csv(csv_bytes(row(road="경기도 안성시 합성로"), encoding="cp949")),
                         tcs.decode_csv(raw)[:1] + ("cp949",))
        self.assertEqual(tcs.decode_csv(b"a,b\r\n"), ("a,b\r\n", "utf-8"))

    def test_unknown_or_ambiguous_encodings_fail_closed(self):
        # '각각'의 UTF-8 바이트는 CP949로도 다른 글자로 읽힌다.
        cases = {"NUL": "가".encode("utf-16"), "UTF-8 또는 CP949": b"\xff\xfe\x80", "양쪽": "각각".encode()}
        for message, raw in cases.items():
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                tcs.decode_csv(raw)


class ParseTest(unittest.TestCase):
    def test_keeps_columns_verbatim_and_marks_layout_gaps(self):
        records, rejected = tcs.parse_tcs_csv(csv_bytes(row(road=' 합성로 1, "2"개소', control="")).decode())
        self.assertEqual(rejected, [])
        record = records[0]
        self.assertEqual([record["fields"]["constFromTime"], record["fields"]["constToTime"]], ["0900", "1800"])
        self.assertEqual(record["fields"]["constRoad"], ' 합성로 1, "2"개소')
        self.assertIsNone(record["fields"]["trafficControl"])
        self.assertEqual(record["unknown"], {"anouncePol": "not_in_layout", "trafficControl": "empty"})

    def test_rejects_rows_with_reasons_and_bad_files(self):
        shifted = row(2)
        shifted.insert(5, "")
        wrong_seq = row(3)
        wrong_seq[0] = "9999-2026-000004"
        bad_date = row(5)
        bad_date[5] = "2026-12-01"
        text = csv_bytes(row(1), row(1), shifted, wrong_seq, bad_date, ["seq", "poliCode"]).decode() + "\r\n"
        records, rejected = tcs.parse_tcs_csv(text)
        self.assertEqual(len(records), 1)
        expected = [(2, "같은 일련번호"), (3, "열 수가 14개"), (4, "일련번호(seq)가"), (5, "6번째 열의"), (6, "열 수가 2개")]
        self.assertEqual([r["line"] for r in rejected], [line for line, _ in expected])
        for entry, (_, reason) in zip(rejected, expected):
            self.assertTrue(entry["reason"].startswith(reason), entry["reason"])
        self.assertEqual(rejected[1]["columns"], shifted)

    def test_real_header_and_optional_builder_column(self):
        # 실제 CSV처럼 머리글 뒤 12열 행과 시공사가 붙은 13열 행이 섞인다.
        records, rejected = tcs.parse_tcs_csv(csv_bytes(tcs.HEADER, row(1)[:12], row(2)).decode())
        self.assertEqual(rejected, [])
        self.assertEqual([r["line"] for r in records], [2, 3])
        self.assertIsNone(records[0]["fields"]["builderName"])
        self.assertEqual(records[0]["unknown"], {"anouncePol": "not_in_layout", "builderName": "not_in_row",
                                                 "trafficControl": "empty"})
        self.assertEqual(records[1]["fields"]["builderName"], "합성건설")
        with self.assertRaisesRegex(ValueError, "머리글"):
            tcs.parse_tcs_csv(csv_bytes(["seq", "poliName"], row(1)).decode())

    def test_each_line_is_one_record(self):
        # 실제 CSV처럼 시공사 따옴표가 닫히지 않아도 그 줄만 거부하고 다음 행은 읽는다.
        unclosed = ",".join(row(2)[:12]) + ',"합성건설(주), (유)합성'
        text = "\r\n" + csv_bytes(row(1)).decode() + unclosed + "\r\n" + csv_bytes(row(3), row(3), row(4)).decode()
        text += ",".join(row(5)) + ',"a"b\r\n'
        records, rejected = tcs.parse_tcs_csv(text)
        self.assertEqual([r["line"] for r in records], [2, 4, 6])
        self.assertEqual([(r["line"], r["reason"][:5]) for r in rejected], [(3, "시공사 열"), (5, "같은 일련"), (7, "따옴표·구")])
        self.assertEqual(rejected[0]["text"], unclosed)

    def test_multiline_values_fail_the_file(self):
        # 여러 줄 값 안의 정상 행 모양 줄을 행으로 받으면 안 된다. 시공사 열이면 첫 줄은 깨진 줄 모양이어도
        # 닫는 조각 줄이 그 모양일 수 없어 파일 전체가 실패한다.
        inner = ",".join(row(9, road="경기도 안성시 합성로")[:12])
        for values, line in (({"road": f"합성로\r\n{inner}\r\n2구간"}, 2), ({"builder": f"합성건설\r\n{inner}\r\n2"}, 4),
                             ({"builder": "합성건설\r\n2"}, 3)):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, f"CSV {line}행의 따옴표"):
                tcs.parse_tcs_csv(csv_bytes(row(1), row(2, **values)).decode())

    def test_anseong_selection_uses_road_and_police_only(self):
        rows = [row(1, road="경기도 안성시 공도읍 합성로"), row(2, police="안성"), row(3, road="무주군 안성면 합성로"),
                row(4, name="안성 방면 합성 공사"), row(5, builder="안성건설"), row(6),
                row(7, police="", road="", name="안성 방면 합성 공사"), row(8, police="", road=""),
                row(9, police="-", road="없음"), row(10, police="", road=" - ", control="안성 방면 통제"),
                row(11, police="", road="\U00010D50", name="안성 방면 합성 공사"), row(12, police="ㅡ", road="ㅡ"),
                row(13, police=" - ", road="ㅡ ㅡ"), row(14, police="\uffa0", road="\uffa0"),
                row(15, police="\u1160", road="\u115f\u1160"), row(16, police="\uffda", road="\u1173")]
        matched, review = tcs.select_records(tcs.parse_tcs_csv(csv_bytes(*rows).decode())[0])
        self.assertEqual([m["match"] for m in matched],
                         [{"constRoad": "경기도 안성시 공도읍 합성로"}, {"poliName": "안성"}])
        self.assertEqual([(r["record"]["line"], r["reason"], r["mentions"]) for r in review],
                         [(3, "mention", ["constRoad"]), (4, "other_mention", ["constName"]),
                          (7, "blank_location", ["constName"]), (8, "blank_location", []),
                          (9, "blank_location", []), (10, "blank_location", ["trafficControl"]),
                          # 3.2 뒤 문자만 있으면 판과 관계없이 검토다(3.14 isalnum이면 other_mention).
                          (11, "blank_location", ["constName"]),
                          # 'ㅡ'와 반각·첫가끝 자모·채움 문자도 자리표시다.
                          (12, "blank_location", []), (13, "blank_location", []), (14, "blank_location", []),
                          (15, "blank_location", []), (16, "blank_location", [])])
        self.assertEqual([review[4]["record"]["fields"]["poliName"], review[5]["record"]["fields"]["constRoad"]],
                         ["-", " - "])

    def test_markup_in_read_columns_goes_to_review(self):
        # 읽는 네 열만 본다. 시공사 열은 보지 않는다.
        rows = [row(1, road="안성시 &amp; 평택시"), row(2, police="&#xC548;성"), row(3, control="안<b></b>성 방면"),
                row(4, name="<br>"), row(5, builder="<b>합성</b>건설")]
        matched, review = tcs.select_records(tcs.parse_tcs_csv(csv_bytes(*rows).decode())[0])
        self.assertEqual(matched, [])
        self.assertEqual([(r["record"]["line"], r["reason"], r["mentions"]) for r in review],
                         [(1, "markup", ["constRoad"]), (2, "markup", []), (3, "markup", []), (4, "markup", [])])

    def test_invisible_characters_in_read_columns_go_to_review(self):
        # 보이지 않는 문자가 `안성`을 가르면 조용히 빠진다. 시공사 열은 보지 않는다.
        rows = [row(1, police="안\u200b성"), row(2, road="안\u00ad성시 합성로"), row(3, control="\x01"),
                row(4, name="안\ufe0f성 방면"), row(5, builder="안\u200b성건설"), row(6, police="", road=" \u3164 "),
                row(7, name="\x1f\u3164"), row(8, name="\x1f"), row(9, control="\x0c"), row(10, police="\x1c", road="")]
        matched, review = tcs.select_records(tcs.parse_tcs_csv(csv_bytes(*rows).decode())[0])
        self.assertEqual(matched, [])
        self.assertEqual([(r["record"]["line"], r["reason"]) for r in review],
                         [(1, "invisible"), (2, "invisible"), (3, "invisible"), (4, "invisible"), (6, "blank_location"),
                          (7, "invisible"), (8, "invisible"), (9, "invisible"), (10, "invisible")])


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.temporary = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.temporary / tcs.TCS_SECTION
        self.source = self.temporary / "operator.csv"

    def run_import(self, raw):
        self.source.write_bytes(raw)
        return tcs.import_tcs(self.source, "tcs-1", self.root)

    def test_import_and_reread(self):
        raw = csv_bytes(row(1, road="안성시 합성로"), row(2), encoding="cp949")
        summary = self.run_import(raw)
        self.assertEqual(summary, {"import_id": "tcs-1", "status": "complete", "records": 2, "rows": 1,
                                   "needs_review": 0, "rejected": 0})
        bundle = self.root / "tcs-1"
        self.assertEqual((bundle / "source.csv").read_bytes(), raw)
        selection, receipt = tcs.read_tcs_snapshot(self.temporary, "tcs-1")
        self.assertEqual(json.loads(selection)["encoding"], "cp949")
        self.assertEqual(receipt["selection"]["sha256"], hashlib.sha256(selection).hexdigest())
        (bundle / "anseong.json").chmod(0o600)
        (bundle / "anseong.json").write_bytes(selection.replace("안성시".encode(), "평택시".encode()))
        with self.assertRaisesRegex(ValueError, "다릅니다"):
            tcs.read_tcs_snapshot(self.temporary, "tcs-1")

    def test_partial_and_failed_imports_keep_raw_and_reason(self):
        self.assertEqual(self.run_import(csv_bytes(row(1), ["x"]))["status"], "partial")
        self.assertEqual(tcs.read_tcs_snapshot(self.temporary, "tcs-1")[1]["selection"]["rejected"], 1)
        self.source.write_bytes(b"\xff\xfe\x80")
        self.assertEqual(tcs.import_tcs(self.source, "tcs-2", self.root)["status"], "failed")
        receipt = json.loads((self.root / "tcs-2" / "tcs.json").read_text(encoding="utf-8"))
        self.assertIn("UTF-8 또는 CP949", receipt["error"])
        self.assertEqual((self.root / "tcs-2" / "source.csv").read_bytes(), b"\xff\xfe\x80")
        with self.assertRaisesRegex(ValueError, "보관 기록"):
            tcs.read_tcs_snapshot(self.temporary, "tcs-2")

    def test_selection_limit_is_checked_at_write(self):
        self.run_import(csv_bytes(row(1, road="안성시")))
        size = len(tcs.read_tcs_snapshot(self.temporary, "tcs-1")[0])
        with patch.object(tcs, "SELECTION_MAX_BYTES", size):
            self.assertEqual(tcs.import_tcs(self.source, "fit", self.root)["status"], "complete")
            self.assertEqual(len(tcs.read_tcs_snapshot(self.temporary, "fit")[0]), size)
        with patch.object(tcs, "SELECTION_MAX_BYTES", size - 1):
            self.assertEqual(tcs.import_tcs(self.source, "over", self.root)["status"], "failed")
        self.assertIn("한도", json.loads((self.root / "over" / "tcs.json").read_bytes())["error"])
        self.assertFalse((self.root / "over" / "anseong.json").exists())

    def test_cli_exit_codes(self):
        with patch("sys.argv", ["x", "--csv"]), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                tcs.main()
        self.assertEqual(caught.exception.code, 1)
        self.source.write_bytes(csv_bytes(row(1)))
        with (patch("sys.argv", ["x", "--csv", str(self.source), "--name", "bad name"]),
              contextlib.redirect_stderr(io.StringIO()) as error):
            self.assertEqual(tcs.main(), 1)
        self.assertIn("TCS CSV 보관 실패", error.getvalue())
        with (patch("sys.argv", ["x", "--csv", str(self.source), "--name", "tcs-3"]),
              patch.object(tcs, "TCS_ROOT", self.root), contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(tcs.main(), 0)


class ReviewTextTest(unittest.TestCase):
    def test_title_is_the_work_name_and_dates_are_readable(self):
        title, text = tcs.review_text({
            "seq": "1310-2024-000240", "poliName": "안성", "constFromDate": "20270701", "constToDate": "20270731",
            "constFromTime": "0900", "constToTime": "1700", "constRoad": "국도 45호선 동향교 (용인방향)",
            "trafficControl": None, "constName": "국도 77호선 조암교 등 시설물 보수공사중 교량점검시설 설치",
        })
        self.assertEqual(title, "국도 77호선 조암교 등 시설물 보수공사중 교량점검시설 설치")
        self.assertEqual(text.splitlines(), [
            "공사명: 국도 77호선 조암교 등 시설물 보수공사중 교량점검시설 설치",
            "공사 위치: 국도 45호선 동향교 (용인방향)",
            "공사 시작일: 2027-07-01",
            "공사 종료일: 2027-07-31",
            "작업 시작 시각: 09:00",
            "작업 종료 시각: 17:00",
            "관할 경찰서: 안성",
            "공사 일련번호: 1310-2024-000240",
            "출처: UTIC 교통정보센터 공사정보",
        ])
        # 원시 열 이름이 본문에 가지 않고, 관할 원문('안성')에 말을 덧붙이지 않는다.
        self.assertNotIn("constFromDate", text)
        self.assertNotIn("안성경찰서", text)

    def test_other_shapes_stay_and_empty_cells_are_left_out(self):
        title, text = tcs.review_text({
            "seq": "1310-2026-000001", "constName": "합성 공사", "constFromDate": "2026.1.2", "constToDate": None,
            "constFromTime": "0", "constToTime": "2400", "constRoad": " 안성시 일원 ", "trafficControl": "부분통제",
        })
        self.assertEqual(title, "합성 공사")
        self.assertIn("공사 시작일: 2026.1.2", text)
        self.assertNotIn("공사 종료일", text)
        self.assertIn("작업 시작 시각: 0", text)
        self.assertIn("작업 종료 시각: 24:00", text)
        self.assertIn("공사 위치: 안성시 일원", text)
        self.assertIn("교통 통제: 부분통제", text)
        self.assertNotIn("없음", text)

    def test_rows_that_cannot_be_built_go_to_review(self):
        # 공사명이 없으면 위치·일련번호로 제목을 대신하지 않는다.
        self.assertIsNone(tcs.review_text({"seq": "1310-2026-000002", "constRoad": "안성시 일원"}))
        self.assertIsNone(tcs.review_text({"seq": "1310-2026-000003", "constName": "  "}))
        # 문자열이 아닌 값·제어 문자(탭 포함)가 있는 행은 묶음 전체를 막지 않고 그 행만 검토로 보낸다.
        self.assertIsNone(tcs.review_text({"constName": "합성 공사", "constFromDate": 20270701}))
        self.assertIsNone(tcs.review_text({"constName": "합성\t공사"}))
        self.assertIsNone(tcs.review_text({"constName": "합성 공사", "constRoad": "안성\x07"}))
        # 앞뒤에 붙은 탭·줄바꿈도 떼어 내기 전에 걸러 사람 검토로 보낸다.
        self.assertIsNone(tcs.review_text({"constName": "\t합성 공사"}))
        # 한글 채움 문자·폭 없는 문자만 있는 공사명은 빈 공사명이고, 그런 다른 칸은 줄을 쓰지 않는다.
        self.assertIsNone(tcs.review_text({"constName": "\u3164"}))
        self.assertIsNone(tcs.review_text({"constName": "\u200b \u3164"}))
        self.assertNotIn("공사 위치", tcs.review_text({"constName": "합성 공사", "constRoad": "\u3164"})[1])
        self.assertIsNone(tcs.review_text({"constName": "합성 공사", "seq": "1310-2026-000004\n"}))

    def test_inputs_keep_rows_that_cannot_be_built_with_line_and_reason(self):
        rows = [
            {"match": {}, "record": {"line": 591, "fields": {"seq": "1310-2024-000240", "constName": "합성 공사"}}},
            {"match": {}, "record": {"line": 600, "fields": {"seq": "1310-2024-000241", "constName": "합성\t공사"}}},
            {"match": {}, "record": {"line": 601, "fields": {"seq": "1310-2024-000242", "constName": None}}},
            {"match": {}, "record": {"line": 602, "fields": {"seq": "1310-2024-000243", "constName": "합성", "constToDate": 1}}},
        ]
        built, review = tcs.review_inputs(rows)
        self.assertEqual([(b["line"], b["title"]) for b in built], [(591, "합성 공사")])
        self.assertEqual(review, [
            {"line": 600, "seq": "1310-2024-000241", "reason": "control_character"},
            {"line": 601, "seq": "1310-2024-000242", "reason": "no_work_name"},
            {"line": 602, "seq": "1310-2024-000243", "reason": "not_text"},
        ])

if __name__ == "__main__":
    unittest.main()
