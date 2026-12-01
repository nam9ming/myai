"""경기도교통정보센터 돌발정보 Open API(getIncidentInfo) 응답을 비공개 묶음으로 보관하고 다시 검증한다.

요소 이름은 2026-12-01 첫 실제 응답(명세 표와 같은 대소문자 이름)을 따른다. 그와 다른 구조는 추정해 고치지 않고
형식 변경으로 거부한다.
"""

import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlencode
from xml.etree import ElementTree

from .batch import save_web
from .capture import (
    CAPTURE_ROOT, bundle_directory, capture_timestamp, open_archive, read_capture_file, read_receipt,
    validate_name, write_receipt,
)
from .cli import CollectionArguments
from .official_web import _fetch
from .welfare_api import reject_key_echo

HOST = "openapigits.gg.go.kr"
PATH = "/api/rest/getIncidentInfo"
SOURCE_URL = f"https://{HOST}{PATH}"
MANUAL_URL = f"https://{HOST}/api/jsp/manual_getIncidentInfo.jsp?m1=2&m2=6"
TERMS_URL = f"https://{HOST}/api/jsp/apiKey_requestInfo.jsp"
GITS_SECTION = "collection-gits"
GITS_ROOT = CAPTURE_ROOT.with_name(GITS_SECTION)
SCHEMA = "citizen-gits-incident-snapshot-v1"
RECORD_SCHEMA = "citizen-gits-incident-v2"
PARSER_VERSION = "gits-incident-parser-v4"
SERVICE_KEY_ENV = "GITS_SERVICE_KEY"
RESPONSE_MAX_BYTES = 4 * 1024 * 1024
RAW_FILE = "incidents.xml"
PARSED_FILE = "incidents.json"
RECEIPT_FILE = "capture.json"
LABEL = "GITS 돌발 API"
# 응답코드 상세목록의 0(정상적으로 처리되었습니다)과 4(결과가 존재하지 않습니다)만 정상 응답으로 본다.
OK_CODE, EMPTY_CODE = "0", "4"
ENVELOPE = ("comMsgHeader", "msgHeader", "msgBody")
HEADER_FIELDS = ("headerCd", "headerMsg", "itemCount")
ITEM = "itemList"
# 2026-12-01 첫 실제 응답의 요소 이름(명세 표와 같음). 명세의 소문자 예시 이미지는 브라우저가 다시 쓴 화면으로 보인다.
ITEM_FIELDS = ("routeId", "linkId", "spotId", "regSeq", "confirmDate", "startDate", "estEndDate", "endDate",
               "restrictType", "inciDesc", "inciPlace1", "inciPlace2", "coord_x", "coord_y")
# 명세의 돌발 지점1(도로명)·지점2(방향, 구간). '안성방향'·'안성 방면'과 '(안성·평택방향)'처럼
# 방향으로 끝나는 괄호 안의 '안성'은 진행 방향이라 위치로 보지 않는다.
PLACE_FIELDS = ("inciPlace1", "inciPlace2")
_LOWER_FIELDS = {name.lower() for name in ITEM_FIELDS}
_ANSEONG = re.compile(r"안성(?!\s*(?:방향|방면)|[^()]*(?:방향|방면)\s*\))")
# 안성시 법정경계 다각형(웹 메르카토르). 출처·원본 해시는 파일에 있다.
_BOUNDARY = json.loads(Path(__file__).with_name("anseong_boundary.json").read_text(encoding="utf-8"))
_RINGS = [[tuple(point) for point in ring] for ring in _BOUNDARY["rings"]]
# 경계 자료와 발생 좌표의 오차로 판정이 뒤집힐 수 있는 거리. 이 안쪽은 사람이 본다.
BOUNDARY_MARGIN_METERS = 50
# 실제 응답의 좌표 형식(예: 127.04216, 37.27615453733876). 명세는 경도·위도라고만 적어 좌표계는 WGS84로 본다.
_COORDINATE = re.compile(r"[0-9]{2,3}\.[0-9]{1,16}", re.ASCII)
NO_COORDINATE = "위치 문구에 '안성'이 없고 발생 좌표가 없거나 형식이 달라 안성시 경계로 판정하지 않습니다."
NEAR_BOUNDARY = f"발생 좌표가 안성시 경계에서 {BOUNDARY_MARGIN_METERS}m 안이라 경계 자료 오차로 판정이 바뀔 수 있습니다."
TEXT_CONFLICT = "위치 문구에는 '안성'이 있지만 발생 좌표는 안성시 경계 밖입니다."
# 키 형식은 명세에 없다. 요청 주소에 그대로 넣을 수 있는 ASCII만 받는다.
_KEY = re.compile(r"[A-Za-z0-9_+/=-]{8,256}", re.ASCII)
_DECLARED_ENCODING = re.compile(r"\s*<\?xml\b[^>]*?\bencoding\s*=\s*[\"']([^\"']*)[\"']")


