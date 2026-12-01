"""장소 원문 → 좌표·읍면동. 안성시 안의 결과만 채택하고, 못 찾거나 애매하면 좌표를 만들지 않는다.

판정 순서
1. 일반 표현(온라인·비대면·각 읍면동 등)은 조회하지 않고 unmatched.
2. 주소 검색: 결과 주소가 '경기 안성시'로 시작하는 첫 결과를 채택(address).
3. 키워드 검색(안성시청 중심 20km): 안성시 안 결과 중 이름이 질의와 겹치는 첫 결과를 채택(keyword).
   같은 이름의 다른 장소가 1km 넘게 떨어져 있으면 ambiguous. 안성시 밖 결과만 있으면 outside.
4. 좌표의 행정동(H) 코드·이름을 붙이고, 안성시가 아니면 outside.
호출 오류(쿼터·네트워크)는 error로 남겨 다음 실행에서 다시 조회한다.
"""
from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Callable

from processing.collection.gits_incidents import boundary_position

API = "https://dapi.kakao.com"
CITY_HALL = (127.2797, 37.0080)  # (경도, 위도) 안성시청
SCHEMA = "citizen-geocode-v1"
# 장소 원문은 보통 짧다. 이보다 긴 원문은 조회하지 않는다(정규식 탐색 시간을 입력 길이로 묶는다).
MAX_TEXT = 300
# 판정 규칙이 바뀌면 올린다. 이전 결과는 같은 규칙으로 만든 것만 다시 쓴다(provider에 함께 적는다).
PROVIDER = "kakao-local/rules-2026-12-02j"
# 반입기(GeocodeImportService) 한도. 파일 전체가 거부되지 않도록 내보내기 전에 같은 한도로 맞춘다.
MAX_ENTRIES, MAX_BYTES = 20_000, 8 * 1024 * 1024
GENERIC = re.compile(r"^(온라인|비대면|미정|추후\s*안내|추후\s*공지|별도\s*안내|각\s*.+|관내\s*.+|전\s*지역|안성시(\s*전체|\s*전역|\s*일원)?|해당\s*없음|"
                     r"줌|zoom|유튜브|youtube|카카오톡|전화|우편|이메일|홈페이지)$", re.IGNORECASE)

Fetch = Callable[[str, dict], dict]


def http_fetch(key: str) -> Fetch:
    def fetch(path: str, params: dict) -> dict:
        url = f"{API}{path}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(url, headers={"Authorization": f"KakaoAK {key}"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    return fetch


def utf16_len(text: str) -> int:
    """Java 반입기와 같은 길이(UTF-16 코드 단위)."""
    return len(text.encode("utf-16-le")) // 2


def importable(text: str) -> bool:
    """반입기가 받는 장소 원문인지: 공백만이 아니고, 줄바꿈 외 제어 문자가 없고, UTF-16 2,000단위 이하."""
    return bool(text.strip()) and utf16_len(text) <= 2000 and not any(
        (ord(c) < 32 or 127 <= ord(c) < 160) and c != "\n" for c in text)


def fit(text: str | None, limit: int = 255) -> str | None:
    """반입기 한도(UTF-16 255단위)에 맞게 자르고 제어 문자는 공백으로 바꾼다. 비면 None."""
    if not isinstance(text, str) or not text:
        return None
    text = "".join(" " if ord(c) < 32 or 127 <= ord(c) < 160 else c for c in text).strip()
    while text and utf16_len(text) > limit:
        text = text[:-1]
    return text or None


def in_anseong(address: str | None) -> bool:
    return bool(address) and re.match(r"^경기(도)?\s+안성시(\s|$)", address) is not None


def compact(text: str) -> str:
    return re.sub(r"[\s·,()\[\]{}<>「」『』\"'\-]", "", text)


ROOM = re.compile(r"\s*((지하\s*)?\d+\s*층|\d+\s*(호|강의실|회의실))(?![가-힣]).*$|\s+(다목적실|다목적홀|대회의실|회의실|소회의실|강의실|대강당|강당|"
                  r"소공연장|대공연장|세미나실|교육실|실습실|로비|입구|주차장|일원|일대)(\s|\(|$).*$")
