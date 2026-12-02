import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from processing.collection import tcs_review, tcs_works
from processing.tests.test_tcs_works import csv_bytes, row


def selected(line, **fields):
    base = {"seq": f"9999-2026-{line:06d}", "constName": f"합성 공사 {line}", "constRoad": "경기도 안성시 합성로"}
    return {"match": {}, "record": {"line": line, "fields": {**base, **fields}}}


class PlanTest(unittest.TestCase):
    def test_built_rows_are_split_under_the_d03_limit_and_ids_follow_the_sequence(self):
        chunks, review = tcs_review.plan([selected(n) for n in range(1, 121)], tcs_works.REFERENCE_URL, 1)
        self.assertEqual([len(c) for c in chunks], [50, 50, 20])
        self.assertEqual(review, [])
        first = chunks[0][0]
        self.assertEqual((first["asset"], first["title"], first["version_no"]), ("1", "합성 공사 1", 1))
        self.assertTrue(first["cleaned_text"].startswith("공사명: 합성 공사 1\n공사 위치: 경기도 안성시 합성로"))
        # 같은 공사의 새 버전은 문서 ID가 같고 버전 ID만 다르다.
        again, _ = tcs_review.plan([selected(1)], tcs_works.REFERENCE_URL, 2)
        self.assertEqual(again[0][0]["document_id"], first["document_id"])
        self.assertNotEqual(again[0][0]["document_version_id"], first["document_version_id"])
        with self.assertRaises(ValueError):
            tcs_review.plan([selected(1)], tcs_works.REFERENCE_URL, 0)

    def test_rows_that_cannot_be_built_or_are_too_large_go_to_review(self):
        rows = [selected(1), selected(2, constName="합성\t공사"), selected(3, constName=None),
                selected(4, constRoad="가" * (tcs_review.MAX_JSON_BYTES // 3 + 1))]
        chunks, review = tcs_review.plan(rows, tcs_works.REFERENCE_URL, 1)
        self.assertEqual([[d["asset"] for d in c] for c in chunks], [["1"]])
        self.assertEqual([(r["line"], r["reason"]) for r in review],
                         [(2, "control_character"), (3, "no_work_name"), (4, "too_large")])


class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.private = Path(self.enterContext(TemporaryDirectory())).resolve() / "private"
        self.private.mkdir(mode=0o700)
        root = self.private / tcs_works.TCS_SECTION
        raw = csv_bytes(tcs_works.HEADER, row(1, road="경기도 안성시 합성로")[:12], row(2, police="안성")[:12],
                        row(3, police="안성", name="합성\t공사")[:12], row(4, police="합성")[:12])
        source = self.private / "operator.csv"
        source.write_bytes(raw)
        self.assertEqual(tcs_works.import_tcs(source, "works", root)["status"], "complete")

    def test_prepares_built_rows_reports_review_rows_and_writes_inputs(self):
        inputs = self.private / "inputs"
        report = tcs_review.prepare(self.private, "works", "tcs-auto", inputs=inputs)
        self.assertEqual(report["status"], "partial")
        self.assertEqual((report["rows"], report["prepared"]), (3, 2))
        self.assertEqual([(r["seq"], r["reason"]) for r in report["needs_review"]],
                         [("9999-2026-000003", "control_character")])
        prepared = json.loads((self.private / "collection-d03" / "tcs-auto-01" / "source-import.json").read_bytes())
        self.assertEqual(sorted(d["title"] for d in prepared["documents"]), ["합성 공사", "합성 공사"])
        self.assertEqual(len(list(inputs.glob("*.json"))), 2)
        written = json.loads(next(inputs.glob("*.json")).read_text())
        self.assertTrue(written["blocks"][0]["text"].startswith("공사명: 합성 공사"))
        # 명령은 보고를 내고, 사람 검토 행이 있으면 3으로 끝난다.
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = tcs_review.main(["--root", str(self.private), "--name", "works", "--prefix", "tcs-auto-v2",
                                    "--version", "2"])
        self.assertEqual(code, 3)
        self.assertEqual(json.loads(out.getvalue())["prepared"], 2)

    def test_does_not_call_d03_when_nothing_can_be_built(self):
        rows = [selected(1, constName=None)]
        chunks, review = tcs_review.plan(rows, tcs_works.REFERENCE_URL, 1)
        self.assertEqual((chunks, [r["reason"] for r in review]), ([], ["no_work_name"]))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = tcs_review.main(["--root", str(self.private), "--name", "없는-묶음", "--prefix", "x"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out.getvalue())["status"], "failed")


if __name__ == "__main__":
    unittest.main()
