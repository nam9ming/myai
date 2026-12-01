"""새 수집 종류(강좌·도서관 행사·고시·청년정책·아트홀·체육시설 공지·도서관 이용시간)의 D03 준비를 합성 묶음으로 시험한다."""

import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from processing.collection import (
    arthall_batch, edu_course_batch, event_api, gits_incidents, gosi_batch, library_program_batch, reference_tables, road_closures,
    sports_batch, tcs_works, youth_batch,
)
from processing.collection.d03 import prepare
from processing.collection.d03_sources import capture_assets
from processing.collection.official_web import SourceHTTPError
from processing.tests import (
    test_arthall, test_edu_courses, test_gosi_notices, test_library_programs, test_reference_garbage, test_reference_tables,
    test_event_api, test_gits_incidents, test_road_closures, test_sports_notices, test_tcs_works,
    test_youth_policy,
)


def _capture(private: Path, kind: str, robots_error: bool = False) -> None:
    """수집기를 요청 없이 실행해 실제 보관 형식의 합성 묶음을 만든다(묶음 이름은 모두 run)."""
    if kind == "course":
        with (patch.object(edu_course_batch, "sleep"),
              patch.object(edu_course_batch, "fetch_listing", return_value=test_edu_courses._listing("5086", "5085", total=1)),
              patch.object(edu_course_batch, "fetch_detail", side_effect=lambda key, **_: test_edu_courses._detail(key).encode())):
            edu_course_batch.capture_course_batch("run", private / edu_course_batch.COURSE_SECTION)
    elif kind == "program":
        with (patch.object(library_program_batch, "sleep"),
              patch.object(library_program_batch, "fetch_program_listing", return_value=test_library_programs.listing(
                  test_library_programs.row("9"), test_library_programs.row("7", "접수마감"), total=1)),
              patch.object(library_program_batch, "fetch_program_detail",
                           side_effect=lambda key, **_: test_library_programs.detail(key).encode())):
            library_program_batch.capture_program_batch("run", private / library_program_batch.PROGRAM_SECTION)
    elif kind == "gosi":
        with (patch.object(gosi_batch, "sleep"),
              patch.object(gosi_batch, "fetch_gosi_listing", return_value=test_gosi_notices.listing("3", "2", total=1)),
              patch.object(gosi_batch, "fetch_gosi_detail", side_effect=lambda key, **_: test_gosi_notices.detail(key).encode())):
            gosi_batch.capture_gosi_batch("run", private / gosi_batch.GOSI_SECTION)
    elif kind == "youth":
        youth = test_youth_policy
        with (patch.object(youth_batch, "sleep"),
              patch.object(youth_batch, "fetch_youth_listing", return_value=youth.listing(youth.card("9"), youth.card("8"))),
              patch.object(youth_batch, "fetch_youth_detail",
                           side_effect=lambda key, **_: youth.detail(key, body=youth.BODY + key).encode())):
            youth_batch.capture_youth_batch("run", private / youth_batch.YOUTH_SECTION)
    elif kind == "arthall":
        with (patch.object(arthall_batch, "sleep"),
              patch.object(arthall_batch, "fetch_listing", return_value=test_arthall.listing("9", "7")),
              patch.object(arthall_batch, "fetch_detail", side_effect=lambda key, **_: test_arthall.detail(key).encode())):
            arthall_batch.capture_arthall_batch(2026, 12, "run", private / arthall_batch.ARTHALL_SECTION)
    elif kind == "sports":
        robots = {"side_effect": SourceHTTPError(400, "체육시설 robots.txt")} if robots_error else {
            "return_value": test_sports_notices.ROBOTS}
        with (patch.object(sports_batch, "sleep"), patch.object(sports_batch, "fetch_robots", **robots),
              patch.object(sports_batch, "fetch_listing", return_value=test_sports_notices.listing("111", "96")),
              patch.object(sports_batch, "fetch_detail", side_effect=lambda key, **_: test_sports_notices.detail(key).encode())):
            sports_batch.capture_sports_batch("run", private / sports_batch.SPORTS_SECTION)
    else:
        with patch.object(reference_tables, "fetch_page", return_value=test_reference_tables.page().encode()):
            reference_tables.capture_reference("library-hours", "run", private / reference_tables.REFERENCE_SECTION)