# 다른 시군 이름(안성과 맞닿거나 경기도). 원문이 다른 시군을 가리키면 안성 좌표를 붙이지 않는다.
OTHER_CITY = re.compile(r"(수원|성남|의정부|안양|부천|광명|평택|동두천|안산|고양|과천|구리|남양주|오산|시흥|군포|의왕|하남|용인|파주|이천|김포|화성|"
                        r"광주|양주|포천|여주|천안|아산|청주|세종|서울)시|(연천|가평|양평|진천|음성)군")
# 위치 관계어가 있으면(시청 맞은편 등) 줄인 문구로 그 시설 좌표를 대신 쓰지 않는다.
RELATION = re.compile(r"맞은편|건너편|옆|인근|주변|근처|부근|앞|뒤|사이|일대")
# 주소에 붙은 시·군: 바로 뒤에 구·읍·면·동·리·로·길이 오는 '…시/…군'만 본다('신청시 안내'는 주소가 아니다).
# 반복 없는 고정 길이 수량자만 써서 긴 입력에서도 되돌아가기가 폭증하지 않는다.
_ADDRESS_CITY = re.compile(r"([가-힣]{2,4})(?:시|군)[\s:,·/]{0,3}(?=[가-힣0-9]{1,8}(?:구|읍|면|동|리|로|길)(?![가-힣]))")


_PROVINCE = re.compile(r"(경기|강원|충청남|충청북|충남|충북|전라남|전라북|전남|전북|경상남|경상북|경남|경북|제주)(특별자치)?도")


def address_cities(text: str) -> set[str]:
    # 도 이름을 먼저 떼어 '경기도안성시'를 '기도안성'시로 읽지 않게 한다.
    return {m.group(1) for m in _ADDRESS_CITY.finditer(_PROVINCE.sub(" ", text[:MAX_TEXT]))}


ROAD = re.compile(r"(?:(?:경기도?\s*)?안성시\s*)?(?:[가-힣]{1,4}(?:읍|면|동)\s*)?[가-힣0-9]+(?:로|길)\s*\d+(?:-\d+)?")


def variants(text: str) -> list[str]:
    """조회할 문구를 정확한 것부터 고른다: 글 속 도로명 주소 → 원문 → 층·호실·방 이름을 뗀 문구 → 괄호 안 → 괄호 밖 →
    쉼표·가운뎃점 앞 → 첫 낱말(4자 이상)."""
    found = []
    relational = RELATION.search(text) is not None
    def add(candidate):
        candidate = " ".join(candidate.split()).strip(" ,·()[]")
        if candidate and candidate not in found and len(candidate) <= 100:
            found.append(candidate)
    # 도로명 주소 바로 앞에 다른 시·군이 적혀 있으면 그 주소는 안성 주소로 바꾸지 않는다.
    # 시·군이 붙어 있지 않은 주소만 안성 공지의 주소로 보고 안성시를 붙인다.
    for match in ROAD.finditer(text):
        road = match.group(0)
        # 도로명 앞 30자 안(전주시 완산구 중앙로처럼 사이에 구가 있어도)에 다른 시·군 주소가 있으면 쓰지 않는다.
        nearby = address_cities(text[max(0, match.start() - 30):match.end()])
        if "안성" in road or not (nearby - {"안성"}):
            add(road if "안성" in road else f"경기도 안성시 {road}")
    outside = re.sub(r"\(.*?\)|\[.*?\]|<.*?>", " ", text)
    add(text)
    if relational:
        return found
    for candidate in (ROOM.sub("", text), *re.findall(r"\((.*?)\)", text), outside, ROOM.sub("", outside),
                      re.split(r"[,·/]", text)[0], re.sub(r"\s*(일원|일대|등|외\s*\d+\s*곳)$", "", text)):
        add(candidate)
    first = outside.split()[0] if outside.split() else ""
    if len(first) >= 4:
        add(first)
    return found


def distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lng1, lat1, lng2, lat2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6_371_000 * 2 * math.asin(math.sqrt(h))


