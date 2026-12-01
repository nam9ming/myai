"""안성 행사 알리미 OPEN API(미디어센터 발급) 목록 응답을 쪽 단위 원본과 함께 비공개로 보관한다.

요청 방법은 2026-12-01 받은 연계 가이드(`apiKey`, 기본 JSON)를, 응답 구조와 쪽 이동 인자 `currentPage`는 같은 날
1·2쪽 실제 응답을 따른다. 둘에 없는 구조·성공 코드는 넓혀 추정하지 않고 다르면 원본과 사유를 남기고 멈춘다.
안성시가 직접 내는 행사라 안성 여부는 거르지 않는다.
"""

from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from time import sleep
from urllib.parse import urlencode

from processing.extraction.validation import decode

from .capture import (
    CAPTURE_ROOT, bundle_directory, capture_timestamp, open_archive, read_capture_file, read_receipt,
    validate_name, write_new, write_receipt,
)
from .cli import CollectionArguments
from .official_web import _fetch
from .road_closures import _INVISIBLE, unreadable
from .welfare_api import reject_key_echo

HOST = "www.anseong.go.kr"
PATH = "/api/v1/event/program/list.do"
ENDPOINT = f"https://{HOST}{PATH}"
SERVICE_KEY_ENV = "ANSEONG_EVENT_API_KEY"
EVENT_SECTION = "collection-event-api"
EVENT_ROOT = CAPTURE_ROOT.with_name(EVENT_SECTION)
SCHEMA = "citizen-event-api-snapshot-v1"
SELECTION_SCHEMA = "event-api-items-v1"
PARSER_VERSION = "anseong-event-api-parser-v1"
RESPONSE_MAX_BYTES = 2 * 1024 * 1024
# 실제 응답의 쪽당 건수. 쪽 크기 인자는 가이드에 없어 바꾸지 않는다.
PAGE_SIZE = 20
# 실행마다 요청 40회 이하(일일 한도 1000회).
MAX_PAGES = 40
SELECTION_MAX_BYTES = RESPONSE_MAX_BYTES * MAX_PAGES
ENVELOPE = ("success", "code", "totalCnt", "currentPage", "list")
SUCCESS_CODES = ("RS-00",)
FIELDS = ("IDX", "CATEGORY", "DEPT_ID", "DEPT_NAME", "TITLE", "EVENT_SDATE", "EVENT_EDATE", "EVENT_TIME", "EVENT_PLACE",
          "EVENT_TARGET", "EVENT_FEE", "TEL", "URL", "CONTENTS", "THUMBNAIL", "ATTACH_ID", "IS_DEL", "CREATE_DATE",
          "IS_CHUSEOK", "UPDATE_DATE")
# 실제 5쪽 100건 중 수정된 11건에만 UPDATE_DATE가 있었다. 없는 행사는 missing으로 남는다.
# 시민에게 보일 글자 열. 화면 글자가 원문과 다를 수 있으면 검토로 보낸다.
TEXT_FIELDS = ("TITLE", "EVENT_TIME", "EVENT_PLACE", "EVENT_TARGET", "EVENT_FEE", "CONTENTS")
_KEY = re.compile(r"[A-Za-z0-9_+/=-]{8,256}", re.ASCII)
LABEL = "안성 행사 알리미 API"


def validate_key(key: str) -> str:
    if not isinstance(key, str) or _KEY.fullmatch(key) is None:
        raise ValueError(f"{SERVICE_KEY_ENV}에 미디어센터가 발급한 안성 행사 알리미 인증 키를 설정해 주세요.")
    return key


def _page(page: int) -> int:
    if type(page) is not int or not 1 <= page <= 10_000:
        raise ValueError("쪽 번호는 1 이상의 정수여야 합니다.")
    return page


def source_url(page: int) -> str:
    """키를 뺀 요청 주소. 수집 기록에 쓴다."""
    return f"{ENDPOINT}?{urlencode({'currentPage': _page(page)})}"


def fetch_page(page: int, key: str) -> bytes:
    raw = _fetch("GET", f"{PATH}?{urlencode({'apiKey': validate_key(key), 'currentPage': _page(page)})}", None,
                 RESPONSE_MAX_BYTES, host=HOST, source=LABEL)
    reject_key_echo(raw, key, source=LABEL, error=ValueError)
    return raw


def _label(value: object) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(value))[:120]


