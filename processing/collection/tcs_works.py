"""경찰청 도시교통정보센터(UTIC) TCS 공사정보 CSV를 운영자가 받은 파일로 비공개 보관한다.

신청해 받은 인증키가 있어야 내려받으므로 자동으로 받지 않는다. 열 배치는 2026-12-01 인증키로 받은 실제 CSV의 머리글
12열을 따르고, 일부 행에만 붙는 13번째 시공사 열을 받는다. 머리글 없는 레퍼런스 예제(13열)도 읽는다. 머리글·예제 모두에
없는 공지여부(anouncePol)는 null이다.
"""

import csv
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

from .__main__ import PORTAL_MAX_BYTES, read_raw
from .capture import (
    CAPTURE_ROOT, bundle_directory, capture_timestamp, open_archive, read_capture_file, read_receipt,
    validate_name, write_new, write_receipt,
)
from .cli import CollectionArguments
from .road_closures import _INVISIBLE, _no_location, unreadable

REFERENCE_URL = "https://www.utic.go.kr/guide/utisRefTCS.do"
APPLY_URL = "https://www.utic.go.kr/guide/newUtisDataWrite.do"
TCS_SECTION = "collection-tcs"
TCS_ROOT = CAPTURE_ROOT.with_name(TCS_SECTION)
SCHEMA = "citizen-tcs-import-v1"
SELECTION_SCHEMA = "tcs-anseong-v1"
PARSER_VERSION = "tcs-csv-parser-v7"
CSV_MAX_BYTES = PORTAL_MAX_BYTES
SELECTION_MAX_BYTES = 8 * CSV_MAX_BYTES  # anseong.json 쓰기·다시 읽기 공통 한도
# 2026-12-01 실제 CSV의 머리글. 시공사(builderName)는 머리글에 없고 일부 행 끝에만 13번째 열로 붙는다.
HEADER = ("seq", "poliCode", "revYear", "revSeq", "poliName", "constFromDate", "constToDate", "constFromTime",
          "constToTime", "constRoad", "trafficControl", "constName")
LAYOUT = (*HEADER, "builderName")
# 레퍼런스 항목표. 시각 두 열은 항목표에 없고 실제 머리글에만 있다.
FIELDS = ("seq", "poliCode", "revYear", "revSeq", "poliName", "constFromDate", "constToDate", "constRoad",
          "trafficControl", "constName", "builderName", "anouncePol")
# 열 밀림을 찾는 모양 검사. 값은 해석하지 않고 빈 값은 허용한다.
_SHAPES = {1: r"[0-9]{4}", 2: r"[0-9]{4}", 3: r"[0-9]{6}", 5: r"[0-9]{8}|", 6: r"[0-9]{8}|", 7: r"[0-9]{4}|",
           8: r"[0-9]{4}|"}
RULE = "constRoad에 '안성시' 포함 또는 poliName이 '안성'(안성경찰서)"
# 시공사(builderName)는 업체 이름이라 판단·검토에 쓰지 않는다.
OTHER_FIELDS = ("constName", "trafficControl")
READ_FIELDS = ("constRoad", "poliName", *OTHER_FIELDS)


def decode_csv(raw: bytes) -> tuple[str, str]:
    """UTF-8(BOM 허용)과 CP949만 받고, 둘 다 읽히는데 글자가 다르면 거부한다."""
    if b"\x00" in raw:
        raise ValueError("TCS CSV에 NUL 바이트가 있습니다(UTF-16 등은 지원하지 않음).")
    bom = raw.startswith(b"\xef\xbb\xbf")
    decoded = {}
    for name in ("utf-8",) if bom else ("utf-8", "cp949"):
        try:
            decoded[name] = raw.removeprefix(b"\xef\xbb\xbf").decode(name)
        except UnicodeDecodeError:
            pass
    if len(decoded) == 2 and decoded["utf-8"] != decoded["cp949"]:
        raise ValueError("TCS CSV가 UTF-8과 CP949 양쪽으로 읽혀 인코딩을 정할 수 없습니다.")
    if not decoded:
        raise ValueError("TCS CSV는 UTF-8 또는 CP949여야 합니다.")
    name = next(iter(decoded))  # 둘 다 같으면(ASCII) utf-8
    return decoded[name], name