def validate_service_key(service_key: str) -> str:
    if not isinstance(service_key, str) or _KEY.fullmatch(service_key) is None:
        raise ValueError("GITS 인증 키 형식이 올바르지 않습니다.")
    return service_key


def fetch_incidents(service_key: str) -> bytes:
    """도로·링크 ID 없이 경기도 전체 돌발정보를 한 번 요청한다. 키가 되돌아온 응답은 저장 전에 거부한다."""
    service_key = validate_service_key(service_key)
    raw = _fetch("GET", f"{PATH}?{urlencode({'serviceKey': service_key})}", None, RESPONSE_MAX_BYTES,
                 host=HOST, source=LABEL)
    reject_key_echo(raw, service_key, source=LABEL, error=ValueError)
    return raw


def _label(value: str) -> str:
    """오류 문구에 넣을 응답 값. 제어 문자를 지우고 길이를 줄인다."""
    return re.sub(r"[\x00-\x1f\x7f]", " ", value)[:120]


def _document(raw: bytes) -> ElementTree.Element:
    """복지 API 파서와 같이 UTF-8만 받고 DTD 선언을 파싱 전에 거부해 엔터티 확장을 막는다."""
    if not isinstance(raw, bytes) or len(raw) > RESPONSE_MAX_BYTES:
        raise ValueError(f"{LABEL} 응답이 허용 크기를 초과했습니다.")
    try:
        text = raw.removeprefix(b"\xef\xbb\xbf").decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{LABEL} 응답은 UTF-8 XML이어야 합니다.") from None
    if "\x00" in text:
        raise ValueError(f"{LABEL} 응답에 NUL 문자가 있습니다.")
    if re.search(r"<!(?!--|\[CDATA\[)", text):
        raise ValueError(f"{LABEL} 응답에 DOCTYPE·ENTITY 같은 선언이 있어 읽지 않습니다.")
    declared = _DECLARED_ENCODING.match(text)
    if declared and declared[1].lower() not in ("utf-8", "utf8"):
        raise ValueError(f"{LABEL} 응답의 XML 선언 인코딩이 UTF-8이 아닙니다.")
    try:
        return ElementTree.fromstring(text)
    except ElementTree.ParseError:
        raise ValueError(f"{LABEL} 응답의 XML 형식이 올바르지 않습니다.") from None


def _children(element: ElementTree.Element, allowed: tuple[str, ...], *, repeat: str | None = None) -> dict:
    """실제 응답에 있는 하위 요소만 받는다. `repeat` 외의 요소가 반복되거나 하위 요소 밖에 글자가 있으면 거부한다."""
    if (element.text or "").strip() or any((child.tail or "").strip() for child in element):
        raise ValueError(f"{LABEL} 응답의 {_label(element.tag)} 요소에 하위 요소 밖의 글자가 있습니다.")
    found = {name: [] for name in allowed}
    for child in element:
        if child.tag not in found or (child.tag != repeat and found[child.tag]):
            raise ValueError(f"{LABEL} 응답의 {_label(element.tag)}에 실제 응답과 다른 요소가 있습니다({_label(child.tag)}).")
        found[child.tag].append(child)
    return found


