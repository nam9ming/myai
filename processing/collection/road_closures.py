"""한국도로공사 공사 및 도로 차단 계획 OpenAPI 응답과 안성 구간 선택 결과를 비공개로 보관한다.

요청·출력 항목은 제공처 상세 화면(data.ex.co.kr apiId 0613)의 항목표(2026-11-29 openApiInfoDetail)를, 응답 구조는
2026-11-29 첫 실제 응답(노선 0010 1페이지)을 따른다. 둘에 없는 구조·성공 코드는 넓혀 추정하지 않고 다르면 원본과 사유를
남기고 멈춘다.
"""

from datetime import UTC, datetime
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sys
from time import sleep
import unicodedata
from urllib.parse import unquote, urlencode

from processing.extraction.validation import decode

from .capture import (
    CAPTURE_ROOT, bundle_directory, capture_timestamp, open_archive, read_capture_file, read_receipt,
    validate_name, write_new, write_receipt,
)
from .cli import CollectionArguments
from .odcloud_format import PLACEHOLDERS, row_fingerprints
from .official_web import _fetch

HOST = "data.ex.co.kr"
PATH = "/openapi/safeDriving/construction"
CATALOG_URL = "https://www.data.go.kr/data/15076650/openapi.do"
SPEC_URL = "https://data.ex.co.kr/openapi/basicinfo/openApiInfoM?apiId=0613"
SERVICE_KEY_ENV = "EX_OPENAPI_KEY"
CLOSURE_SECTION = "collection-road-closures"
CLOSURE_ROOT = CAPTURE_ROOT.with_name(CLOSURE_SECTION)
SCHEMA = "citizen-road-closure-snapshot-v2"
SELECTION_SCHEMA = "road-closure-anseong-v2"
PARSER_VERSION = "ex-construction-parser-v8"
RESPONSE_MAX_BYTES = 2 * 1024 * 1024
# 요청값. 실제 응답은 100을 요청해도 numOfRows=99·99건이어서 돌려준 numOfRows를 페이지 크기로 쓴다.
PAGE_SIZE = 100
MAX_PAGES = 20
# anseong.json을 쓰고 다시 읽는 공통 한도.
SELECTION_MAX_BYTES = RESPONSE_MAX_BYTES * MAX_PAGES
# 실제 응답은 최상위 `data` 객체 하나에 봉투 여섯 항목과 목록 `list`를 담았다.
ENVELOPE = ("code", "message", "count", "numOfRows", "pageNo", "pageSize")
LIST_KEY = "list"
# 실제 응답 항목마다 봉투 이름 pageNo·numOfRows가 null로 왔다. 키가 있고 null일 때만 받고 항목 값에는 넣지 않는다.
ITEM_NULLS = ("pageNo", "numOfRows")
# 항목표 선택 요청변수 공사시작일자·공사종료일자. 형식은 항목표에 없어 같은 이름 출력 항목의 실제 값(YYYYMMDD)을 따른다.
DATE_FILTERS = ("cnstnStrtDates", "cnstnEndDates")
FIELDS = ("limtPlanDates", "limtPlanSeq", "hqdrNm", "mtnofKorNm", "cnstnStrtDates", "cnstnStrtTimes",
          "cnstnEndDates", "cnstnEndTimes", "routeCd", "useRotnm", "icNm", "endBlcPntVal", "strtBlcPntVal",
          "blcCtnt", "totCrgwCnt", "blcForm", "cnstnCtnt", "hveqUseYn")