def _row(columns: list[str]) -> tuple[dict | None, str | None]:
    if len(columns) not in (len(HEADER), len(LAYOUT)):
        return None, f"열 수가 {len(columns)}개입니다(실제 CSV는 {len(HEADER)}개, 시공사가 붙으면 {len(LAYOUT)}개)."
    for index, shape in _SHAPES.items():
        if re.fullmatch(shape, columns[index], re.ASCII) is None:
            return None, f"{index + 1}번째 열의 형식이 실제 CSV와 다릅니다."
    if columns[0] != "-".join(columns[1:4]):
        return None, "일련번호(seq)가 경찰서코드-등록년도-등록일련번호와 다릅니다."
    fields, unknown = {}, {"anouncePol": "not_in_layout"}
    for name, value in zip(LAYOUT, columns):
        fields[name] = value if value.strip() or _INVISIBLE.search(value) else None  # 제어 문자만 있으면 invisible
        if fields[name] is None:
            unknown[name] = "empty"
    if len(columns) == len(HEADER):
        fields["builderName"], unknown["builderName"] = None, "not_in_row"
    fields["anouncePol"] = None
    return {"columns": columns, "fields": fields, "unknown": unknown}, None


def _unclosed_builder(line: str) -> bool:
    """앞 12열이 온전한 행이고 끝의 시공사 열만 따옴표를 열고 닫지 않은 줄인지 본다(실제 CSV의 깨진 줄 모양)."""
    head, quote, builder = line.rpartition(',"')
    if not quote or not builder or '"' in builder:
        return False
    try:
        columns = next(csv.reader([head], strict=True))
    except csv.Error:
        return False
    return len(columns) == len(HEADER) and _row(columns)[0] is not None


def parse_tcs_csv(text: str) -> tuple[list[dict], list[dict]]:
    """한 줄을 한 행으로 읽는다. 맞지 않는 행은 원문과 사유를 `rejected`에 남긴다.

    실제 CSV에는 시공사 열 따옴표를 닫지 않은 줄이 있다. 따옴표가 줄을 넘는다고 보면 뒤 행들이 한 값으로 묶이므로
    그 모양의 줄만 따로 거부한다. 따옴표 수가 홀수인 다른 줄은 여러 줄 값의 조각일 수 있어 행 경계를 믿을 수 없으므로
    파일 전체를 실패로 남긴다. 여러 줄 값은 닫는 조각이 이 모양일 수 없어 함께 실패한다(실제 CSV에 없었음).
    """
    records, rejected, seen = [], [], set()
    for number, line in enumerate(re.split(r"\r\n|\r|\n", text), 1):
        if line.count('"') % 2:
            if not _unclosed_builder(line):
                raise ValueError(f"TCS CSV {number}행의 따옴표가 닫히지 않아 행 경계를 확인할 수 없습니다.")
            rejected.append({"line": number, "reason": "시공사 열의 따옴표가 닫히지 않았습니다.", "text": line})
            continue
        try:
            columns = next(csv.reader([line], strict=True))
        except csv.Error:
            rejected.append({"line": number, "reason": "따옴표·구분자 형식이 올바르지 않습니다.", "text": line})
            continue
        if number == 1 and columns[:1] == ["seq"]:
            if tuple(columns) != HEADER:
                raise ValueError("TCS CSV 머리글이 실제 CSV(2026-12-01)와 달라 열 순서를 확인할 수 없습니다.")
            continue
        if not columns:
            continue
        record, reason = _row(columns)
        if record is not None and columns[0] in seen:
            record, reason = None, "같은 일련번호(seq)가 앞 행에 있습니다."
        if record is None:
            rejected.append({"line": number, "reason": reason, "columns": columns})
        else:
            seen.add(columns[0])
            records.append({"line": number, **record})
    return records, rejected


def _has(value: str | None, word: str) -> bool:
    return value is not None and word in unicodedata.normalize("NFC", value)


def select_records(records: list[dict]) -> tuple[list, list]:
    matched, review = [], []
    for record in records:
        fields = record["fields"]
        match = {}
        if _has(fields["constRoad"], "안성시"):
            match["constRoad"] = fields["constRoad"]
        if fields["poliName"] is not None and unicodedata.normalize("NFC", fields["poliName"]).strip() == "안성":
            match["poliName"] = fields["poliName"]
        if reason := unreadable(fields, READ_FIELDS):
            review.append({"reason": reason, "record": record,
                           "mentions": [name for name in READ_FIELDS if _has(fields[name], "안성")]})
        elif match:
            matched.append({"match": match, "record": record})
        elif _no_location(fields["constRoad"]) and _no_location(fields["poliName"]):
            # 위치 근거 없는 행을 버리면 안성 행이 조용히 빠질 수 있다.
            review.append({"reason": "blank_location", "record": record,
                           "mentions": [name for name in OTHER_FIELDS if _has(fields[name], "안성")]})
        elif found := [name for name in ("constRoad", "poliName") if _has(fields[name], "안성")]:
            review.append({"reason": "mention", "mentions": found, "record": record})
        elif found := [name for name in OTHER_FIELDS if _has(fields[name], "안성")]:
            review.append({"reason": "other_mention", "mentions": found, "record": record})
    return matched, review