# 목록에만 있는 문구(접수현황·신청기간) 때문에 상세와 목록 원본을 짝으로 등록하는 종류
PAIRED = ("program", "youth")
# 수집 종류: (수집 구역, 고를 원본 키, 원본 파일, 등록 방식)
KINDS = {
    "course": (edu_course_batch.COURSE_SECTION, "5086", "detail-5086.html", "official-web-edu-course"),
    "program": (library_program_batch.PROGRAM_SECTION, "9", "detail-9.html", "official-web-library-program"),
    "gosi": (gosi_batch.GOSI_SECTION, "3", "detail-3.html", "official-web-gosi"),
    "youth": (youth_batch.YOUTH_SECTION, "9", "detail-9.html", "official-web-youth-policy"),
    "arthall": (arthall_batch.ARTHALL_SECTION, "9", "detail-9.html", "official-web-arthall"),
    "sports": (sports_batch.SPORTS_SECTION, "96", "detail-96.html", "official-web-sports-notice"),
    "reference": (reference_tables.REFERENCE_SECTION, "library-hours", "page.html", "official-web-reference-table"),
}


def _expected(private: Path, kind: str, key: str) -> dict:
    """수집 기록에 남은 원본 경로·해시·원문 주소·수신 시각."""
    section, _, filename, method = KINDS[kind]
    directory = private / section / "run"
    if kind == "reference":
        record = json.loads((directory / "capture.json").read_bytes())
        return {"raw_asset_path": f"{section}/run/page.html", "raw_sha256": record["raw"]["sha256"],
                "official_url": record["source_url"], "collected_at": record["fetched_at"], "collection_method": method}
    receipt = json.loads((directory / "batch.json").read_bytes())
    if key.startswith("listing-"):
        entry = next(page for page in receipt["pages"] if key.removeprefix("listing-") in page["web_ids"])
        method = {"program": "official-web-library-program-listing", "youth": "official-web-youth-policy-listing"}[kind]
    else:
        entry = next(item for item in receipt["items"] if item["web_id"] == key)
    return {"raw_asset_path": f"{section}/run/{entry['file']}", "raw_sha256": entry["sha256"],
            "official_url": entry["source_url"], "collected_at": entry["fetched_at"], "collection_method": method}