# 안성 판단은 차단노선구간·차단구간명만 쓴다. 본부·지사는 관할이라 위치 근거가 아니다.
SECTION_FIELDS = ("useRotnm", "icNm")
OTHER_FIELDS = ("hqdrNm", "mtnofKorNm", "blcCtnt", "cnstnCtnt")
RULE = "icNm이 자리표시가 아니고 useRotnm 또는 icNm에 '안성' 포함('안성면' 제외)"
# 실제 응답의 값. 항목표는 `code`(결과)의 값 목록을 적지 않아 다른 값은 성공으로 보지 않는다.
SUCCESS_CODES = ("SUCCESS",)
_ANSEONG = re.compile("안성(?!면)")
_KEY = re.compile(r"[A-Za-z0-9_+/=-]{8,256}", re.ASCII)
_ROUTE = re.compile(r"[0-9]{4}", re.ASCII)
_DATE = re.compile(r"[0-9]{8}", re.ASCII)
_ASCII_ESCAPE = re.compile(r"\\u00([0-7][0-9a-fA-F])")
# 첫가끝·호환·반각 한글 자모(채움 문자 포함).
_JAMO = re.compile("[\u1100-\u11ff\u3131-\u318e\uffa0-\uffdc]")
_LABEL = "고속도로 차단 계획 API"
# 실제 표본에 태그·문자 참조가 없어 `<`·`&`는 모두 검토로 보낸다.
_MARKUP = re.compile("[<&]")
# 제어 문자(탭·줄바꿈 제외)·기본 무시 문자. 판과 무관하게 코드값으로 고정한다.
_INVISIBLE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f"
                        "\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\U0001bca0-\U0001bca3"
                        "\U0001d173-\U0001d17a\U000e0000-\U000e0fff]")
# 공백·한글 채움 문자. `\s`는 제어 문자(U+001C 등)도 포함해 쓰지 않는다.
_FILLER = re.compile("[\t\n\r \xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\u115f\u1160\u3164\uffa0]+")


def validate_key(key: str) -> str:
    if not isinstance(key, str) or _KEY.fullmatch(key) is None:
        raise ValueError(f"{SERVICE_KEY_ENV}에 고속도로 공공데이터 포털 인증 키를 설정해 주세요.")
    return key


def route_code(value: str) -> str:
    if not isinstance(value, str) or _ROUTE.fullmatch(value) is None:
        raise ValueError("노선번호는 ASCII 숫자 4자리여야 합니다(예: 0010).")
    return value


def date_filters(dates: object) -> dict:
    """공사 일자 조건을 항목표 순서로 돌려준다. 서버가 같음·이후·기간 중 무엇으로 거르는지는 항목표에 없다."""
    if not isinstance(dates, dict) or not set(dates) <= set(DATE_FILTERS):
        raise ValueError(f"공사 일자 조건은 {'·'.join(DATE_FILTERS)}만 쓸 수 있습니다.")
    for value in dates.values():
        try:
            if not isinstance(value, str) or _DATE.fullmatch(value) is None:
                raise ValueError
            datetime.strptime(value, "%Y%m%d")
        except ValueError:
            raise ValueError("공사 일자는 ASCII 숫자 8자리 YYYYMMDD 날짜여야 합니다(예: 20261130).") from None
    return {name: dates[name] for name in DATE_FILTERS if name in dates}


def _arguments(route: str, page: int, dates: dict) -> dict:
    if type(page) is not int or not 1 <= page <= MAX_PAGES:
        raise ValueError(f"페이지는 1~{MAX_PAGES}의 정수여야 합니다.")
    return {"type": "json", "routeCd": route_code(route), **date_filters(dates), "numOfRows": PAGE_SIZE, "pageNo": page}


def source_url(route: str, page: int, dates: dict) -> str:
    """키를 뺀 요청 주소. 수집 기록에 쓴다."""
    return f"https://{HOST}{PATH}?{urlencode(_arguments(route, page, dates))}"