def _date(value: str | None) -> str | None:
    """'20270701' → '2027-07-01'. 모양이 다르면 원문 그대로(해석하지 않는다)."""
    text = (value or "").strip()
    return f"{text[:4]}-{text[4:6]}-{text[6:]}" if re.fullmatch(r"[0-9]{8}", text) else (text or None)


def _clock(value: str | None) -> str | None:
    """'0900' → '09:00'. 모양이 다르면 원문 그대로."""
    text = (value or "").strip()
    return f"{text[:2]}:{text[2:]}" if re.fullmatch(r"[0-9]{4}", text) else (text or None)


# D03 제목·본문이 받지 않는 제어 문자(탭·줄바꿈 포함). 이런 값이 든 행은 자동으로 만들지 않고 사람 검토로 보낸다.
_REVIEW_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_REVIEW_LINES = (("constRoad", "공사 위치", None), ("constFromDate", "공사 시작일", _date),
                 ("constToDate", "공사 종료일", _date), ("constFromTime", "작업 시작 시각", _clock),
                 ("constToTime", "작업 종료 시각", _clock), ("trafficControl", "교통 통제", None),
                 ("poliName", "관할 경찰서", None), ("seq", "공사 일련번호", None))


def _review_parts(fields: dict) -> tuple[str, str] | str:
    """제목·본문, 또는 자동으로 만들 수 없는 사유(no_work_name·not_text·control_character)."""
    values = {}
    for name in ("constName", *(key for key, _, _ in _REVIEW_LINES)):
        value = fields.get(name)
        if value is not None and not isinstance(value, str):
            return "not_text"
        # 앞뒤 탭·줄바꿈도 원문 그대로 검사한다(공백을 떼기 전에 본다).
        if _REVIEW_CONTROL.search(value or ""):
            return "control_character"
        value = (value or "").strip()
        # 한글 채움 문자·폭 없는 문자만 있으면 빈 값이다(겉보기에 빈 제목이 되지 않게).
        values[name] = value if _INVISIBLE.sub("", value).strip() else ""
    if not values["constName"]:
        return "no_work_name"
    lines = [f"공사명: {values['constName']}"]
    for key, label, shape in _REVIEW_LINES:
        if values[key]:
            lines.append(f"{label}: {shape(values[key]) if shape else values[key]}")
    lines.append("출처: UTIC 교통정보센터 공사정보")
    return values["constName"], "\n".join(lines)


def review_text(fields: dict) -> tuple[str, str] | None:
    """선택 행 하나를 D03 검토 입력의 제목·본문으로 만든다. 자동으로 만들 수 없으면 None(사람이 원문으로 검토).

    제목은 공사명(constName) 원문이다. 공사명이 없으면 위치·일련번호로 대신하지 않는다(일련번호 제목이 다시 생긴다).
    본문은 한글 항목명과 원문 값이며, 날짜 8자리·시각 4자리만 모양을 'YYYY-MM-DD'·'HH:MM'으로 바꾸고 다른 모양은
    그대로 둔다. 빈 칸은 줄을 쓰지 않는다(값을 지어내지 않는다). 값이 문자열이 아니거나 제어 문자가 있으면 None이다.
    열 이름·원시 숫자를 그대로 넘기면 AI 정리가 일련번호를 제목으로, 숫자 나열을 일정으로 옮긴다(2026-12-02 확인).
    """
    parts = _review_parts(fields)
    return parts if isinstance(parts, tuple) else None


