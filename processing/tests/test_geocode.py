import unittest
import urllib.error

from processing.geocode.kakao import PROVIDER, build, geocode, known_locations, variants

NOW = lambda: "2026-12-02T00:00:00Z"  # noqa: E731
H = {"documents": [{"region_type": "H", "code": "4155051000", "region_2depth_name": "안성시", "region_3depth_name": "안성1동"}]}


def fake(table):
    """경로·질의별 고정 응답. 없는 질의는 빈 결과."""
    calls = []

    def fetch(path, params):
        calls.append((path, params.get("query")))
        if path.endswith("coord2regioncode.json"):
            return table.get(("region", params["x"]), H)
        return table.get((path.rsplit("/", 1)[-1], params["query"]), {"documents": []})
    fetch.calls = calls
    return fetch


class GeocodeTest(unittest.TestCase):
    def test_address_first_then_keyword_inside_anseong_only(self):
        fetch = fake({
            ("address.json", "경기도 안성시 발화대길 21"): {"documents": [{"address_name": "경기 안성시 현수동 1", "x": "127.2632", "y": "37.0049",
                                                                 "road_address": {"address_name": "경기 안성시 발화대길 21"}}]},
            ("address.json", "경기도 안성시 발화대길 2"): {"documents": [{"address_name": "경기 안성시 현수동 1", "x": "127.2632", "y": "37.0049",
                                                                "road_address": {"address_name": "경기 안성시 발화대길 21"}}]},
            ("keyword.json", "안성맞춤아트홀"): {"documents": [
                {"place_name": "안성맞춤아트홀", "address_name": "경기 안성시 현수동 1", "road_address_name": "경기 안성시 발화대길 21", "x": "127.2632", "y": "37.0049"}]},
        })
        address = geocode("경기도 안성시 발화대길 21", fetch, NOW)
        self.assertEqual((address["status"], address["query_kind"], address["region_name"]), ("matched", "address", "안성1동"))
        # 주소 결과는 이름 대신 주소만 남긴다. 번지가 다른 유사 결과(2 → 21)는 쓰지 않는다.
        self.assertIsNone(address["matched_name"])
        self.assertEqual(geocode("경기도 안성시 발화대길 2", fetch, NOW)["status"], "unmatched")
        keyword = geocode("안성맞춤아트홀 (소공연장)", fetch, NOW)
        self.assertEqual((keyword["status"], keyword["query_kind"], keyword["matched_name"]), ("matched", "keyword", "안성맞춤아트홀"))
        self.assertEqual((keyword["latitude"], keyword["longitude"]), (37.0049, 127.2632))

    def test_never_invents_points_for_generic_outside_unrelated_or_ambiguous_places(self):
        fetch = fake({
            ("keyword.json", "평택시청"): {"documents": [{"place_name": "평택시청", "address_name": "경기 평택시 비전동 1", "x": "127.11", "y": "36.99"}]},
            ("keyword.json", "센터"): {"documents": [{"place_name": "다른 가게", "address_name": "경기 안성시 공도읍 1", "x": "127.17", "y": "37.0"}]},
            ("keyword.json", "작은도서관"): {"documents": [
                {"place_name": "작은도서관", "address_name": "경기 안성시 공도읍 1", "x": "127.17", "y": "37.00"},
                {"place_name": "작은도서관", "address_name": "경기 안성시 죽산면 1", "x": "127.43", "y": "37.07"}]},
        })
        self.assertEqual(geocode("온라인", fetch, NOW)["status"], "unmatched")
        self.assertEqual(fetch.calls, [])  # 일반 표현은 조회하지 않는다
        self.assertEqual(geocode("각 읍면동 행정복지센터", fetch, NOW)["status"], "unmatched")
        self.assertEqual(geocode("평택시청", fetch, NOW)["status"], "outside")
        self.assertEqual(geocode("센터", fetch, NOW)["status"], "unmatched")  # 이름이 겹치지 않는 결과는 쓰지 않는다
        broad = fake({("keyword.json", "주민센터"): {"documents": [
            {"place_name": "공도읍 주민센터", "address_name": "경기 안성시 공도읍 1", "x": "127.17", "y": "37.0"},
            {"place_name": "죽산면 주민센터", "address_name": "경기 안성시 죽산면 1", "x": "127.43", "y": "37.07"},
            {"place_name": None, "address_name": "경기 안성시 죽산면 2", "x": "127.43", "y": "37.07"}]}})
        self.assertEqual(geocode("주민센터", broad, NOW)["status"], "unmatched")  # 다른 이름 후보가 여럿이면 정하지 않는다
        one = fake({("keyword.json", "복지센터"): {"documents": [
            {"place_name": "안성시 노인복지센터", "address_name": "경기 안성시 공도읍 1", "x": "127.17", "y": "37.0"}]},
            ("address.json", "경기도 안성시 중앙로 21"): {"documents": [{"address_name": "경기 안성시 현수동 1", "x": "127.2632", "y": "37.0049",
                                                                 "road_address": {"address_name": "경기 안성시 발화대길 21"}}]}})
        self.assertEqual(geocode("복지센터", one, NOW)["status"], "unmatched")  # 시설 종류만 적힌 질의는 정확히 같아야 한다
        self.assertEqual(geocode("경기도 안성시 중앙로 21", one, NOW)["status"], "unmatched")  # 도로명이 다르면 쓰지 않는다
        pair = fake({("address.json", "경기도 안성시 중앙로 21"): {"documents": [{"address_name": "경기 안성시 현수동 21", "x": "127.2632", "y": "37.0049",
                                                                       "road_address": {"address_name": "경기 안성시 중앙로 31"}}]}})
        self.assertEqual(geocode("경기도 안성시 중앙로 21", pair, NOW)["status"], "unmatched")  # 지번 21이어도 도로명 번호가 31이면 쓰지 않는다
        hall = fake({("keyword.json", "안성시청"): {"documents": [{"place_name": "안성시청", "address_name": "경기 안성시 봉산동 1", "x": "127.2797", "y": "37.0080"}]},
                     ("address.json", "경기도 안성시 중앙로 21"): {"documents": [{"address_name": "경기 안성시 봉산동 21", "x": "127.2797", "y": "37.0080",
                                                                          "road_address": {"address_name": "경기 안성시 새중앙로 21"}}]}})
        self.assertEqual(geocode("평택시 중앙로 21", hall, NOW)["status"], "outside")  # 다른 시군 주소를 안성 주소로 바꾸지 않는다
        self.assertNotIn("경기도 안성시 중앙로 21", variants("원주시 중앙로 21"))  # 목록 밖 시군도 안성 주소로 바꾸지 않는다
        self.assertNotIn("경기도 안성시 중앙로 21", variants("원주시, 중앙로 21"))  # 쉼표가 붙어도 시군을 알아본다
        self.assertNotIn("경기도 안성시 중앙로 21", variants("원주시: 중앙로 21"))  # 콜론이 붙어도 바로 앞 시군을 본다
        self.assertNotIn("경기도 안성시 중앙로 21", variants("전주시 완산구 중앙로 21"))  # 사이의 구를 건너뛰고 시를 본다
        self.assertIn("경기도 안성시 공도읍 공도5로 28", variants("공도읍 공도5로 28"))  # 시가 없는 안성 주소는 그대로 쓴다
        # 목록 밖 시군의 주소는 조회하지 않는다(같은 도로명의 안성 후보를 고르지 않게).
        self.assertEqual(geocode("전주시 완산구 중앙로 21", hall, NOW)["status"], "outside")
        # 도·시를 붙여 쓴 안성 주소는 다른 시로 보지 않는다.
        self.assertIn("경기도안성시 공도읍 공도5로 28", variants("경기도안성시 공도읍 공도5로 28"))
        self.assertNotEqual(geocode("경기도안성시 공도읍 공도5로 28", fake({}), NOW)["status"], "outside")
        self.assertEqual(geocode("가" * 400, fake({}), NOW)["status"], "unmatched")  # 너무 긴 원문은 조회하지 않는다
        long_notice = [{"locations": {"knowledge": "known", "value": ["가" * 2001, "온라인"]}}]
        self.assertEqual([e["location_text"] for e in build(long_notice, fake({}), None, NOW)["entries"]], ["온라인"])  # 반입 한도 초과 원문은 뺀다
        # 길이는 Java와 같이 UTF-16 단위로 센다: 한글 1,999자 + 😀(2단위) = 2,001 → 뺀다. 1,998자 + 😀 = 2,000 → 둔다.
        edge = [{"locations": {"knowledge": "known", "value": ["가" * 1999 + "😀", "가" * 1998 + "😀", "줄\t바꿈", "  "]}}]
        kept = [e["location_text"] for e in build(edge, fake({}), None, NOW)["entries"]]
        self.assertEqual(kept, ["가" * 1998 + "😀"])
        # 반입기 규칙에 안 맞는 채택 행(읍면동 이름 없음·코드 형식 오류)은 미매칭으로 낮추고, 같은 규칙 버전의 이전 행도 다시 맞춘다.
        bad_region = fake({("keyword.json", "안성맞춤아트홀"): {"documents": [
            {"place_name": "안성맞춤아트홀", "address_name": "경기 안성시 현수동 1", "x": "127.2632", "y": "37.0049"}]},
            ("region", 127.2632): {"documents": [{"region_type": "H", "code": "41550X", "region_2depth_name": "안성시", "region_3depth_name": None}]}})
        row = build([{"locations": {"knowledge": "known", "value": "안성맞춤아트홀"}}], bad_region, None, NOW)["entries"][0]
        # 행정동 이름이 없으면 조회 단계에서 안성 행정동이 아닌 것으로 보고 좌표를 만들지 않는다.
        self.assertEqual((row["status"], row["latitude"], row["region_code"]), ("outside", None, None))
        prior = {"provider": PROVIDER, "entries": [{"location_text": "온라인", "status": "unmatched", "latitude": None, "longitude": None,
                  "region_code": None, "region_name": None, "matched_name": "이름\x07", "matched_address": None, "query_kind": None,
                  "geocoded_at": "2026-12-02T00:00:00Z"}]}
        again = build([{"locations": {"knowledge": "known", "value": "온라인"}}], fake({}), prior, NOW)["entries"][0]
        self.assertEqual(again["matched_name"], "이름")
        # 형식이 틀린 이전 행(시각 오류·타입 오류)은 버리지 않고 다시 조회한다. 파일 크기는 쓰는 바이트로 잰다.
        broken = {"provider": PROVIDER, "entries": [{"location_text": "온라인", "status": "unmatched", "geocoded_at": "어제"},
                                                    {"location_text": 3}, "문자열 행", {"location_text": "공도", "matched_name": 5}]}
        rows = build([{"locations": {"knowledge": "known", "value": ["온라인", "공도"]}}], fake({}), broken, NOW)["entries"]
        # 행정동 이름이 문자열이 아닌 응답도 생성을 멈추지 않고 그 행만 채택하지 않는다.
        odd = fake({("keyword.json", "안성맞춤아트홀"): {"documents": [
            {"place_name": "안성맞춤아트홀", "address_name": "경기 안성시 현수동 1", "x": "127.2632", "y": "37.0049"}]},
            ("region", 127.2632): {"documents": [{"region_type": "H", "code": "4155051000", "region_2depth_name": "안성시", "region_3depth_name": ["안성1동"]}]}})
        self.assertEqual(build([{"locations": {"knowledge": "known", "value": "안성맞춤아트홀"}}], odd, None, NOW)["entries"][0]["status"], "outside")
        for bad_top in (["x"], "문자열", 3):  # 최상위가 객체가 아닌 이전 파일도 생성을 멈추지 않는다
            self.assertEqual(len(build([{"locations": {"knowledge": "known", "value": "온라인"}}], fake({}), bad_top, NOW)["entries"]), 1)
        self.assertEqual([(r["location_text"], r["geocoded_at"]) for r in rows], [("온라인", NOW()), ("공도", NOW())])
        from processing.geocode import kakao
        old = kakao.MAX_BYTES
        try:
            kakao.MAX_BYTES = 450
            small = build([{"locations": {"knowledge": "known", "value": ["온라인", "비대면", "미정"]}}], fake({}), None, NOW)
            self.assertLessEqual(len(kakao.serialize(small)), 450)
            self.assertGreater(len(small["entries"]), 0)
        finally:
            kakao.MAX_BYTES = old
        # 긴 입력에서도 빨리 끝난다(되돌아가기 폭증 없음).
        import time
        started = time.monotonic()
        variants("가" * 5000 + "시" + " 가구" * 2000 + " 중앙로 21")
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertNotIn("경기도 안성시 중앙로 21", variants("원주시 중앙로 21(안성시 교류)"))  # 괄호 속 '안성'이 있어도 주소의 시군을 따른다
        # 시설명 뒤 '신청시' 같은 낱말은 다른 시군이 아니다. 조회를 막지 않는다.
        library = fake({("keyword.json", "공도도서관"): {"documents": [
            {"place_name": "공도도서관", "address_name": "경기 안성시 공도읍 1", "x": "127.17", "y": "37.0"}]}})
        self.assertEqual(geocode("공도도서관(신청시 안내)", library, NOW)["status"], "matched")
        self.assertEqual(geocode("안성시청 맞은편 야외광장", hall, NOW)["status"], "unmatched")  # 위치 관계어가 있으면 시설 좌표로 대신하지 않는다
        self.assertEqual(geocode("경기도 안성시 중앙로 21", hall, NOW)["status"], "unmatched")  # '새중앙로'는 '중앙로'가 아니다
        # 다른 규칙으로 만든 이전 결과는 다시 쓰지 않는다.
        self.assertEqual(build([{"locations": {"knowledge": "known", "value": "온라인"}}], pair,
                               {"provider": "kakao-local", "entries": [{"location_text": "온라인", "status": "matched"}]}, NOW)["entries"][0]["status"], "unmatched")
        attached = fake({("address.json", "안성시발화대길 21"): {"documents": [{"address_name": "경기 안성시 현수동 1", "x": "127.2632", "y": "37.0049",
                                                                       "road_address": {"address_name": "경기 안성시 발화대길 21"}}]},
                         ("keyword.json", "가상누리복지센터"): {"documents": [
                             {"place_name": "가상누리복지센터 본관", "address_name": "경기 안성시 공도읍 1", "x": "127.2632", "y": "37.0049"}]}})
        self.assertEqual(geocode("안성시발화대길 21", attached, NOW)["status"], "matched")  # 붙여 쓴 시 이름은 떼고 대조한다
        self.assertEqual(geocode("가상누리복지센터", attached, NOW)["status"], "matched")  # 고유한 이름의 시설은 하나로 좁혀지면 쓴다
        # 이전 결과라도 지금 규칙(경계·읍면동)을 통과하지 않으면 다시 조회한다.
        stale = {"entries": [{"location_text": "안성맞춤아트홀", "status": "matched", "latitude": 36.99, "longitude": 127.11,
                              "region_code": "4155025000", "region_name": "평택", "query_kind": "keyword"}]}
        notices = [{"locations": {"knowledge": "known", "value": "안성맞춤아트홀"}}]
        again = fake({("keyword.json", "안성맞춤아트홀"): {"documents": [
            {"place_name": "안성맞춤아트홀", "address_name": "경기 안성시 현수동 1", "x": "127.2632", "y": "37.0049"}]}})
        self.assertEqual(build(notices, again, stale, NOW)["entries"][0]["region_name"], "안성1동")
        ambiguous = geocode("작은도서관", fetch, NOW)
        self.assertEqual(ambiguous["status"], "ambiguous")
        self.assertIsNone(ambiguous["latitude"])

    def test_region_outside_anseong_is_rejected_and_errors_are_retried(self):
        doc = {"documents": [{"place_name": "경계 장소", "address_name": "경기 안성시 원곡면 1", "x": "127.10", "y": "37.05"}]}
        fetch = fake({("keyword.json", "경계 장소"): doc,
                      ("region", 127.1): {"documents": [{"region_type": "H", "code": "4122000000", "region_2depth_name": "평택시", "region_3depth_name": "x"}]}})
        self.assertEqual(geocode("경계 장소", fetch, NOW)["status"], "outside")

        def broken(path, params):
            raise urllib.error.URLError("quota")
        failed = geocode("안성맞춤아트홀", broken, NOW)
        self.assertEqual(failed["status"], "error")
        notices = [{"locations": {"knowledge": "known", "value": ["안성맞춤아트홀", "온라인"]}},
                   {"locations": {"knowledge": "not_stated", "value": None}},
                   {"locations": {"knowledge": "known", "value": "안성맞춤아트홀"}}]
        self.assertEqual(known_locations(notices), ["안성맞춤아트홀", "온라인"])
        previous = {"provider": PROVIDER, "entries": [failed, {**failed, "location_text": "온라인", "status": "unmatched"}]}
        ok = fake({("keyword.json", "안성맞춤아트홀"): {"documents": [
            {"place_name": "안성맞춤아트홀", "address_name": "경기 안성시 현수동 1", "x": "127.2632", "y": "37.0049"}]}})
        result = build(notices, ok, previous, NOW)
        # error만 다시 조회하고, 끝난 결과는 재사용한다.
        self.assertEqual([e["status"] for e in result["entries"]], ["matched", "unmatched"])
        self.assertEqual(result["schema_version"], "citizen-geocode-v1")

    def test_variants_strip_parentheses_and_trailing_area_words(self):
        self.assertIn("공도읍 승두리 820", variants("공도읍 승두리 820 일원"))
        self.assertIn("안성맞춤아트홀", variants("안성맞춤아트홀(소공연장)"))
        # 글 속 도로명 주소를 먼저, 층·방 이름을 뗀 시설명을 그다음으로 조회한다.
        self.assertEqual(variants("안성시여성비전센터(발화대길 25) 2층 직업교육훈련실")[0], "경기도 안성시 발화대길 25")
        self.assertIn("안성시 평생학습관", variants("안성시 평생학습관 다목적실"))
        self.assertIn("공도도서관", variants("공도도서관 3층 다목적홀"))
        self.assertEqual(variants("고삼면행정복지센터 회의실(2층) 안성시 고삼면 고삼호수로 21")[0], "안성시 고삼면 고삼호수로 21")

    def test_tables_and_sizes_match_the_java_importer(self):
        import re as regex
        from pathlib import Path
        from processing.geocode import kakao
        # Java 반입기와 Python 생성기의 행정동 대응표가 같아야 한다.
        java = Path(__file__).resolve().parents[2] / "backend/src/main/java/kr/ac/myai/backend/service/CitizenNoticeService.java"
        pairs = dict(regex.findall(r'Map\.entry\("([^"]+)", "(\d{10})"\)', java.read_text(encoding="utf-8")))
        self.assertEqual(pairs, kakao.DISTRICT_CODES)
        self.assertEqual(set(kakao.DISTRICTS), set(pairs))
        # 누적한 크기가 실제로 쓰는 바이트와 같아야 한다.
        result = build([{"locations": {"knowledge": "known", "value": ["온라인", "비대면", "가나다 😀"]}}], fake({}), None, NOW)
        size = len(kakao.serialize({"schema_version": kakao.SCHEMA, "provider": kakao.PROVIDER, "entries": []}))
        size += sum(len(kakao.serialize(e)) for e in result["entries"]) + max(0, len(result["entries"]) - 1)
        self.assertEqual(size, len(kakao.serialize(result)))


if __name__ == "__main__":
    unittest.main()