def reject_key_echo(raw: bytes, key: str) -> None:
    """키가 원문·URL 인코딩·JSON 이스케이프·HTML 문자 참조로 있으면 거부한다. NUL·비UTF-8 본문은 먼저 거부한다."""
    if b"\x00" in raw:
        raise ValueError(f"{_LABEL} 응답에 NUL 바이트가 있어 인증 키 포함 여부를 확인할 수 없습니다.")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{_LABEL} 응답이 UTF-8이 아니어서 인증 키 포함 여부를 확인할 수 없습니다.") from None
    forms = (key, key.replace("+", " "))
    for _ in range(5):
        if any(form in text for form in forms):
            raise ValueError(f"{_LABEL} 응답에 인증 키가 포함되어 수집을 중단했습니다.")
        decoded = html.unescape(unquote(_ASCII_ESCAPE.sub(lambda m: chr(int(m[1], 16)), text.replace("\\/", "/"))))
        if decoded == text:
            return
        text = decoded
    raise ValueError(f"{_LABEL} 응답의 인코딩이 여러 겹이라 인증 키 포함 여부를 확인할 수 없습니다.")


def fetch_page(route: str, page: int, key: str, dates: dict) -> bytes:
    query = urlencode({"key": validate_key(key), **_arguments(route, page, dates)})
    raw = _fetch("GET", f"{PATH}?{query}", None, RESPONSE_MAX_BYTES, host=HOST, source=_LABEL)
    reject_key_echo(raw, key)
    return raw


def _label(value: object) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(value))[:120]


def _count(value: object, name: str) -> int:
    # 항목표는 모든 값을 string으로 적어 숫자 문자열과 정수만 받는다.
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,9}", value, re.ASCII):
        return int(value)
    raise ValueError(f"{_LABEL} 응답의 {name} 형식이 올바르지 않습니다.")