def geocode(text: str, fetch: Fetch, now: Callable[[], str] | None = None) -> dict:
    now = now or (lambda: datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"))
    entry = {"location_text": text, "status": "unmatched", "latitude": None, "longitude": None, "region_code": None,
             "region_name": None, "matched_name": None, "matched_address": None, "query_kind": None, "geocoded_at": now()}
    if len(text) > MAX_TEXT or GENERIC.match(" ".join(text.split())):
        return entry
    # 다른 시·군의 주소가 적혔고 안성 주소가 없으면 조회하지 않는다(유사 검색이 같은 도로명의 안성 후보를 고르지 않게).
    # 알려진 다른 시군 이름만 있고 '안성'이 없는 원문도 같다. 시설명 속 '신청시'처럼 주소가 아닌 낱말로는 막지 않는다.
    cities = address_cities(text)
    if (cities - {"안성"} and "안성" not in cities) or (OTHER_CITY.search(text) and "안성" not in text):
        entry["status"] = "outside"
        return entry
    outside = False
    try:
        for query in variants(text):
            docs = fetch("/v2/local/search/address.json", {"query": query, "analyze_type": "similar", "size": 10}).get("documents", [])
            inside = [d for d in docs if in_anseong(d.get("address_name"))]
            outside |= bool(docs) and not inside
            # 유사 주소 결과는 원문의 번지·건물번호가 주소에 그대로 있는 것만 쓴다. 서로 다른 곳이 여럿이면 정하지 않는다.
            same = [d for d in inside if address_match(query, d)]
            if same:
                first = (float(same[0]["x"]), float(same[0]["y"]))
                if any(distance_m(first, (float(d["x"]), float(d["y"]))) > 50 for d in same[1:]):
                    entry["status"] = "ambiguous"
                    return entry
                return locate(entry, same[0], "address", None, full_address(same[0]), fetch)
            docs = fetch("/v2/local/search/keyword.json", {"query": query, "x": CITY_HALL[0], "y": CITY_HALL[1],
                                                           "radius": 20000, "size": 15, "sort": "accuracy"}).get("documents", [])
            inside = [d for d in docs if in_anseong(d.get("address_name"))]
            outside |= bool(docs) and not inside
            q = compact(query)
            names = lambda d: compact(d["place_name"]) if isinstance(d.get("place_name"), str) else ""  # noqa: E731
            named = [d for d in inside if len(q) >= 2 and names(d) and (q in names(d) or names(d) in q)]
            # 이름이 질의와 같거나, 구체적인 질의(4자 이상, 일반 시설어로 끝나지 않음)에 이름이 하나로 좁혀질 때만 쓴다.
            # '복지센터'·'도서관'처럼 시설 종류만 적힌 질의는 이름이 정확히 같을 때만 쓴다.
            generic = re.fullmatch(r"(행정|주민|노인|청소년|복지|문화|체육|평생학습|가족|작은)?"
                                   r"(센터|회관|도서관|학교|복지관|체육관|공원|사무소|복지센터|주민센터|행정복지센터|경로당)", q) is not None
            # 이름이 달라도 모두 첫 후보에서 500m 안(같은 캠퍼스·건물군)이면 하나의 장소로 본다.
            clustered = named and all(distance_m((float(named[0]["x"]), float(named[0]["y"])), (float(d["x"]), float(d["y"]))) <= 500
                                      for d in named[1:])
            if named and not (names(named[0]) == q or len(q) >= 4 and not generic and (len({names(d) for d in named}) == 1 or clustered)):
                named = []
            if named:
                top = named[0]
                point = (float(top["x"]), float(top["y"]))
                same = [d for d in named[1:] if compact(d["place_name"]) == compact(top["place_name"])]
                if any(distance_m(point, (float(d["x"]), float(d["y"]))) > 1000 for d in same):
                    entry["status"] = "ambiguous"
                    return entry
                return locate(entry, top, "keyword", top.get("place_name"), top.get("road_address_name") or top.get("address_name"), fetch)
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
        entry["status"] = "error"
        return entry
    if outside:
        entry["status"] = "outside"
    return entry


def address_match(query: str, doc: dict) -> bool:
    numbers = re.findall(r"\d+(?:-\d+)?", query)
    if not numbers:
        return False
    road = doc.get("road_address") if isinstance(doc.get("road_address"), dict) else {}
    # 시·읍면동 접두어가 붙어 쓰인 경우('안성시발화대길')를 위해 먼저 떼어 낸다.
    bare = re.sub(r"경기(도)?|안성시|[가-힣]{1,3}(읍|면)(?=[가-힣])", " ", query)
    pairs = re.findall(r"([가-힣0-9]+(?:로|길))\s*(\d+(?:-\d+)?)", bare)
    if pairs:
        # 도로명과 건물번호는 같은 도로명 주소 안에서 한 쌍으로 맞아야 한다(중앙로 21 ≠ 중앙로 31·지번 21).
        address = road.get("address_name") if isinstance(road.get("address_name"), str) else ""
        return all(re.search(rf"(?<![가-힣0-9]){re.escape(r)}\s*{re.escape(n)}(?![\d-])", address) for r, n in pairs)
    text = doc.get("address_name") if isinstance(doc.get("address_name"), str) else ""
    # 지번은 리·동 이름과 번지를 함께 맞춘다(같은 번지의 다른 리를 쓰지 않게).
    places = re.findall(r"[가-힣0-9]+(?:리|동)(?=\s*\d)", bare)
    if any(not re.search(rf"(?<![가-힣0-9]){re.escape(p)}(?![가-힣])", text) for p in places):
        return False
    return all(re.search(rf"(?<![\d-]){re.escape(n)}(?![\d-])", text) for n in numbers[:2])


def full_address(doc: dict) -> str | None:
    road = doc.get("road_address") if isinstance(doc.get("road_address"), dict) else {}
    return road.get("address_name") or doc.get("address_name")


def locate(entry: dict, doc: dict, kind: str, name: str | None, address: str | None, fetch: Fetch) -> dict:
    lng, lat = round(float(doc["x"]), 7), round(float(doc["y"]), 7)
    # 안성시 법정경계(GITS 판정과 같은 다각형) 밖이면 쓰지 않는다. 경계 가까이(near)는 아래 행정동 확인으로 가린다.
    if boundary_position(f"{lng:.7f}", f"{lat:.7f}") not in ("inside", "near"):
        entry["status"] = "outside"
        return entry
    regions = fetch("/v2/local/geo/coord2regioncode.json", {"x": lng, "y": lat}).get("documents", [])
    region = next((r for r in regions if r.get("region_type") == "H"), None)
    if (not isinstance(region, dict) or region.get("region_2depth_name") != "안성시" or not isinstance(region.get("region_3depth_name"), str)
            or not str(region.get("code", "")).startswith("41550")):
        entry["status"] = "outside"
        return entry
    entry.update(status="matched", latitude=lat, longitude=lng, region_code=str(region["code"]), region_name=region["region_3depth_name"],
                 matched_name=fit(name), matched_address=fit(address), query_kind=kind)
    return entry


def known_locations(notices: list[dict]) -> list[str]:
    """공개 공지의 locations(known) 문자열을 처음 나온 순서대로 중복 없이 모은다."""
    found: dict[str, None] = {}
    for notice in notices:
        field = notice.get("locations") or {}
        if field.get("knowledge") != "known":
            continue
        values = field.get("value")
        for value in values if isinstance(values, list) else [values]:
            if isinstance(value, str) and value.strip():
                found.setdefault(value, None)
    return list(found)


# 안성시 행정동(H) 이름 → 코드(카카오 행정구역 조회 결과, 2026-12-02). 반입기와 같은 대응표다.
DISTRICT_CODES = {"공도읍": "4155025000", "보개면": "4155031000", "금광면": "4155032000", "서운면": "4155033000", "미양면": "4155034000", "대덕면": "4155035000", "양성면": "4155036000", "원곡면": "4155038000", "일죽면": "4155039000", "죽산면": "4155040000", "삼죽면": "4155041000", "고삼면": "4155042000", "안성1동": "4155051000", "안성2동": "4155052000", "안성3동": "4155053000"}
DISTRICTS = ("공도읍", "보개면", "금광면", "서운면", "미양면", "대덕면", "양성면", "원곡면", "일죽면", "죽산면", "삼죽면", "고삼면",
             "안성1동", "안성2동", "안성3동")


def reusable(entry: dict) -> bool:
    """이전 결과를 다시 쓸 수 있는지. 채택 좌표는 지금 규칙(경계·읍면동)으로 다시 확인한다."""
    if not isinstance(entry, dict) or not isinstance(entry.get("location_text"), str) or entry.get("status") == "error":
        return False
    if entry.get("status") != "matched":
        return True
    try:
        position = boundary_position(f"{float(entry['longitude']):.7f}", f"{float(entry['latitude']):.7f}")
    except (TypeError, ValueError, KeyError):
        return False
    # 경계 가까이(near)는 바깥일 수 있어 행정동을 다시 조회하도록 재사용하지 않는다.
    return position == "inside" and entry.get("region_name") in DISTRICTS and str(entry.get("region_code", "")).startswith("41550")


def timestamp(value) -> str | None:
    """반입기가 읽는 UTC 시각(YYYY-MM-DDTHH:MM:SS[.f]Z)만 통과시킨다."""
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,9})?Z", value) is None:
        return None
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value