class NewKindD03Test(unittest.TestCase):
    def setUp(self):
        self.private = Path(self.enterContext(TemporaryDirectory())).resolve() / "private"
        self.private.mkdir(mode=0o700)
        for kind in KINDS:
            _capture(self.private, kind)
        self.count = 0

    def review(self, kind, keys, *, archive_kind=None, document_id=None, urls=None):
        self.count += 1
        documents = [{
            "asset": key, "official_url": (urls or {}).get(key) or _expected(self.private, kind, key)["official_url"],
            "document_id": document_id or f"40000000-0000-4000-8000-{self.count:06d}{index:06d}",
            "document_version_id": f"50000000-0000-4000-8000-{self.count:06d}{index:06d}", "version_no": self.count,
            "publisher": "안성시", "title": "사람이 검토한 합성 제목", "published_date": None, "official_number": None,
            "collected_at": None, "cleaned_text": "사람이 검토한 합성 본문", "redaction_log": [],
        } for index, key in enumerate(keys)]
        path = self.private / f"review-{self.count}.json"
        path.write_text(json.dumps({"archive_kind": archive_kind or kind, "archive_name": "run",
                                    "data_kind": "synthetic", "documents": documents}, ensure_ascii=False))
        return path

    def prepared(self, name):
        return json.loads((self.private / "collection-d03" / name / "source-import.json").read_bytes())["documents"]

    def keys(self, kind):
        key = KINDS[kind][1]
        return [key, f"listing-{key}"] if kind in PAIRED else [key]

    def test_prepare_links_revalidated_raw_url_and_time(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                keys = self.keys(kind)
                self.assertEqual(prepare(self.review(kind, keys), f"ok-{kind}", self.private)["documents"], len(keys))
                for key, document in zip(keys, self.prepared(f"ok-{kind}")):
                    expected = _expected(self.private, kind, key)
                    expected["collected_at"] = expected["collected_at"].replace("+00:00", "Z")
                    self.assertEqual({field: document[field] for field in expected}, expected)
                    raw = (self.private / document["raw_asset_path"]).read_bytes()
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), document["raw_sha256"])
                    self.assertEqual((document["use_review"], document["check_result"]), ("pending", "unchecked"))

    def test_rejects_tampered_raw_wrong_asset_url_or_kind(self):
        bad_keys = {"course": "4673", "program": "8", "gosi": "1", "youth": "7", "arthall": "8", "sports": "95",
                    "reference": "1"}
        for kind, (section, key, filename, _) in KINDS.items():
            with self.subTest(kind=kind):
                keys = self.keys(kind)
                other = "gosi" if kind != "gosi" else "youth"
                bad = [bad_keys[kind]] + ([f"listing-{bad_keys[kind]}"] if kind in PAIRED else [])
                for review in (self.review(kind, bad, urls={k: "https://www.anseong.go.kr/" for k in bad}),
                               self.review(kind, ["portal"], urls={"portal": "https://www.anseong.go.kr/"}),
                               self.review(kind, keys, urls={keys[0]: _expected(self.private, kind, keys[0])[
                                   "official_url"] + "&x=1"}),
                               self.review(kind, keys, archive_kind=other), self.review(kind, keys, archive_kind="board")):
                    with self.assertRaises(ValueError):
                        prepare(review, f"bad-{self.count}", self.private)
                raw = self.private / section / "run" / filename
                original = raw.read_bytes()
                raw.write_bytes(original + b" ")
                try:
                    with self.assertRaises(ValueError):
                        prepare(self.review(kind, keys), f"bad-{self.count}", self.private)
                finally:
                    raw.write_bytes(original)
                os.chmod(raw, 0o600)
                self.assertFalse((self.private / "collection-d03").exists())

    def test_listing_only_text_requires_detail_with_its_listing(self):
        for kind, other in (("program", "7"), ("youth", "8")):
            with self.subTest(kind=kind):
                for keys in (["9"], ["listing-9"], ["9", f"listing-{other}"], ["listing-9", f"listing-{other}", "9"]):
                    with self.subTest(keys=keys), self.assertRaisesRegex(ValueError, "함께|파싱"):
                        prepare(self.review(kind, keys), f"pair-{self.count}", self.private)
                # 같은 목록 페이지를 두 상세의 목록 원본으로 함께 등록할 수 있다.
                prepare(self.review(kind, ["9", "listing-9", other, f"listing-{other}"]), f"pair-{kind}", self.private)
                documents = self.prepared(f"pair-{kind}")
                self.assertEqual(documents[1]["raw_sha256"], documents[3]["raw_sha256"])
        # 청년정책 목록 원본이 바뀌면 신청기간 근거를 확인할 수 없어 거부한다.
        listing = self.private / youth_batch.YOUTH_SECTION / "run" / "list-1.html"
        original = listing.read_bytes()
        listing.write_bytes(original + b" ")
        try:
            with self.assertRaises(ValueError):
                prepare(self.review("youth", ["9", "listing-9"]), f"pair-{self.count}", self.private)
        finally:
            listing.write_bytes(original)

    def raw_review(self, kind, name, assets, url):
        """수집 이름·원본 키·원문 주소를 직접 정한 검토 JSON(같은 원본 키를 여러 문서에 쓸 수 있다)."""
        self.count += 1
        documents = [{
            "asset": key, "official_url": url, "document_id": f"40000000-0000-4000-8000-{self.count:06d}{index:06d}",
            "document_version_id": f"50000000-0000-4000-8000-{self.count:06d}{index:06d}", "version_no": 1,
            "publisher": "안성시", "title": "사람이 검토한 합성 제목", "published_date": None, "official_number": None,
            "collected_at": None, "cleaned_text": "사람이 검토한 합성 본문", "redaction_log": [],
        } for index, key in enumerate(assets)]
        path = self.private / f"review-{self.count}.json"
        path.write_text(json.dumps({"archive_kind": kind, "archive_name": name, "data_kind": "synthetic",
                                    "documents": documents}, ensure_ascii=False))
        return path

    def test_garbage_schedule_pages_are_reference_inputs(self):
        garbage = test_reference_garbage
        with (patch.object(reference_tables, "sleep"),
              patch.object(reference_tables, "fetch_garbage_robots", return_value=garbage.MAINTENANCE),
              patch.object(reference_tables, "fetch_garbage_page", side_effect=lambda number: garbage.page(number).encode())):
            reference_tables.capture_reference("garbage-schedule", "garbage", self.private / reference_tables.REFERENCE_SECTION)
        url = reference_tables.GARBAGE_URL
        self.assertEqual(prepare(self.raw_review("reference", "garbage", ["1", "3"], url), "garbage-ok", self.private)
                         ["documents"], 2)
        documents = self.prepared("garbage-ok")
        capture = json.loads((self.private / reference_tables.REFERENCE_SECTION / "garbage" / "capture.json").read_bytes())
        for document, entry in zip(documents, (capture["pages"][0], capture["pages"][2])):
            self.assertEqual((document["raw_asset_path"], document["raw_sha256"], document["collection_method"],
                              document["official_url"], document["collected_at"]),
                             (f"{reference_tables.REFERENCE_SECTION}/garbage/{entry['file']}", entry["sha256"],
                              "official-web-garbage-schedule", url, entry["fetched_at"].replace("+00:00", "Z")))
        # 쪽은 모두 같은 주소라 주소 중복 대조에서 빠진다. 같은 쪽을 새 문서 ID로 다시 준비할 수 있다(쪽은 해시로 구분).
        prepare(self.raw_review("reference", "garbage", ["1"], url), "garbage-again", self.private)
        listing = self.private / reference_tables.REFERENCE_SECTION / "garbage" / "list-2.html"
        original = listing.read_bytes()
        for review in (self.raw_review("reference", "garbage", ["library-hours"], url),
                       self.raw_review("reference", "garbage", ["4"], url),
                       self.raw_review("reference", "garbage", ["1", "1"], url),
                       self.raw_review("reference", "garbage", ["1"], url + "&x=1")):
            with self.subTest(review=review.name), self.assertRaises(ValueError):
                prepare(review, f"garbage-bad-{self.count}", self.private)
        listing.write_bytes(original + b" ")
        try:
            with self.assertRaises(ValueError):
                prepare(self.raw_review("reference", "garbage", ["2"], url), "garbage-tampered", self.private)
        finally:
            listing.write_bytes(original)
        # 파싱에 실패한 쪽은 원본이 남아 있어도 고를 수 없다(2쪽의 최근 등록일이 1쪽과 달라 수집이 그 쪽에서 멈춤).
        changed = {1: garbage.page(1), 2: garbage.page(2, registered="2026-11-03")}
        with (patch.object(reference_tables, "sleep"),
              patch.object(reference_tables, "fetch_garbage_robots", return_value=garbage.MAINTENANCE),
              patch.object(reference_tables, "fetch_garbage_page", side_effect=lambda number: changed[number].encode())):
            reference_tables.capture_reference("garbage-schedule", "changed", self.private / reference_tables.REFERENCE_SECTION)
        self.assertTrue((self.private / reference_tables.REFERENCE_SECTION / "changed" / "list-2.html").exists())
        with self.assertRaisesRegex(ValueError, "파싱이 완료된"):
            prepare(self.raw_review("reference", "changed", ["2"], url), "garbage-unparsed", self.private)
        prepare(self.raw_review("reference", "changed", ["1"], url), "garbage-parsed-page", self.private)

    def test_road_closure_pages_are_api_inputs(self):
        closures = test_road_closures
        root = self.private / road_closures.CLOSURE_SECTION
        responses = [closures.page([closures.item(), closures.item(limtPlanSeq="2")]), closures.page([], total=0)]
        with patch.object(road_closures, "sleep"), patch.object(road_closures, "fetch_page", side_effect=responses):
            road_closures.collect_road_closures("0010", "closures", root, closures.KEY, closures.DATES)
            road_closures.collect_road_closures("0010", "empty", root, closures.KEY, closures.DATES)
        record = json.loads((root / "closures" / "closures.json").read_bytes())
        url = record["responses"][0]["source_url"]
        # 한 응답 쪽에 안성 구간이 여러 건이면 그 쪽이 여러 문서의 원본이 된다.
        self.assertEqual(prepare(self.raw_review("road_closures", "closures", ["1", "1"], url), "closures-ok",
                                 self.private)["documents"], 2)
        documents = self.prepared("closures-ok")
        self.assertEqual({(d["raw_asset_path"], d["collection_method"], d["official_url"]) for d in documents},
                         {(f"{road_closures.CLOSURE_SECTION}/closures/page-1.json", "ex-openapi-road-closures", url)})
        # API 응답 쪽은 주소 중복 대조 대상이 아니라 다른 준비에서 같은 쪽을 다시 써도 된다(포털·파일데이터 API와 같다).
        prepare(self.raw_review("road_closures", "closures", ["1"], url), "closures-again", self.private)
        prepared = (self.private / "collection-d03" / "closures-ok" / "source-import.json").read_text(encoding="utf-8")
        self.assertNotIn(closures.KEY, prepared)
        self.assertNotIn(closures.ENCODED_KEY, prepared)
        # 0건이라 완료되지 않은 묶음, 없는 쪽, 다른 주소는 거부한다.
        for review in (self.raw_review("road_closures", "empty", ["1"], url),
                       self.raw_review("road_closures", "closures", ["2"], url),
                       self.raw_review("road_closures", "closures", ["1"], url + "&x=1")):
            with self.subTest(review=review.name), self.assertRaises(ValueError):
                prepare(review, f"closures-bad-{self.count}", self.private)

    def test_tcs_anseong_rows_are_csv_line_inputs(self):
        works = test_tcs_works
        unclosed = ",".join(works.row(4)[:12]) + ',"합성건설'
        raw = (works.csv_bytes(tcs_works.HEADER, works.row(1, road="경기도 안성시 합성로")[:12], works.row(2),
                               works.row(3, police="안성")) + unclosed.encode() + b"\r\n")
        source = self.private / "operator.csv"
        source.write_bytes(raw)
        root = self.private / tcs_works.TCS_SECTION
        self.assertEqual(tcs_works.import_tcs(source, "works", root)["status"], "partial")
        source.write_bytes(b"\xff\xfe\x80")
        self.assertEqual(tcs_works.import_tcs(source, "broken", root)["status"], "failed")
        receipt = json.loads((root / "works" / "tcs.json").read_bytes())
        url = tcs_works.REFERENCE_URL
        # 안성 선택 행의 CSV 줄 번호(2·4)가 원본 키다. 깨진 줄이 있어 `partial`인 묶음도 받는다.
        self.assertEqual(prepare(self.raw_review("tcs", "works", ["4", "2"], url), "tcs-ok", self.private)["documents"], 2)
        self.assertEqual({(d["raw_asset_path"], d["raw_sha256"], d["collection_method"], d["official_url"], d["collected_at"])
                          for d in self.prepared("tcs-ok")},
                         {(f"{tcs_works.TCS_SECTION}/works/source.csv", hashlib.sha256(raw).hexdigest(), "utic-tcs-csv", url,
                           receipt["imported_at"].replace("+00:00", "Z"))})
        # 모든 행이 같은 주소라 주소 대신 공사 일련번호(seq)로 대조한다. 다른 날 받은 CSV에서 같은 공사가 다른 줄에 있어도
        # 다른 문서 ID로는 준비할 수 없고, 기존 문서 ID의 새 버전으로는 준비한다.
        later = works.csv_bytes(tcs_works.HEADER, works.row(9, road="경기도 안성시 합성로 2"), works.row(1, road="경기도 안성시 합성로"))
        source.write_bytes(later)
        self.assertEqual(tcs_works.import_tcs(source, "later", root)["status"], "complete")
        first = self.prepared("tcs-ok")[1]["document_id"]
        with self.assertRaisesRegex(ValueError, "9999-2026-000001가 D03 준비본 tcs-ok에 다른 문서 ID"):
            prepare(self.raw_review("tcs", "later", ["3"], url), "tcs-again", self.private)
        again = self.raw_review("tcs", "later", ["3", "2"], url)
        documents = json.loads(again.read_text(encoding="utf-8"))
        documents["documents"][0].update(document_id=first, version_no=2)
        again.write_text(json.dumps(documents, ensure_ascii=False))
        self.assertEqual(prepare(again, "tcs-version", self.private)["documents"], 2)
        # 안성이 아닌 줄·거부된 줄·같은 줄 두 번·다른 주소·실패 기록은 거부한다.
        for review in (self.raw_review("tcs", "works", ["3"], url), self.raw_review("tcs", "works", ["5"], url),
                       self.raw_review("tcs", "works", ["2", "2"], url), self.raw_review("tcs", "works", ["portal"], url),
                       self.raw_review("tcs", "works", ["2"], url + "?x=1"), self.raw_review("tcs", "broken", ["2"], url)):
            with self.subTest(review=review.name), self.assertRaises(ValueError):
                prepare(review, f"tcs-bad-{self.count}", self.private)
        # 한 입력에서 같은 seq를 여러 문서로 고르면 거부한다(파서가 CSV 안의 seq 중복을 막지만 그에 기대지 않는다).
        with (patch("processing.collection.d03_sources._tcs_seqs", return_value={"2": "s", "4": "s"}),
              self.assertRaisesRegex(ValueError, "같은 TCS 공사")):
            prepare(self.raw_review("tcs", "works", ["2", "4"], url), "tcs-same-seq", self.private)
        stored = root / "works" / "source.csv"
        stored.chmod(0o600)
        stored.write_bytes(raw.replace("안성시".encode(), "평택시".encode()))
        with self.assertRaisesRegex(ValueError, "해시"):
            prepare(self.raw_review("tcs", "works", ["2"], url), "tcs-tampered", self.private)
        # 기존 준비본의 TCS 묶음을 다시 확인할 수 없거나 검토 입력이 없으면 대조할 수 없어 거부한다.
        with self.assertRaisesRegex(ValueError, "tcs-ok의 TCS 묶음 works"):
            prepare(self.raw_review("tcs", "later", ["2"], url), "tcs-unchecked", self.private)
        stored.write_bytes(raw)
        (self.private / "collection-d03" / "tcs-version" / "review.json").unlink()
        with self.assertRaisesRegex(ValueError, "기존 D03 준비본을 확인할 수 없습니다"):
            prepare(self.raw_review("tcs", "works", ["4"], url), "tcs-no-review", self.private)

    def test_gits_incidents_are_regseq_inputs(self):
        gits = test_gits_incidents
        root = self.private / gits_incidents.GITS_SECTION
        responses = {"now": gits.incidents_xml(gits.item_xml(regSeq="900000000001", place1="안성대로"),
                                              gits.item_xml(regSeq="900000000002")),
                     "later": gits.incidents_xml(gits.item_xml(regSeq="900000000001", place1="안성대로"),
                                                gits.item_xml(regSeq="900000000003"), gits.item_xml(regSeq="900000000003"),
                                                gits.item_xml(regSeq="900000000004", x="127.1125", y="36.9921")),
                     "failed": gits.incidents_xml(code="6", message="등록되지 않은 키 입니다.")}
        for name, raw in responses.items():
            with patch.object(gits_incidents, "fetch_incidents", return_value=raw):
                gits_incidents.collect_incidents(name, root, gits.KEY)
        receipt = json.loads((root / "now" / "capture.json").read_bytes())
        url = gits_incidents.SOURCE_URL
        # 위치 문구에 안성이 없는 항목(900000000002)도 사람이 판단하도록 고를 수 있다.
        self.assertEqual(prepare(self.raw_review("gits", "now", ["900000000002", "900000000001"], url), "gits-ok",
                                 self.private)["documents"], 2)
        self.assertEqual({(d["raw_asset_path"], d["raw_sha256"], d["collection_method"], d["official_url"], d["collected_at"])
                          for d in self.prepared("gits-ok")},
                         {(f"{gits_incidents.GITS_SECTION}/now/incidents.xml", receipt["response"]["sha256"],
                           "gits-openapi-incidents", url, receipt["response"]["fetched_at"].replace("+00:00", "Z"))})
        prepared = (self.private / "collection-d03" / "gits-ok" / "source-import.json").read_text(encoding="utf-8")
        self.assertNotIn(gits.KEY, prepared)
        # 모든 항목이 같은 주소라 regSeq로 대조한다. 다음 응답의 같은 돌발은 다른 문서 ID로 준비할 수 없고 새 버전으로는 준비한다.
        with self.assertRaisesRegex(ValueError, "GITS 돌발 900000000001가 D03 준비본 gits-ok에 다른 문서 ID"):
            prepare(self.raw_review("gits", "later", ["900000000001"], url), "gits-again", self.private)
        again = self.raw_review("gits", "later", ["900000000001"], url)
        review = json.loads(again.read_text(encoding="utf-8"))
        review["documents"][0].update(document_id=self.prepared("gits-ok")[1]["document_id"], version_no=2)
        again.write_text(json.dumps(review, ensure_ascii=False))
        self.assertEqual(prepare(again, "gits-version", self.private)["documents"], 1)
        # 없는 번호·응답 안에서 반복된 번호·경계 밖 돌발(평택시청 좌표)·다른 주소·실패 기록은 거부한다.
        with self.assertRaisesRegex(ValueError, "법정경계 밖"):
            prepare(self.raw_review("gits", "later", ["900000000004"], url), "gits-outside", self.private)
        for review in (self.raw_review("gits", "now", ["900000000009"], url),
                       self.raw_review("gits", "later", ["900000000003"], url),
                       self.raw_review("gits", "now", ["900000000002"], url + "?x=1"),
                       self.raw_review("gits", "failed", ["900000000001"], url)):
            with self.subTest(review=review.name), self.assertRaises(ValueError):
                prepare(review, f"gits-bad-{self.count}", self.private)

    def test_event_api_pages_are_api_inputs(self):
        events = test_event_api
        root = self.private / event_api.EVENT_SECTION
        with patch.object(event_api, "sleep"), patch.object(event_api, "fetch_page", side_effect=[
                events.page(events.numbered(30, 20), total=23), events.page(events.numbered(10, 3), current=2, total=23)]):
            event_api.collect_events("events", root, events.KEY)
        with patch.object(event_api, "fetch_page", side_effect=[events.page(events.numbered(30, 20), total=40)]):
            event_api.collect_events("first", root, events.KEY, max_pages=1)
        with patch.object(event_api, "fetch_page", side_effect=[events.page([events.item(1)], extra=1)]):
            event_api.collect_events("broken", root, events.KEY)
        record = json.loads((root / "events" / "event_api.json").read_bytes())
        url = record["responses"][1]["source_url"]
        # 한 쪽에 행사가 여러 건이라 그 쪽이 여러 문서의 원본이 된다.
        self.assertEqual(prepare(self.raw_review("event_api", "events", ["2", "2"], url), "events-ok",
                                 self.private)["documents"], 2)
        self.assertEqual({(d["raw_asset_path"], d["collection_method"], d["official_url"], d["collected_at"])
                          for d in self.prepared("events-ok")},
                         {(f"{event_api.EVENT_SECTION}/events/page-2.json", "anseong-event-api", url,
                           record["responses"][1]["fetched_at"].replace("+00:00", "Z"))})
        prepared = (self.private / "collection-d03" / "events-ok" / "source-import.json").read_text(encoding="utf-8")
        self.assertNotIn(events.KEY, prepared)
        # 일부 쪽만 받은 묶음도 받는다. 없는 쪽·다른 주소·실패 기록은 거부한다.
        first = json.loads((root / "first" / "event_api.json").read_bytes())["responses"][0]["source_url"]
        self.assertEqual(prepare(self.raw_review("event_api", "first", ["1"], first), "events-partial",
                                 self.private)["documents"], 1)
        for review in (self.raw_review("event_api", "events", ["3"], url),
                       self.raw_review("event_api", "events", ["2"], url + "&x=1"),
                       self.raw_review("event_api", "broken", ["1"], url)):
            with self.subTest(review=review.name), self.assertRaises(ValueError):
                prepare(review, f"events-bad-{self.count}", self.private)

    def test_sports_robots_unavailable_record_is_accepted(self):
        private = self.private / "unavailable"
        private.mkdir(mode=0o700)
        _capture(private, "sports", robots_error=True)
        receipt = json.loads((private / sports_batch.SPORTS_SECTION / "run" / "batch.json").read_bytes())
        self.assertEqual(receipt["robots"]["status"], "unavailable")
        self.private = private
        self.assertEqual(prepare(self.review("sports", ["96"]), "sports", private)["documents"], 1)

    def test_same_item_needs_same_document_id_across_preparations(self):
        same = "40000000-0000-4000-8000-000000000001"
        for kind in KINDS:
            with self.subTest(kind=kind):
                prepare(self.review(kind, self.keys(kind)), f"first-{kind}", self.private)
                with self.assertRaisesRegex(ValueError, "다른 문서 ID"):
                    prepare(self.review(kind, self.keys(kind)), f"again-{kind}", self.private)
        # 같은 문서 ID의 새 버전은 받는다.
        prepare(self.review("gosi", ["2"], document_id=same), "gosi-v1", self.private)
        prepare(self.review("gosi", ["2"], document_id=same), "gosi-v2", self.private)