def review_inputs(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """안성 선택 행(anseong.json의 rows)을 D03 검토 입력으로 만들 수 있는 행과 사람 검토로 보낼 행으로 나눈다.

    만든 행은 {line, seq, title, cleaned_text}, 만들 수 없는 행은 {line, seq, reason}이다. 만들 수 없는 행을
    조용히 빼거나 D03 묶음 전체가 거부되지 않도록 CSV 줄 번호와 사유를 따로 돌려준다. 선택 결과 형식은 바꾸지 않는다.
    """
    built, review = [], []
    for row in rows:
        record = row["record"]
        seq = record["fields"].get("seq")
        parts = _review_parts(record["fields"])
        if isinstance(parts, tuple):
            built.append({"line": record["line"], "seq": seq, "title": parts[0], "cleaned_text": parts[1]})
        else:
            review.append({"line": record["line"], "seq": seq, "reason": parts})
    return built, review


def _selection(raw: bytes) -> tuple[bytes, dict]:
    """원본에서 선택 결과와 기록 요약을 만든다. 디코딩·형식·크기 오류는 ValueError로 알린다."""
    text, encoding = decode_csv(raw)
    records, rejected = parse_tcs_csv(text)
    matched, review = select_records(records)
    document = {"schema_version": SELECTION_SCHEMA, "parser_version": PARSER_VERSION, "rule": RULE,
                "encoding": encoding, "rows": matched, "needs_review": review, "rejected": rejected}
    selection = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(selection) > SELECTION_MAX_BYTES:
        raise ValueError(f"안성 선택 결과가 다시 읽기 한도 {SELECTION_MAX_BYTES}바이트를 넘습니다.")
    return selection, {"file": "anseong.json", "sha256": hashlib.sha256(selection).hexdigest(), "encoding": encoding,
                       "records": len(records), "rows": len(matched), "needs_review": len(review),
                       "rejected": len(rejected)}


def _base() -> dict:
    return {"schema_version": SCHEMA, "parser_version": PARSER_VERSION, "reference_url": REFERENCE_URL,
            "apply_url": APPLY_URL, "source_file": "source.csv"}


def import_tcs(csv_file: Path, name: str, root: Path) -> dict:
    """운영자 CSV를 먼저 그대로 쓰고 `tcs.json`을 마지막에 쓴다. 내려받은 시각은 몰라 들여온 시각만 남긴다."""
    validate_name(name)
    raw = read_raw(csv_file, CSV_MAX_BYTES, "TCS CSV")
    with bundle_directory(root, name) as directory:
        write_new(directory, "source.csv", raw)
        receipt = {**_base(), "import_id": name, "imported_at": datetime.now(UTC).isoformat(),
                   "sha256": hashlib.sha256(raw).hexdigest(), "status": "failed"}
        try:
            selection, receipt["selection"] = _selection(raw)
            write_new(directory, "anseong.json", selection)
            counts = receipt["selection"]
            receipt["status"] = "partial" if counts["rejected"] or not counts["records"] else "complete"
        except ValueError as error:
            receipt["error"] = str(error)
        write_receipt(directory, "tcs.json", receipt)
    return {"import_id": name, "status": receipt["status"],
            **{key: receipt.get("selection", {}).get(key) for key in ("records", "rows", "needs_review", "rejected")}}


def read_tcs_snapshot(private_root: Path, name: str) -> tuple[bytes, dict]:
    """보관한 CSV 원본에서 선택 결과를 다시 만들어 `anseong.json`·기록과 대조한다. 실패 기록은 읽지 않는다."""
    validate_name(name)
    with open_archive(private_root, Path(TCS_SECTION) / name) as directory:
        receipt = read_receipt(directory, "tcs.json")
        if (receipt.get("import_id") != name or receipt.get("status") not in ("complete", "partial")
                or any(receipt.get(key) != value for key, value in _base().items())):
            raise ValueError("TCS CSV 보관 기록을 확인할 수 없습니다.")
        capture_timestamp(receipt.get("imported_at"))
        raw = read_capture_file(directory, "source.csv", CSV_MAX_BYTES)
        if receipt.get("sha256") != hashlib.sha256(raw).hexdigest():
            raise ValueError("TCS CSV 원본 해시가 맞지 않습니다.")
        selection, computed = _selection(raw)
        status = "partial" if computed["rejected"] or not computed["records"] else "complete"
        if (read_capture_file(directory, "anseong.json", SELECTION_MAX_BYTES) != selection
                or receipt.get("selection") != computed or receipt["status"] != status):
            raise ValueError("TCS 안성 선택 결과가 CSV 원본 또는 보관 기록과 다릅니다.")
        return selection, receipt


def main() -> int:
    parser = CollectionArguments(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    try:
        summary = import_tcs(args.csv, args.name, TCS_ROOT)
    except ValueError as error:
        print(f"TCS CSV 보관 실패: {error}", file=sys.stderr)
        return 1
    except OSError:
        print("TCS CSV 원본 또는 보관 기록을 저장할 수 없습니다.", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