def _item(element: ElementTree.Element) -> dict:
    """값은 바꾸지 않고, 없거나 공백뿐인 값은 null과 사유로 남긴다. 실제 응답에 없는 단일 값은 원문 그대로 따로 둔다."""
    if (element.text or "").strip() or any((child.tail or "").strip() for child in element):
        raise ValueError(f"{LABEL} 응답의 {ITEM} 요소에 하위 요소 밖의 글자가 있습니다.")
    values, undocumented = {}, {}
    for child in element:
        if len(child):
            raise ValueError(f"{LABEL} 응답에 실제 응답에 없는 하위 구조가 있습니다({_label(child.tag)}).")
        # 명세 예시의 소문자 이름(enddate 등)은 실제 응답과 다른 형식이다. 값이 undocumented로 빠지지 않게 거부한다.
        if child.tag not in ITEM_FIELDS and child.tag.lower() in _LOWER_FIELDS:
            raise ValueError(f"{LABEL} 응답의 {ITEM}에 실제 응답과 대소문자가 다른 요소가 있습니다({_label(child.tag)}).")
        target = values if child.tag in ITEM_FIELDS else undocumented
        if child.tag in target:
            raise ValueError(f"{LABEL} 응답에 같은 요소가 반복됩니다({_label(child.tag)}).")
        target[child.tag] = child.text or ""
    fields, unknown = {}, {}
    for name in ITEM_FIELDS:
        value = values.get(name)
        if value is None or not value.strip():
            fields[name] = None
            unknown[name] = "missing" if value is None else "empty"
        else:
            fields[name] = value
    if fields["regSeq"] is None:
        raise ValueError(f"{LABEL} 돌발 항목에 돌발상황 고유번호(regSeq)가 없습니다.")
    return {"fields": fields, "unknown": unknown, "undocumented": undocumented,
            "anseong_relevance": anseong_relevance(fields)}