def parse_page(raw: bytes, page: int) -> tuple[int, list[dict]]:
    """전체 건수와 항목. 값은 원문 그대로, 없거나 공백뿐이면 null과 사유를 남긴다."""
    try:
        document = decode(raw, "input", max_bytes=RESPONSE_MAX_BYTES)
    except ValueError:
        raise ValueError(f"{LABEL} 응답을 UTF-8 JSON으로 읽을 수 없습니다.") from None
    if not isinstance(document, dict) or set(document) != set(ENVELOPE) or not isinstance(document["list"], list):
        raise ValueError(f"{LABEL} 응답 구조가 실제 응답과 다릅니다.")
    if document["success"] is not True or document["code"] not in SUCCESS_CODES:
        raise ValueError(f"{LABEL} 결과가 성공이 아닙니다({_label(document['success'])}: {_label(document['code'])}).")
    total = document["totalCnt"]
    if type(total) is not int or total < 0 or document["currentPage"] != page or type(document["currentPage"]) is not int:
        raise ValueError(f"{LABEL} 응답의 전체 건수 또는 쪽 번호가 요청과 맞지 않습니다.")
    rows = document["list"]
    if len(rows) != max(0, min(PAGE_SIZE, total - (page - 1) * PAGE_SIZE)):
        raise ValueError(f"{LABEL} 응답의 항목 수가 전체 건수·쪽과 맞지 않습니다.")
    items = []
    for row in rows:
        if not isinstance(row, dict) or any(not (value is None or type(value) in (str, int)) for value in row.values()):
            raise ValueError(f"{LABEL} 응답 항목에 지원하지 않는 값 형식이 있습니다.")
        if type(row.get("IDX")) is not int or row["IDX"] < 1:
            raise ValueError(f"{LABEL} 응답 항목의 행사 번호(IDX)가 양의 정수가 아닙니다.")
        fields, unknown = {}, {}
        for name in FIELDS:
            value = row.get(name)
            blank = value is None or (isinstance(value, str) and not value.strip() and not _INVISIBLE.search(value))
            fields[name] = None if blank else value
            if blank:
                unknown[name] = "missing" if name not in row else "empty"
        undocumented = {name: value for name, value in row.items() if name not in FIELDS}
        items.append({"fields": fields, "unknown": unknown, "undocumented": undocumented})
    return total, items


def select_items(page: int, items: list[dict], rows: list, review: list) -> None:
    """삭제 표시(IS_DEL이 N이 아님)와 화면 글자가 원문과 다를 수 있는 항목은 검토로 넘긴다."""
    for position, item in enumerate(items, 1):
        place = {"page": page, "position": position}
        if reason := unreadable(item["fields"], TEXT_FIELDS):
            review.append({**place, "reason": reason, "record": item})
        elif item["fields"]["IS_DEL"] != "N":
            review.append({**place, "reason": "deleted_flag", "record": item})
        else:
            rows.append({**place, "record": item})


def _selection(rows: list, review: list) -> tuple[bytes, dict]:
    document = {"schema_version": SELECTION_SCHEMA, "parser_version": PARSER_VERSION, "rows": rows,
                "needs_review": review}
    raw = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(raw) > SELECTION_MAX_BYTES:
        raise ValueError(f"행사 선택 결과가 다시 읽기 한도 {SELECTION_MAX_BYTES}바이트를 넘어 저장하지 않습니다.")
    return raw, {"file": "events.json", "sha256": hashlib.sha256(raw).hexdigest(), "rows": len(rows),
                 "needs_review": len(review)}


def _base(start: int) -> dict:
    return {"schema_version": SCHEMA, "parser_version": PARSER_VERSION, "endpoint": ENDPOINT, "start_page": start,
            "page_size": PAGE_SIZE}


def _read(raw: bytes, page: int, total: int | None, seen: set[int], rows: list, review: list) -> tuple[int, int]:
    found, items = parse_page(raw, page)
    if total is not None and found != total:
        raise ValueError(f"{LABEL} 조회 중 전체 건수가 달라졌습니다. 쪽이 밀려 행사가 빠질 수 있어 다시 수집해 주세요.")
    # 새 행사가 등록되면 쪽이 밀려 앞 쪽 행사가 다시 온다(행사 번호 내림차순).
    numbers = [item["fields"]["IDX"] for item in items]
    if len(set(numbers)) != len(numbers) or seen & set(numbers):
        raise ValueError(f"{LABEL}가 같은 행사 번호를 다시 보냈습니다. 빠진 행사가 있을 수 있어 다시 수집해 주세요.")
    seen |= set(numbers)
    select_items(page, items, rows, review)
    return found, len(items)


