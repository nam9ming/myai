"""수집 기록과 비공개 원본을 대조해 등록에 필요한 정보를 돌려준다."""

import hashlib
import json
from pathlib import Path
import re

from .__main__ import PORTAL_MAX_BYTES, SOURCE_PAGES, decode_input, parse_detail, parse_portal
from .capture import PORTAL_SECTION, capture_timestamp, open_archive, validate_name
from .capture import read_capture_file as _read
from .capture import read_receipt as _receipt
from .media import read_media_assets
from . import (
    arthall_batch, board_batch, edu_course_batch, gosi_batch, library_program_batch, reference_tables, road_batch,
    sports_batch, welfare_api, welfare_batch, youth_batch,
)
from .libraries import board_parser_version, parse_board_notice
from .official_web import BOARDS, DETAIL_MAX_BYTES, ROAD_STATES, board_detail_url, detail_url, road_detail_url
from .odcloud import ODCLOUD_SECTION, read_odcloud_snapshot
from .portal import read_portal_snapshot
from .road_closures import CLOSURE_SECTION, read_road_closure_snapshot
from .event_api import EVENT_SECTION, read_event_snapshot
from .road_works import PARSER_VERSION as ROAD_PARSER_VERSION, parse_road_detail
from .tcs_works import TCS_SECTION, read_tcs_snapshot
from .gits_incidents import GITS_SECTION, read_incidents