def serialize(document: dict) -> bytes:
    """파일에 쓰는 바이트 그대로(반입 한도 검사와 같은 직렬화)."""
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def conform(entry: dict) -> dict | None:
    """반입기와 같은 규칙으로 한 행을 맞춘다. 원문을 못 받으면 None, 채택 좌표가 규칙에 안 맞으면 미매칭으로 낮춘다."""
    if not isinstance(entry, dict):
        return None
    text = entry.get("location_text")
    if not isinstance(text, str) or not importable(text):
        return None
    status = entry.get("status") if entry.get("status") in ("matched", "unmatched", "outside", "ambiguous", "error") else "error"
    out = {"location_text": text, "status": status, "latitude": None, "longitude": None, "region_code": None, "region_name": None,
           "matched_name": fit(entry.get("matched_name")), "matched_address": fit(entry.get("matched_address")), "query_kind": None,
           "geocoded_at": timestamp(entry.get("geocoded_at"))}
    if status == "matched":
        lat, lng = entry.get("latitude"), entry.get("longitude")
        code, region, kind = str(entry.get("region_code") or ""), entry.get("region_name"), entry.get("query_kind")
        ok = (isinstance(lat, (int, float)) and isinstance(lng, (int, float)) and 36.85 <= lat <= 37.25 and 127.05 <= lng <= 127.65
              and round(lat, 7) == lat and round(lng, 7) == lng and isinstance(region, str) and DISTRICT_CODES.get(region) == code
              and kind in ("address", "keyword"))
        if ok:
            out.update(latitude=lat, longitude=lng, region_code=code, region_name=region, query_kind=kind)
        else:
            out.update(status="unmatched", matched_name=None, matched_address=None)
    if out["geocoded_at"] is None:
        return None
    return out