def _segment_distance(x: float, y: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(x - x1 - t * dx, y - y1 - t * dy)


def boundary_position(longitude: str | None, latitude: str | None) -> str | None:
    """발생 좌표가 안성시 경계 안(`inside`)·밖(`outside`)·경계 가까이(`near`)인지. 좌표가 없거나 맞지 않으면 None."""
    if not all(isinstance(value, str) and _COORDINATE.fullmatch(value) for value in (longitude, latitude)):
        return None
    lon, lat = float(longitude), float(latitude)
    if not (124 <= lon <= 132 and 33 <= lat <= 39):
        return None
    x, y = 6378137.0 * math.radians(lon), 6378137.0 * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    inside, nearest = False, math.inf
    for ring in _RINGS:  # 닫힌 고리(처음 점 = 끝 점), 짝홀 규칙
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                inside = not inside
            nearest = min(nearest, _segment_distance(x, y, x1, y1, x2, y2))
    # 메르카토르 거리는 위도에서 1/cos(위도)배 늘어난다.
    if nearest * math.cos(math.radians(lat)) < BOUNDARY_MARGIN_METERS:
        return "near"
    return "inside" if inside else "outside"


def anseong_relevance(fields: dict) -> dict:
    """돌발 지점 문구와 발생 좌표로 판정한다. 돌발 내용 문구는 위치 필드가 아니라 쓰지 않는다."""
    matched = [name for name in PLACE_FIELDS if fields[name] is not None and _ANSEONG.search(fields[name])]
    position = boundary_position(fields["coord_x"], fields["coord_y"])
    if matched:
        if position == "outside":
            return {"status": "needs_review", "matched_fields": matched, "reason": TEXT_CONFLICT}
        return {"status": "location_text", "matched_fields": matched}
    if position == "inside":
        return {"status": "inside_boundary", "matched_fields": ["coord_x", "coord_y"]}
    if position == "outside":
        return {"status": "outside_boundary", "matched_fields": []}
    return {"status": "needs_review", "matched_fields": [], "reason": NEAR_BOUNDARY if position else NO_COORDINATE}


def parse_incidents(raw: bytes) -> dict:
    """결과 코드·메시지·건수와 돌발 항목을 원문 그대로 돌려준다. 시각·차로·좌표는 해석하지 않는다."""
    root = _document(raw)
    # 실제 응답에는 속성이 없다. 속성 값은 필드에 담기지 않고 조용히 빠지므로 형식 변경으로 거부한다.
    attributed = next((element for element in root.iter() if element.attrib), None)
    if attributed is not None:
        raise ValueError(f"{LABEL} 응답의 {_label(attributed.tag)} 요소에 실제 응답에 없는 속성이 있습니다.")
    # 실제 응답에는 네임스페이스가 없다. xmlns 선언은 속성으로 남지 않고 접두어 붙은 필드는 '{uri}이름'이 되어 undocumented로 빠지므로 거부한다.
    namespaced = next((element for element in root.iter() if element.tag.startswith("{")), None)
    if namespaced is not None:
        raise ValueError(f"{LABEL} 응답에 실제 응답에 없는 네임스페이스 요소가 있습니다({_label(namespaced.tag)}).")
    if root.tag != "ServiceResult":
        raise ValueError(f"{LABEL} 응답의 최상위 요소가 실제 응답과 다릅니다({_label(root.tag)}).")
    parts = _children(root, ENVELOPE)
    if not parts["msgHeader"]:
        raise ValueError(f"{LABEL} 응답에 msgHeader가 없습니다.")
    # 실제 응답의 comMsgHeader는 비어 있다. 내용이 있으면 게이트웨이 오류일 수 있어 읽지 않는다.
    common = parts["comMsgHeader"]
    if common and (len(common[0]) or (common[0].text or "").strip()):
        raise ValueError(f"{LABEL} 응답의 comMsgHeader에 실제 응답에 없는 내용이 있습니다.")
    header = _children(parts["msgHeader"][0], HEADER_FIELDS)
    if any(len(element) for found in header.values() for element in found):
        raise ValueError(f"{LABEL} 응답의 msgHeader에 실제 응답에 없는 하위 구조가 있습니다.")
    code, message, count = ((found[0].text or "") if found else None for found in header.values())
    if code not in (OK_CODE, EMPTY_CODE):
        raise ValueError(f"{LABEL} 결과 코드가 정상이 아닙니다({_label(code or '없음')}: {_label(message or '')}).")
    # 정상(0) 응답은 실제 응답처럼 msgBody가 있어야 한다. 봉투가 빠진 응답을 빈 결과로 보관하지 않는다.
    if code == OK_CODE and not parts["msgBody"]:
        raise ValueError(f"{LABEL} 정상 응답에 msgBody가 없습니다.")
    items = _children(parts["msgBody"][0], (ITEM,), repeat=ITEM)[ITEM] if parts["msgBody"] else []
    # 결과 없음은 건수가 없거나 0이고 항목도 없을 때만 받는다. 건수와 항목이 어긋나면 어느 쪽도 믿지 않는다.
    if code == EMPTY_CODE and (items or count not in (None, "0")):
        raise ValueError(f"{LABEL} 응답이 결과 없음(4)인데 돌발 항목이나 0이 아닌 itemCount가 있습니다.")
    if code == OK_CODE and (count is None or re.fullmatch(r"[0-9]{1,9}", count) is None or int(count) != len(items)):
        raise ValueError(f"{LABEL} 응답의 결과 데이터 개수(itemCount)가 돌발 항목 수와 맞지 않습니다.")
    return {"result_code": code, "result_message": message, "item_count": count,
            "items": [_item(element) for element in items]}


def _parsed(digest: str, record: dict) -> dict:
    return {"schema_version": RECORD_SCHEMA, "parser_version": PARSER_VERSION, "sha256": digest, "record": record}


def _counts(record: dict) -> dict:
    return {"items": len(record["items"]),
            "location_text": sum(item["anseong_relevance"]["status"] == "location_text" for item in record["items"]),
            "inside_boundary": sum(item["anseong_relevance"]["status"] == "inside_boundary" for item in record["items"])}


def collect_incidents(name: str, root: Path, service_key: str) -> dict:
    """원본 응답을 먼저 쓰고 `capture.json`을 마지막에 쓴다. 인증 키는 요청에만 쓰고 기록하지 않는다."""
    validate_name(name)
    if not service_key:
        raise ValueError(f"{SERVICE_KEY_ENV}에 경기도교통정보센터에서 발급받은 인증 키를 설정해 주세요.")
    validate_service_key(service_key)
    result = {"capture_id": name, "status": "fetch_failed", "items": 0, "location_text": 0, "inside_boundary": 0}
    with bundle_directory(root, name) as directory:
        receipt = {"schema_version": SCHEMA, "source_url": SOURCE_URL, "manual_url": MANUAL_URL, "terms_url": TERMS_URL}
        try:
            raw = fetch_incidents(service_key)
        except ValueError as error:
            receipt["error"] = str(error)
        else:
            receipt["response"] = save_web(directory, RAW_FILE, raw)
            try:
                record = parse_incidents(raw)
            except ValueError as error:
                result["status"] = "parse_failed"
                receipt["error"] = str(error)
            else:
                write_receipt(directory, PARSED_FILE, _parsed(receipt["response"]["sha256"], record))
                receipt["parsed_file"] = PARSED_FILE
                result.update(status="parsed", **_counts(record))
        write_receipt(directory, RECEIPT_FILE, {**receipt, **result})
    return result


def read_incidents(private_root: Path, name: str) -> tuple[dict, dict]:
    """보관한 응답 원본의 해시를 확인하고 현재 파서로 다시 만든 결과를 보관본·기록과 대조한다."""
    validate_name(name)
    with open_archive(private_root, Path(GITS_SECTION) / name) as directory:
        receipt = read_receipt(directory, RECEIPT_FILE)
        response = receipt.get("response")
        if (receipt.get("schema_version") != SCHEMA or receipt.get("capture_id") != name
                or receipt.get("status") != "parsed" or receipt.get("source_url") != SOURCE_URL
                or receipt.get("parsed_file") != PARSED_FILE
                or not isinstance(response, dict) or response.get("file") != RAW_FILE):
            raise ValueError(f"파싱이 완료된 {LABEL} 수집 기록을 확인할 수 없습니다.")
        capture_timestamp(response.get("fetched_at"))
        raw = read_capture_file(directory, RAW_FILE, RESPONSE_MAX_BYTES)
        digest = hashlib.sha256(raw).hexdigest()
        if response.get("sha256") != digest:
            raise ValueError(f"{LABEL} 응답 원본 해시가 수집 기록과 다릅니다.")
        stored = read_receipt(directory, PARSED_FILE)
        if stored.get("parser_version") != PARSER_VERSION:
            raise ValueError("다른 파서 버전으로 만든 파싱 결과입니다. 현재 버전으로 다시 수집해 주세요.")
        record = parse_incidents(raw)
        if stored != _parsed(digest, record) or any(receipt.get(key) != value for key, value in _counts(record).items()):
            raise ValueError(f"{LABEL} 파싱 결과가 원본 또는 수집 기록과 다릅니다.")
        return stored, receipt


def main() -> int:
    parser = CollectionArguments(description=__doc__)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    try:
        summary = collect_incidents(args.name, GITS_ROOT, os.environ.get(SERVICE_KEY_ENV, ""))
    except ValueError as error:
        print(f"{LABEL} 수집 실패: {error}", file=sys.stderr)
        return 1
    except OSError:
        print(f"{LABEL} 원본 또는 완료 기록을 저장할 수 없습니다.", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["status"] == "parsed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