def collect_events(name: str, root: Path, key: str, *, start: int = 1, max_pages: int = 5) -> dict:
    """쪽 원본을 먼저 쓰고 `event_api.json`을 마지막에 쓴다. 키는 요청에만 쓴다. 남은 쪽이 있으면 `partial`이다."""
    validate_name(name)
    validate_key(key)
    _page(start)
    if type(max_pages) is not int or not 1 <= max_pages <= MAX_PAGES:
        raise ValueError(f"쪽 수는 1~{MAX_PAGES}이어야 합니다.")
    pages, rows, review, seen = [], [], [], set()
    total = None
    received = 0
    result = {"snapshot_id": name, "status": "failed", "pages": 0, "items": 0}
    with bundle_directory(root, name) as directory:
        receipt = {**_base(start), "responses": pages}
        try:
            for page in range(start, start + max_pages):
                if page > start:
                    sleep(1.5)
                raw = fetch_page(page, key)
                filename = f"page-{page}.json"
                write_new(directory, filename, raw)
                entry = {"page": page, "file": filename, "source_url": source_url(page),
                         "fetched_at": datetime.now(UTC).isoformat(), "sha256": hashlib.sha256(raw).hexdigest()}
                pages.append(entry)
                total, entry["items"] = _read(raw, page, total, seen, rows, review)
                received += entry["items"]
                # 마지막 쪽이 꽉 차도 전체 건수에 닿으면 빈 다음 쪽을 요청하지 않는다.
                if entry["items"] < PAGE_SIZE or (page - 1) * PAGE_SIZE + entry["items"] >= total:
                    break
            selection, receipt["selection"] = _selection(rows, review)
            write_new(directory, "events.json", selection)
            receipt["total"] = total
            last = (start - 1) * PAGE_SIZE + received
            result["status"] = "complete" if start == 1 and last == total else "partial"
        except ValueError as error:
            receipt["error"] = str(error)
        result.update(pages=len(pages), items=received)
        write_receipt(directory, "event_api.json", {**receipt, **result})
    return result


def read_event_snapshot(private_root: Path, name: str) -> tuple[bytes, dict]:
    """보관한 쪽 원본을 다시 검증·선택해 `events.json`과 기록을 대조한다. 실패 기록은 읽지 않는다."""
    validate_name(name)
    with open_archive(private_root, Path(EVENT_SECTION) / name) as directory:
        receipt = read_receipt(directory, "event_api.json")
        start, responses = receipt.get("start_page"), receipt.get("responses")
        if (receipt.get("snapshot_id") != name or receipt.get("status") not in ("complete", "partial")
                or type(start) is not int or any(receipt.get(k) != v for k, v in _base(_page(start)).items())
                or not isinstance(responses, list) or not 1 <= len(responses) <= MAX_PAGES):
            raise ValueError(f"완료된 {LABEL} 수집 기록을 확인할 수 없습니다.")
        rows, review, seen = [], [], set()
        total = None
        received = 0
        for page, entry in enumerate(responses, start):
            filename = f"page-{page}.json"
            if (not isinstance(entry, dict) or entry.get("page") != page or entry.get("file") != filename
                    or entry.get("source_url") != source_url(page)):
                raise ValueError(f"{LABEL} 수집 기록의 쪽이 맞지 않습니다.")
            capture_timestamp(entry.get("fetched_at"))
            raw = read_capture_file(directory, filename, RESPONSE_MAX_BYTES)
            if entry.get("sha256") != hashlib.sha256(raw).hexdigest():
                raise ValueError(f"{LABEL} 응답 원본 해시가 맞지 않습니다.")
            total, count = _read(raw, page, total, seen, rows, review)
            if entry.get("items") != count:
                raise ValueError(f"{LABEL} 수집 기록의 쪽 건수가 맞지 않습니다.")
            received += count
        status = "complete" if start == 1 and received == total else "partial"
        if (receipt.get("items") != received or receipt.get("pages") != len(responses)
                or receipt.get("total") != total or receipt["status"] != status):
            raise ValueError(f"{LABEL} 수집 기록의 건수가 맞지 않습니다.")
        selection, computed = _selection(rows, review)
        if (read_capture_file(directory, "events.json", SELECTION_MAX_BYTES) != selection
                or receipt.get("selection") != computed):
            raise ValueError(f"{LABEL} 선택 결과가 응답 원본 또는 수집 기록과 다릅니다.")
        return selection, receipt


def main() -> int:
    parser = CollectionArguments(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--start-page", type=int, default=1)
    parser.add_argument("--max-pages", type=int, default=5)
    args = parser.parse_args()
    try:
        summary = collect_events(args.name, EVENT_ROOT, os.environ.get(SERVICE_KEY_ENV, ""),
                                 start=args.start_page, max_pages=args.max_pages)
    except ValueError as error:
        print(f"{LABEL} 수집 실패: {error}", file=sys.stderr)
        return 1
    except OSError:
        print(f"{LABEL} 원본 또는 완료 기록을 저장할 수 없습니다.", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