def build(notices: list[dict], fetch: Fetch, previous: dict | None = None, now: Callable[[], str] | None = None) -> dict:
    """이전 결과 중 지금 규칙을 통과하는 것은 다시 조회하지 않는다. 공개본에 없는 장소는 내보내지 않는다."""
    previous = previous if isinstance(previous, dict) else None  # 최상위가 객체가 아니면 이전 결과 없이 조회한다.
    same_rules = (previous or {}).get("provider") == PROVIDER
    rows = (previous or {}).get("entries", []) if isinstance(previous, dict) else []
    reuse = {e["location_text"]: e for e in (rows if isinstance(rows, list) else []) if same_rules and reusable(e)}
    # 반입기가 받지 않는 원문(UTF-16 2,000단위 초과·제어 문자·공백만)은 파일에서 뺀다. 한 행 때문에 파일 전체가
    # 거부되지 않게 하며, 공개 API에서는 좌표 없는 장소(미해결)로 셈한다.
    entries = []
    # 파일에 쓰는 압축 JSON 바이트를 행마다 누적해(행 크기 + 구분 쉼표) 한도에 닿으면 멈춘다.
    # 빠진 장소는 공개 API에서 미해결로 셈한다.
    size = len(serialize({"schema_version": SCHEMA, "provider": PROVIDER, "entries": []}))
    for text in known_locations(notices):
        if not importable(text) or len(entries) >= MAX_ENTRIES:
            continue
        # 재사용 행이 규칙에 안 맞으면(시각·형식 오류 등) 버리지 않고 다시 조회한다.
        row = conform(reuse[text]) if text in reuse else None
        row = row or conform(geocode(text, fetch, now))
        if row is None:
            continue
        added = len(serialize(row)) + (1 if entries else 0)
        if size + added > MAX_BYTES:
            break
        entries.append(row)
        size += added
    return {"schema_version": SCHEMA, "provider": PROVIDER, "entries": entries}