_ARCHIVES = {
    "single": ("collection", "capture.json", "citizen-source-capture-v1", "capture_id"),
    "batch": ("collection-batches", "batch.json", "citizen-source-batch-v1", "batch_id"),
}
_WEB_ID = re.compile(r"[1-9][0-9]{0,17}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_DETAIL_STATUSES = ("parsed", "parse_failed", "fetch_failed", "not_attempted")


def _web_id(value: object) -> bool:
    return isinstance(value, str) and _WEB_ID.fullmatch(value) is not None


def _reference(record: object, filename: str, url_key: str, url: str) -> str:
    if not isinstance(record, dict) or record.get("file") != filename or record.get(url_key) != url:
        raise ValueError("수집 기록의 파일 이름 또는 원문 주소가 맞지 않습니다.")
    digest = record.get("sha256")
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        raise ValueError("수집 기록의 원본 해시 형식이 맞지 않습니다.")
    return digest


def _batch_items(record: dict, source_url, id_key: str = "web_id", valid=_web_id) -> dict[str, dict]:
    rows = record.get("items")
    if not isinstance(rows, list) or record.get("status") not in ("complete", "partial"):
        raise ValueError("묶음 수집 기록의 상태 또는 게시물 목록이 맞지 않습니다.")
    items = {}
    for row in rows:
        if not isinstance(row, dict) or not valid(row.get(id_key)) or row.get("status") not in _DETAIL_STATUSES:
            raise ValueError("묶음 수집 기록의 게시물 번호 또는 상태가 맞지 않습니다.")
        web_id = row[id_key]
        if web_id in items:
            raise ValueError("묶음 수집 기록에 중복 게시물 번호가 있습니다.")
        if row.get("source_url") != source_url(web_id):
            raise ValueError("수집 기록의 게시물 원문 주소가 맞지 않습니다.")
        items[web_id] = row
    parsed = sum(row["status"] == "parsed" for row in items.values())
    counts = (record.get("selected"), record.get("parsed"))
    if (any(type(value) is not int for value in counts) or counts != (len(items), parsed)
            or (record["status"] == "complete" and parsed != len(items))):
        raise ValueError("묶음 수집 기록의 게시물 건수가 맞지 않습니다.")
    return items


def _check_preview(web: object, category: str, web_id: str, digest: str) -> None:
    if (not isinstance(web, dict) or web.get("source_page") != SOURCE_PAGES[category][1]
            or web.get("sha256") != digest):
        raise ValueError("수집 비교 결과가 원본과 맞지 않습니다.")
    row = web.get("record")
    url_key = "source_url" if category == "culture" else "official_url"
    if not isinstance(row, dict) or row.get("external_id") != web_id or row.get(url_key) != detail_url(category, web_id):
        raise ValueError("수집 비교 결과의 게시물 번호 또는 원문 주소가 맞지 않습니다.")


def _web_asset(directory: int, archive_kind: str, receipt: dict, items: dict[str, dict],
               category: str, web_id: str) -> tuple[str, str, str, str]:
    extension = "json" if category == "culture" else "html"
    url = detail_url(category, web_id)
    if archive_kind == "single":
        if receipt.get("web_id") != web_id:
            raise ValueError("선택한 게시물이 단건 수집 기록에 없습니다.")
        row = receipt.get("web")
        filename = f"web.{extension}"
        collected_at = capture_timestamp(receipt.get("web_fetched_at"))
        comparison = receipt.get("comparison")
        if (not isinstance(comparison, dict) or comparison.get("schema_version") != "citizen-source-preview-v1"
                or comparison.get("category") != category):
            raise ValueError("단건 수집 기록의 비교 결과를 확인할 수 없습니다.")
    else:
        row = items.get(web_id)
        if row is None or row["status"] != "parsed":
            raise ValueError("선택한 게시물은 파싱이 완료된 묶음 수집 원본이어야 합니다.")
        filename = f"detail-{web_id}.{extension}"
        collected_at = capture_timestamp(row.get("fetched_at"))
        parsed_file = f"parsed-{web_id}.json"
        if row.get("parsed_file") != parsed_file:
            raise ValueError("묶음 수집 기록의 비교 파일 이름이 맞지 않습니다.")
        comparison = _receipt(directory, parsed_file)

    recorded = _reference(row, filename, "source_url", url)
    text, digest = decode_input(_read(directory, filename, DETAIL_MAX_BYTES), "공식 웹 상세")
    if digest != recorded:
        raise ValueError("공식 웹 상세 원본 해시가 수집 기록과 다릅니다.")
    parse_detail(category, text, web_id)
    _check_preview(comparison.get("web"), category, web_id, digest)
    return filename, digest, url, collected_at


# 포털 비교 원본 없이 공식 웹 목록·상세만 보관한 묶음의 재검증 설정
_WEB_ARCHIVES = {
    "road": {
        "section": road_batch.ROAD_SECTION, "schema": road_batch.BATCH_SCHEMA, "record": road_batch.RECORD_SCHEMA,
        "version": lambda _state: ROAD_PARSER_VERSION, "scope_key": "state", "scopes": ROAD_STATES, "label": "도로 공사현황", "item": "공사",
        "url": road_detail_url, "method": "official-web-road-works",
        "parse": lambda text, scope, key: parse_road_detail(text, state=scope, project_id=key),
    },
    "board": {
        "section": board_batch.BOARD_SECTION, "schema": board_batch.BATCH_SCHEMA, "record": board_batch.RECORD_SCHEMA,
        "version": board_parser_version, "scope_key": "board", "scopes": BOARDS, "label": "공지 게시판", "item": "공지",
        "url": board_detail_url, "method": "official-web-board",
        "parse": lambda text, scope, key: parse_board_notice(text, board=scope, notice_id=key),
    },
}


def _web_assets(private_root: Path, kind: str, name: str, asset_keys: set[str]) -> dict[str, dict]:
    """보관한 상세 원본·해시·파싱 결과와 파서 버전을 다시 대조한다."""
    config = _WEB_ARCHIVES[kind]
    label = config["label"]
    if "portal" in asset_keys:
        raise ValueError(f"{label} 수집에는 포털 원본이 없습니다.")
    relative = Path(config["section"]) / name
    with open_archive(private_root, relative) as directory:
        receipt = _receipt(directory, "batch.json")
        scope = receipt.get(config["scope_key"])
        if (receipt.get("schema_version") != config["schema"] or receipt.get("batch_id") != name
                or not isinstance(scope, str) or scope not in config["scopes"]):
            raise ValueError(f"{label} 수집 기록의 규격·이름·구분이 맞지 않습니다.")
        items = _batch_items(receipt, lambda web_id: config["url"](scope, web_id))
        assets = {}
        for key in sorted(asset_keys):
            row = items.get(key)
            if row is None or row["status"] != "parsed" or row.get("parsed_file") != f"parsed-{key}.json":
                raise ValueError(f"선택한 {config['item']}는 파싱이 완료된 {label} 수집 원본이어야 합니다.")
            filename = f"detail-{key}.html"
            recorded = _reference(row, filename, "source_url", config["url"](scope, key))
            text, digest = decode_input(_read(directory, filename, DETAIL_MAX_BYTES), f"{label} 상세")
            if digest != recorded:
                raise ValueError(f"{label} 상세 원본 해시가 수집 기록과 다릅니다.")
            parsed = _receipt(directory, row["parsed_file"])
            version = config["version"](scope)
            if parsed.get("parser_version") != version:
                raise ValueError("다른 파서 버전으로 만든 파싱 결과입니다. 현재 버전으로 다시 수집해 주세요.")
            if parsed != {"schema_version": config["record"], "parser_version": version,
                          "sha256": digest, "record": config["parse"](text, scope, key)}:
                raise ValueError(f"{label} 파싱 결과가 원본과 다릅니다.")
            assets[key] = {
                "raw_asset_path": (relative / filename).as_posix(),
                "raw_sha256": digest,
                "official_url": row["source_url"],
                "collected_at": capture_timestamp(row.get("fetched_at")),
                "collection_method": config["method"],
            }
        return assets


# 응답 페이지 원본을 그대로 등록하는 API 묶음. 읽기 함수가 원본 해시와 파생 결과를 먼저 다시 대조한다.
_API_ARCHIVES = {
    "portal": (PORTAL_SECTION, read_portal_snapshot, "포털 API", "data-go-kr-api"),
    "odcloud": (ODCLOUD_SECTION, read_odcloud_snapshot, "파일데이터 API", "data-go-kr-odcloud-api"),
    # 읽기 함수는 완료(`complete`)된 묶음만 받는다. 응답 주소에는 인증 키가 없다.
    "road_closures": (CLOSURE_SECTION, read_road_closure_snapshot, "고속도로 차단 계획 API", "ex-openapi-road-closures"),
    # 일부 쪽만 받은 `partial` 묶음도 받는다(전체 1600여 건이라 실행마다 40쪽 이하로 나눠 받음).
    "event_api": (EVENT_SECTION, read_event_snapshot, "안성 행사 알리미 API", "anseong-event-api"),
}


TCS_METHOD = "utic-tcs-csv"


def _tcs_assets(private_root: Path, name: str, asset_keys: set[str]) -> dict[str, dict]:
    """TCS 공사정보는 CSV 파일 하나라 안성 선택 행(`rows`)의 CSV 줄 번호가 원본 키다.

    `read_tcs_snapshot`이 원본 해시와 선택 결과를 먼저 다시 만든다. 원본이 늘 깨진 줄을 내므로 `partial`도 받는다.
    모든 행이 같은 원본·레퍼런스 주소를 쓰므로 주소 중복 대조(`ITEM_METHODS`)에서 빠지고, D03이 공사 일련번호(`seq`,
    원본에는 넣지 않음)로 따로 대조한다. 내려받은 시각은 기록에 없어 들여온 시각(`imported_at`, 내려받은 뒤)을 수신 시각으로 쓴다.
    """
    selection, receipt = read_tcs_snapshot(private_root, name)
    lines = _tcs_seqs(selection)
    if not asset_keys <= lines.keys():
        raise ValueError("선택한 줄이 TCS 안성 선택 결과(rows)에 없습니다.")
    asset = {"raw_asset_path": (Path(TCS_SECTION) / name / receipt["source_file"]).as_posix(),
             "raw_sha256": receipt["sha256"], "official_url": receipt["reference_url"],
             "collected_at": receipt["imported_at"], "collection_method": TCS_METHOD}
    return {key: {**asset, "seq": lines[key]} for key in sorted(asset_keys, key=int)}


def _tcs_seqs(selection: bytes) -> dict[str, str]:
    return {str(row["record"]["line"]): row["record"]["fields"]["seq"] for row in json.loads(selection)["rows"]}


def tcs_lines(private_root: Path, name: str) -> dict[str, str]:
    """다시 대조한 TCS 묶음의 안성 선택 행 CSV 줄 번호 → 공사 일련번호(seq)."""
    return _tcs_seqs(read_tcs_snapshot(private_root, name)[0])


GITS_METHOD = "gits-openapi-incidents"


def _gits_assets(private_root: Path, name: str, asset_keys: set[str]) -> dict[str, dict]:
    """GITS 돌발정보는 응답 하나에 경기도 전체 돌발이 있어 돌발상황 고유번호(`regSeq`)가 원본 키다.

    `read_incidents`가 원본 해시와 파싱 결과(안성 판정 포함)를 먼저 다시 대조한다. 발생 좌표가 안성시 법정경계 밖인 항목
    (`outside_boundary`)은 고를 수 없다. 위치 문구·좌표로 정하지 못한 항목(`needs_review`)은 사람이 원문으로 판단해 고른다.
    한 응답에 같은 `regSeq`가 두 번 있으면 어느 항목인지 정할 수 없어 거부한다. 모든 항목이 같은 원본·요청 주소(키 없음)를 쓰므로 주소 중복 대조에서 빠지고,
    D03이 `regSeq`로 대조한다.
    """
    stored, receipt = read_incidents(private_root, name)
    items = stored["record"]["items"]
    numbers = [item["fields"]["regSeq"] for item in items]
    if not asset_keys <= set(numbers):
        raise ValueError("선택한 돌발상황 고유번호(regSeq)가 GITS 수집 기록에 없습니다.")
    if any(item["fields"]["regSeq"] in asset_keys and item["anseong_relevance"]["status"] == "outside_boundary"
           for item in items):
        raise ValueError("발생 좌표가 안성시 법정경계 밖인 돌발은 고를 수 없습니다.")
    if any(numbers.count(key) > 1 for key in asset_keys):
        raise ValueError("같은 돌발상황 고유번호(regSeq)가 응답에 여러 번 있어 고를 수 없습니다.")
    response = receipt["response"]
    asset = {"raw_asset_path": (Path(GITS_SECTION) / name / response["file"]).as_posix(),
             "raw_sha256": response["sha256"], "official_url": receipt["source_url"],
             "collected_at": response["fetched_at"], "collection_method": GITS_METHOD}
    return {key: dict(asset) for key in sorted(asset_keys)}


def _welfare_assets(private_root: Path, name: str, asset_keys: set[str]) -> dict[str, dict]:
    """보관한 목록·상세 응답의 해시와 파싱 결과를 현재 파서로 다시 만들어 대조한다."""
    if not isinstance(asset_keys, set) or not asset_keys:
        raise ValueError("선택한 수집 원본 키가 유효하지 않습니다.")
    for key in asset_keys:
        welfare_api.serv_id(key)
    relative = Path(welfare_batch.WELFARE_SECTION) / name
    with open_archive(private_root, relative) as directory:
        receipt = _receipt(directory, "batch.json")
        page_size, pages = receipt.get("page_size"), receipt.get("pages")
        if (receipt.get("schema_version") != welfare_batch.BATCH_SCHEMA or receipt.get("batch_id") != name
                or receipt.get("region") != welfare_api.REGION or receipt.get("catalog_url") != welfare_api.CATALOG_URL
                or type(page_size) is not int or not isinstance(pages, list)):
            raise ValueError("복지 API 수집 기록의 규격·이름·지역이 맞지 않습니다.")
        for number, entry in enumerate(pages, 1):
            if not isinstance(entry, dict) or entry.get("page") != number:
                raise ValueError("복지 API 수집 기록의 목록 페이지가 맞지 않습니다.")
        items = _batch_items(receipt, welfare_api.detail_source_url, "servId",
                             lambda value: isinstance(value, str) and welfare_api.SERV_ID.fullmatch(value) is not None)
        assets = {}
        for key in sorted(asset_keys):
            row = items.get(key)
            if row is None or row["status"] != "parsed" or row.get("parsed_file") != f"parsed-{key}.json":
                raise ValueError("선택한 서비스는 파싱이 완료된 복지 API 수집 원본이어야 합니다.")
            page = row.get("list_page")
            if type(page) is not int or not 1 <= page <= len(pages) or pages[page - 1].get("status") != "parsed":
                raise ValueError("선택한 서비스의 목록 페이지 기록이 맞지 않습니다.")
            listing, filename = f"list-{page}.xml", f"detail-{key}.xml"
            list_digest = _reference(pages[page - 1], listing, "source_url", welfare_api.list_source_url(page, page_size))
            capture_timestamp(pages[page - 1].get("fetched_at"))
            digest = _reference(row, filename, "source_url", welfare_api.detail_source_url(key))
            list_raw, raw = (_read(directory, file, welfare_api.RESPONSE_MAX_BYTES) for file in (listing, filename))
            if hashlib.sha256(list_raw).hexdigest() != list_digest or hashlib.sha256(raw).hexdigest() != digest:
                raise ValueError("복지 API 응답 원본 해시가 수집 기록과 다릅니다.")
            matches = [item for item in welfare_api.parse_list(list_raw, page=page, page_size=page_size)[1]
                       if item["fields"]["servId"] == key]
            if len(matches) != 1:
                raise ValueError("선택한 서비스가 기록된 목록 페이지 원본에 없습니다.")
            stored = _receipt(directory, row["parsed_file"])
            if stored.get("parser_version") != welfare_batch.PARSER_VERSION:
                raise ValueError("다른 파서 버전으로 만든 파싱 결과입니다. 현재 버전으로 다시 수집해 주세요.")
            detail = welfare_api.parse_detail(raw, service_id=key)
            if stored != {"schema_version": welfare_batch.RECORD_SCHEMA, "parser_version": welfare_batch.PARSER_VERSION,
                          "list_sha256": list_digest, "sha256": digest,
                          "record": welfare_batch.service_record(key, page, matches[0], detail)}:
                raise ValueError("복지 API 파싱 결과가 원본과 다릅니다.")
            assets[key] = {
                "raw_asset_path": (relative / filename).as_posix(),
                "raw_sha256": digest,
                "official_url": welfare_api.service_page_url(key),
                "collected_at": capture_timestamp(row.get("fetched_at")),
                "collection_method": "data-go-kr-welfare-api",
            }
        return assets


def _arthall(private_root: Path, name: str, _keys: set[str]) -> dict[str, dict]:
    receipt, records = arthall_batch.read_arthall_batch(private_root, name)
    # 읽기 함수가 파싱된 공연의 파일 이름·원문 주소·해시·수신 시각을 이미 대조했다.
    rows = {row["web_id"]: row for row in receipt["items"]}
    return {key: {"raw_asset_path": (Path(arthall_batch.ARTHALL_SECTION) / name / rows[key]["file"]).as_posix(),
                  "raw_sha256": rows[key]["sha256"], "official_url": rows[key]["source_url"],
                  "collected_at": rows[key]["fetched_at"]} for key in records}


def _with_listing(read, missing: str, listing_method: str):
    """목록에만 있는 문구(행사 접수현황·청년정책 신청기간)의 근거가 남도록 상세(`<번호>`)와 그 목록(`listing-<번호>`)을
    함께 등록하게 한다. 한쪽만 고르면 거부한다."""
    def assets(private_root: Path, name: str, keys: set[str]) -> dict[str, dict]:
        ids = {key.removeprefix("listing-") for key in keys}
        if keys != ids | {f"listing-{key}" for key in ids}:
            raise ValueError(missing)
        found = {}
        for key, asset in read(private_root, name, ids).items():
            found[key] = asset
            found[f"listing-{key}"] = {"raw_asset_path": asset["listing_raw_asset_path"],
                                       "raw_sha256": asset["listing_raw_sha256"], "official_url": asset["listing_url"],
                                       "collected_at": asset["listing_collected_at"], "collection_method": listing_method}
        return found
    return assets


def _reference_page(private_root: Path, name: str, _keys: set[str]) -> dict[str, dict]:
    """이용시간 기준표는 페이지 하나라 원본 키가 기준표 이름(`library-hours`)이다. 수거요일은 쪽마다 원본이 있어
    파싱된 쪽의 번호(`1`…)가 원본 키다."""
    section = reference_tables.REFERENCE_SECTION
    _, receipt = reference_tables.read_reference_capture(private_root / section, name)
    if receipt["page"] == reference_tables.GARBAGE:
        # 2쪽부터는 같은 주소에 POST로 받아 원문 주소로는 쪽을 구분할 수 없다. 그래서 주소 중복 대조에서 빼는 등록
        # 방식을 쓰고, 쪽은 원본 경로·해시로 구분한다.
        return {str(entry["page"]): {"raw_asset_path": (Path(section) / name / entry["file"]).as_posix(),
                                     "raw_sha256": entry["sha256"], "official_url": entry["source_url"],
                                     "collected_at": entry["fetched_at"], "collection_method": GARBAGE_METHOD}
                for entry in receipt["pages"] if entry["status"] == "parsed"}
    return {receipt["page"]: {"raw_asset_path": (Path(section) / name / "page.html").as_posix(),
                              "raw_sha256": receipt["raw"]["sha256"], "official_url": receipt["source_url"],
                              "collected_at": receipt["fetched_at"]}}


LISTING_METHOD = "official-web-library-program-listing"
YOUTH_LISTING_METHOD = "official-web-youth-policy-listing"
GARBAGE_METHOD = "official-web-garbage-schedule"
# 수집기의 읽기 함수가 원본 해시와 현재 파서 결과를 먼저 대조한다. 함수가 돌려준 기록의 원본·주소·수신 시각만 쓴다.
_READ_ARCHIVES = {
    "course": ("official-web-edu-course", edu_course_batch.read_course_batch),
    "program": (library_program_batch.COLLECTION_METHOD, _with_listing(
        library_program_batch.read_program_assets, "도서관 행사는 상세와 그 접수현황 목록 원본(listing-<번호>)을 함께 선택해 주세요.",
        LISTING_METHOD)),
    "gosi": ("official-web-gosi", lambda root, name, _keys: gosi_batch.read_gosi_batch(root, name)),
    "youth": ("official-web-youth-policy", _with_listing(
        lambda root, name, _ids: youth_batch.read_youth_batch(root, name),
        "청년정책은 상세와 그 신청기간 목록 원본(listing-<번호>)을 함께 선택해 주세요.", YOUTH_LISTING_METHOD)),
    "arthall": ("official-web-arthall", _arthall),
    # robots.txt 기록(unavailable 포함)의 허용 판단은 read_sports_batch가 다시 낸다.
    "sports": ("official-web-sports-notice", lambda root, name, _keys: sports_batch.read_sports_batch(root, name)),
    "reference": ("official-web-reference-table", _reference_page),
}
ITEM_METHODS = frozenset(method for method, _ in _READ_ARCHIVES.values())


def _read_assets(private_root: Path, kind: str, name: str, asset_keys: set[str]) -> dict[str, dict]:
    if (not isinstance(asset_keys, set) or not asset_keys or "portal" in asset_keys
            or not all(isinstance(key, str) for key in asset_keys)):
        raise ValueError("선택한 수집 원본 키가 유효하지 않습니다.")
    method, read = _READ_ARCHIVES[kind]
    found = read(private_root, name, asset_keys)
    if not asset_keys <= found.keys():
        raise ValueError("선택한 원본은 파싱이 완료된 수집 기록에 있어야 합니다.")
    return {key: {field: found[key][field] for field in ("raw_asset_path", "raw_sha256", "official_url", "collected_at")}
            | {"collection_method": found[key].get("collection_method", method)} for key in sorted(asset_keys)}


def capture_assets(private_root: Path, archive_kind: str, archive_name: str,
                   asset_keys: set[str]) -> dict[str, dict]:
    """정해진 수집 경로 안의 원본만 읽으며 파일이나 기록을 바꾸지 않는다."""
    if not isinstance(archive_kind, str) or (archive_kind not in _ARCHIVES and archive_kind not in _WEB_ARCHIVES
                                             and archive_kind not in _API_ARCHIVES and archive_kind not in _READ_ARCHIVES
                                             and archive_kind not in ("media", "welfare", "tcs", "gits")):
        raise ValueError("지원하지 않는 수집 기록 종류입니다.")
    if not isinstance(archive_name, str):
        raise ValueError("수집 이름이 유효하지 않습니다.")
    validate_name(archive_name)
    if archive_kind == "welfare":
        return _welfare_assets(private_root, archive_name, asset_keys)
    if archive_kind in _READ_ARCHIVES:
        return _read_assets(private_root, archive_kind, archive_name, asset_keys)
    if not isinstance(asset_keys, set) or not asset_keys or any(
        key != "portal" and not _web_id(key) for key in asset_keys
    ):
        raise ValueError("선택한 수집 원본 키가 유효하지 않습니다.")
    if archive_kind == "media":
        return read_media_assets(private_root, archive_name, asset_keys)
    if archive_kind == "tcs":
        return _tcs_assets(private_root, archive_name, asset_keys)
    if archive_kind == "gits":
        return _gits_assets(private_root, archive_name, asset_keys)
    if archive_kind in _WEB_ARCHIVES:
        return _web_assets(private_root, archive_kind, archive_name, asset_keys)
    if archive_kind in _API_ARCHIVES:
        section, read_snapshot, label, method = _API_ARCHIVES[archive_kind]
        _, receipt = read_snapshot(private_root, archive_name)
        pages = {str(entry["page"]): entry for entry in receipt["responses"]}
        if not asset_keys <= pages.keys():
            raise ValueError(f"선택한 응답 페이지가 {label} 수집 기록에 없습니다.")
        return {
            key: {
                "raw_asset_path": (Path(section) / archive_name / pages[key]["file"]).as_posix(),
                "raw_sha256": pages[key]["sha256"],
                "official_url": pages[key]["source_url"],
                "collected_at": pages[key]["fetched_at"],
                "collection_method": method,
            }
            for key in sorted(asset_keys, key=int)
        }

    section, receipt_file, schema, name_key = _ARCHIVES[archive_kind]
    relative = Path(section) / archive_name
    with open_archive(private_root, relative) as directory:
        receipt = _receipt(directory, receipt_file)
        category = receipt.get("category")
        if (receipt.get("schema_version") != schema or receipt.get(name_key) != archive_name
                or not isinstance(category, str) or category not in SOURCE_PAGES):
            raise ValueError("수집 기록의 규격·이름·분야가 맞지 않습니다.")
        if archive_kind == "single" and (receipt.get("status") != "parsed"
                or receipt.get("parse_error") is not None or not _web_id(receipt.get("web_id"))):
            raise ValueError("단건 수집은 원본을 정상 파싱한 기록이어야 합니다.")
        items = _batch_items(receipt, lambda web_id: detail_url(category, web_id)) if archive_kind == "batch" else {}
        url = SOURCE_PAGES[category][0]
        portal_hash = _reference(receipt.get("portal"), "portal.csv", "catalog_url", url)

        assets = {}
        for key in sorted(asset_keys):
            if key == "portal":
                if "api_snapshot" in receipt["portal"]:
                    raise ValueError("API 비교용 CSV 대신 포털 API 응답 페이지를 선택해 주세요.")
                text, digest = decode_input(_read(directory, "portal.csv", PORTAL_MAX_BYTES),
                                            "포털 CSV", portal_csv=True)
                if digest != portal_hash:
                    raise ValueError("포털 CSV 원본 해시가 수집 기록과 다릅니다.")
                parse_portal(category, text)
                file, official, collected_at = "portal.csv", url, None
            else:
                file, digest, official, collected_at = _web_asset(directory, archive_kind, receipt, items, category, key)
            assets[key] = {
                "raw_asset_path": (relative / file).as_posix(),
                "raw_sha256": digest,
                "official_url": official,
                "collected_at": collected_at,
            }
        return assets