class ReadmeLayoutTest(unittest.TestCase):
    def test_welfare_paragraph_is_not_folded_into_new_kinds_list(self):
        # 빈 줄이 없으면 CommonMark가 복지 안내를 바로 위 목록 항목의 이어지는 줄로 합친다.
        text = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        self.assertIn("실제 확인: 그날 받은 7종 묶음", text)
        self.assertRegex(text, r"\n- 2026-11-29 실제 확인: [^\n]*\n\n지자체복지서비스 API 수집은 ")
        self.assertNotIn("\n\n\n", text)

    def test_status_dated_after_keyed_calls_does_not_claim_no_calls(self):
        # 2026-11-29에는 인증키 API 실제 호출이 있었으므로 그날 현황·새 행에 '호출 안 함'을 다시 적지 않는다.
        root = Path(__file__).resolve().parents[2]
        q02 = [l for l in (root / "backend/docs/citizen-open-items.md").read_text(encoding="utf-8").splitlines()
               if l.startswith("Q02") and "2026-11-29" in l]
        self.assertEqual(len(q02), 1)
        self.assertNotRegex(q02[0], r"호출하지 않았|승인은 결정되지 않았")
        row = next(l for l in (root / "processing/TASK.md").read_text(encoding="utf-8").splitlines()
                   if l.startswith("| ") and "`road_closures`" in l)
        self.assertNotIn("키 없이", row)
        anchor = row.split("README.md#", 1)[1].split(")", 1)[0]
        readme = (root / "processing/README.md").read_text(encoding="utf-8")
        slugs = {re.sub(r"[^\w\- ]", "", h.lstrip("#").strip().lower()).replace(" ", "-")
                 for h in readme.splitlines() if h.startswith("#")}
        self.assertIn(anchor, slugs)


if __name__ == "__main__":
    unittest.main()