def parse_page(raw: bytes, route: str, page: int) -> tuple[int, int, list[dict]]:
    """전체 건수·돌려준 페이지당 건수·항목. 값은 원문 그대로, 없거나 공백뿐이면 null과 사유를 남긴다."""
    _arguments(route, page, {})
    try:
        document = decode(raw, "input", max_bytes=RESPONSE_MAX_BYTES)
    except ValueError:
        raise ValueError(f"{_LABEL} 응답을 UTF-8 JSON으로 읽을 수 없습니다.") from None
    if not isinstance(document, dict):
        raise ValueError(f"{_LABEL} 응답이 JSON 객체가 아닙니다.")
    envelope = document.get("data")
    if set(document) != {"data"} or not isinstance(envelope, dict):
        raise ValueError(f"{_LABEL} 응답 구조가 실제 응답(최상위 data 객체 하나)과 다릅니다.")
    if envelope.get("code") not in SUCCESS_CODES:
        raise ValueError(f"{_LABEL} 결과 코드가 성공이 아닙니다"
                                 f"({_label(envelope.get('code'))}: {_label(envelope.get('message'))}).")
    if set(envelope) != {*ENVELOPE, LIST_KEY} or not isinstance(envelope[LIST_KEY], list):
        raise ValueError(f"{_LABEL} 응답 구조가 항목표·실제 응답과 다릅니다.")
    if not isinstance(envelope["message"], str):
        raise ValueError(f"{_LABEL} 응답의 message 형식이 실제 응답(문자열)과 다릅니다.")
    total = _count(envelope["count"], "전체 건수")
    size = _count(envelope["numOfRows"], "페이지당 건수")
    if _count(envelope["pageNo"], "페이지 번호") != page or not 1 <= size <= PAGE_SIZE:
        raise ValueError(f"{_LABEL} 응답의 페이지 또는 페이지당 건수가 요청과 맞지 않습니다.")
    # pageSize는 항목표의 '전체 페이지 수'다(실제 133006건·99건에 1344).
    if _count(envelope["pageSize"], "전체 페이지 수") != -(-total // size):
        raise ValueError(f"{_LABEL} 응답의 전체 페이지 수가 전체 건수·페이지당 건수와 맞지 않습니다.")
    rows = envelope[LIST_KEY]
    if len(rows) != max(0, min(size, total - (page - 1) * size)):
        raise ValueError(f"{_LABEL} 응답의 항목 수가 전체 건수·페이지와 맞지 않습니다.")
    items = []
    for row in rows:
        if not isinstance(row, dict) or any(not (value is None or type(value) in (str, int)) for value in row.values()):
            raise ValueError(f"{_LABEL} 응답 항목에 지원하지 않는 값 형식이 있습니다.")
        if any(name not in row or row[name] is not None for name in ITEM_NULLS):
            raise ValueError(f"{_LABEL} 응답 항목의 {'·'.join(ITEM_NULLS)}가 실제 응답과 달리 없거나 null이 아닙니다.")
        fields, unknown = {}, {}
        for name in FIELDS:
            value = row.get(name)
            # strip이 지우는 제어 문자(U+000B 등)만 있어도 빈 값이 아니라 invisible이다.
            blank = value is None or (isinstance(value, str) and not value.strip() and not _INVISIBLE.search(value))
            fields[name] = None if blank else value
            if blank:
                unknown[name] = "missing" if name not in row else "empty"
        # 형식이 달라도(예: 10과 0010) 고치지 않는다.
        if fields["routeCd"] != route:
            raise ValueError(f"{_LABEL} 응답 항목의 노선코드가 요청과 다릅니다.")
        undocumented = {name: value for name, value in row.items() if name not in FIELDS + ITEM_NULLS}
        items.append({"fields": fields, "unknown": unknown, "undocumented": undocumented})
    return total, size, items


def _mentions(fields: dict, names: tuple[str, ...], pattern: str | re.Pattern) -> list[str]:
    return [name for name in names if isinstance(fields[name], str)
            and re.search(pattern, unicodedata.normalize("NFC", fields[name]))]


def _no_location(value: object) -> bool:
    """위치 판정용 빈 값. 판마다 다른 isalnum 대신 3.2 DB를 써 그 뒤 문자(Cn)는 자리표시다."""
    # 한글 자모뿐인 값('ㅡ'·채움 문자, NFD 한글 포함)도 자리표시다. 자모만으로 쓴 지명은 없다.
    if not isinstance(value, str):
        return value is None
    return ("".join(unicodedata.normalize("NFC", value).split()).casefold() in PLACEHOLDERS
            or not any(unicodedata.ucd_3_2_0.category(c)[0] in "LN" and not _JAMO.match(c) for c in value))


def unreadable(fields: dict, names: tuple[str, ...]) -> str | None:
    """화면 글자가 원문과 다를 수 있으면 사유를 돌려준다. 채움 문자뿐인 값은 빈 값 판단에 맡긴다."""
    values = [fields[name] for name in names if isinstance(fields[name], str)]
    if any(_MARKUP.search(value) for value in values):
        return "markup"
    if any(_INVISIBLE.search(value) and not _FILLER.fullmatch(value) for value in values):
        return "invisible"
    return None


def select_items(page: int, items: list[dict], matched: list, review: list) -> None:
    """구간 글자에 안성이 보이는 항목만 고르고 판단할 수 없거나 다른 열에만 보이면 검토로 넘긴다."""
    for position, item in enumerate(items, 1):
        fields, place = item["fields"], {"page": page, "position": position}
        if reason := unreadable(fields, FIELDS):
            review.append({**place, "reason": reason, "mentions": _mentions(fields, FIELDS, "안성"), "record": item})
        elif _no_location(fields["icNm"]):
            # useRotnm은 노선명뿐일 수 있어 icNm 없이는 구간 근거가 없다.
            review.append({**place, "reason": "blank_section", "mentions": _mentions(fields, FIELDS, "안성"),
                           "record": item})
        elif found := _mentions(fields, SECTION_FIELDS, _ANSEONG):
            matched.append({**place, "match": {name: fields[name] for name in found}, "record": item})
        elif found := _mentions(fields, SECTION_FIELDS, "안성"):
            review.append({**place, "reason": "mention", "mentions": found, "record": item})
        elif found := _mentions(fields, OTHER_FIELDS, "안성"):
            review.append({**place, "reason": "other_mention", "mentions": found, "record": item})


def _selection(route: str, dates: dict, matched: list, review: list) -> tuple[bytes, dict]:
    document = {"schema_version": SELECTION_SCHEMA, "parser_version": PARSER_VERSION, "route_cd": route,
                "filters": dates, "rule": RULE, "rows": matched, "needs_review": review}
    raw = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(raw) > SELECTION_MAX_BYTES:
        raise ValueError(f"안성 구간 선택 결과가 다시 읽기 한도 {SELECTION_MAX_BYTES}바이트를 넘어 저장하지 않습니다.")
    return raw, {"file": "anseong.json", "sha256": hashlib.sha256(raw).hexdigest(),
                 "rows": len(matched), "needs_review": len(review)}


def _receipt_base(route: str, dates: dict) -> dict:
    return {"schema_version": SCHEMA, "parser_version": PARSER_VERSION, "route_cd": route, "filters": dates,
            "endpoint": f"https://{HOST}{PATH}", "catalog_url": CATALOG_URL, "spec_url": SPEC_URL,
            "page_size": PAGE_SIZE}


def _read(raw: bytes, route: str, page: int, total: int | None, size: int | None,
          seen: set[bytes], matched: list, review: list) -> tuple[int, int, int]:
    found, rows_per_page, items = parse_page(raw, route, page)
    # 마지막 페이지의 numOfRows가 페이지 크기인지 그 페이지 건수인지는 미확인이라 다르면 멈춘다.
    if (total is not None and found != total) or (size is not None and rows_per_page != size):
        raise ValueError(f"{_LABEL} 조회 중 전체 건수 또는 페이지당 건수가 달라졌습니다.")
    if found == 0:
        raise ValueError(f"{_LABEL}의 전체 건수가 0건이라 노선번호 오류와 차단 계획 없음을 구별할 수 없어 완료로 보지 않습니다.")
    if found > MAX_PAGES * rows_per_page:
        raise ValueError(f"{_LABEL}의 전체 페이지 수가 수집 한도 {MAX_PAGES}페이지를 넘습니다. 공사 일자 조건을 좁혀 주세요.")
    # pageNo 무시·정렬 흔들림이면 앞 페이지 행이 다시 온다. 한 응답 안 중복은 허용한다.
    fingerprints = row_fingerprints(items)
    if fingerprints & seen:
        raise ValueError(f"{_LABEL}가 앞 페이지의 행을 다시 보냈습니다. 빠진 행이 있을 수 있습니다.")
    seen |= fingerprints
    select_items(page, items, matched, review)
    return found, rows_per_page, len(items)


def collect_road_closures(route: str, name: str, root: Path, key: str, dates: dict) -> dict:
    """응답 원본을 먼저 쓰고 `closures.json`을 마지막에 쓴다. 키는 요청에만 쓴다."""
    validate_name(name)
    route_code(route)
    dates = date_filters(dates)
    validate_key(key)
    pages, matched, review, seen = [], [], [], set()
    total = size = None
    rows = 0
    result = {"snapshot_id": name, "status": "failed", "pages": 0, "rows": 0}
    with bundle_directory(root, name) as directory:
        receipt = {**_receipt_base(route, dates), "responses": pages}
        try:
            for page in range(1, MAX_PAGES + 1):
                if page > 1:
                    sleep(1.0)
                raw = fetch_page(route, page, key, dates)
                filename = f"page-{page}.json"
                write_new(directory, filename, raw)
                entry = {"page": page, "file": filename, "source_url": source_url(route, page, dates),
                         "fetched_at": datetime.now(UTC).isoformat(), "sha256": hashlib.sha256(raw).hexdigest()}
                pages.append(entry)
                total, size, entry["rows"] = _read(raw, route, page, total, size, seen, matched, review)
                rows += entry["rows"]
                if rows == total:
                    break
            if rows != total:
                raise ValueError(f"{_LABEL}의 보고 건수를 모두 수집하지 못했습니다.")
            selection, receipt["selection"] = _selection(route, dates, matched, review)
            write_new(directory, "anseong.json", selection)
            receipt["num_of_rows"] = size
            result["status"] = "complete"
        except ValueError as error:
            receipt["error"] = str(error)
        result.update(pages=len(pages), rows=rows)
        write_receipt(directory, "closures.json", {**receipt, **result})
    return result


def read_road_closure_snapshot(private_root: Path, name: str) -> tuple[bytes, dict]:
    """보관한 응답 원본을 다시 검증·선택해 `anseong.json`과 기록을 대조한다."""
    validate_name(name)
    with open_archive(private_root, Path(CLOSURE_SECTION) / name) as directory:
        receipt = read_receipt(directory, "closures.json")
        route, dates, responses = receipt.get("route_cd"), receipt.get("filters"), receipt.get("responses")
        if (receipt.get("snapshot_id") != name or receipt.get("status") != "complete" or not isinstance(route, str)
                or any(receipt.get(k) != v for k, v in _receipt_base(route_code(route), date_filters(dates)).items())
                or not isinstance(responses, list) or not 1 <= len(responses) <= MAX_PAGES):
            raise ValueError("완료된 고속도로 차단 계획 수집 기록을 확인할 수 없습니다.")
        matched, review, seen = [], [], set()
        total = size = None
        rows = 0
        for page, entry in enumerate(responses, 1):
            filename = f"page-{page}.json"
            if (not isinstance(entry, dict) or entry.get("page") != page or entry.get("file") != filename
                    or entry.get("source_url") != source_url(route, page, dates) or (total is not None and rows == total)):
                raise ValueError("고속도로 차단 계획 수집 기록의 페이지가 맞지 않습니다.")
            capture_timestamp(entry.get("fetched_at"))
            raw = read_capture_file(directory, filename, RESPONSE_MAX_BYTES)
            if entry.get("sha256") != hashlib.sha256(raw).hexdigest():
                raise ValueError("고속도로 차단 계획 응답 원본 해시가 맞지 않습니다.")
            total, size, received = _read(raw, route, page, total, size, seen, matched, review)
            if type(entry.get("rows")) is not int or entry["rows"] != received:
                raise ValueError("고속도로 차단 계획 수집 기록의 페이지 건수가 맞지 않습니다.")
            rows += received
        if (rows != total or receipt.get("rows") != rows or receipt.get("pages") != len(responses)
                or receipt.get("num_of_rows") != size):
            raise ValueError("고속도로 차단 계획 수집 기록의 전체 건수가 맞지 않습니다.")
        selection, computed = _selection(route, dates, matched, review)
        if (read_capture_file(directory, "anseong.json", SELECTION_MAX_BYTES) != selection
                or receipt.get("selection") != computed):
            raise ValueError("안성 구간 선택 결과가 응답 원본 또는 수집 기록과 다릅니다.")
        return selection, receipt


def main() -> int:
    parser = CollectionArguments(description=__doc__)
    parser.add_argument("--route-cd", required=True)
    # 조건이 없으면 노선 0010만 133006건(1344페이지)이라 수집 한도 안에 들지 않는다.
    parser.add_argument("--cnstn-strt-dates", required=True, help="공사시작일자 YYYYMMDD")
    parser.add_argument("--cnstn-end-dates", help="공사종료일자 YYYYMMDD")
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    dates = {name: value for name, value in zip(DATE_FILTERS, (args.cnstn_strt_dates, args.cnstn_end_dates))
             if value is not None}
    try:
        summary = collect_road_closures(args.route_cd, args.name, CLOSURE_ROOT, os.environ.get(SERVICE_KEY_ENV, ""),
                                        dates)
    except ValueError as error:
        print(f"고속도로 차단 계획 수집 실패: {error}", file=sys.stderr)
        return 1
    except OSError:
        print("고속도로 차단 계획 원본 또는 완료 기록을 저장할 수 없습니다.", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
