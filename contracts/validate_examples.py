"""Check cross-file consistency of synthetic interface examples (stdlib only)."""
from pathlib import Path
import hashlib
import json
import re
import traceback
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

# 첨부 근거 제안(citizen-attachment-evidence.md)의 예제. 기존 상세 예제는 첨부 정보가 없는 기존 공개본 역할을 한다.
ATTACHMENT_EXAMPLES = ["citizen-attachment-namphung", "citizen-attachment-partial", "citizen-attachment-forms", "citizen-attachment-conflict"]
CITIZEN_FACTS = ("application_period occurrences regions locations residency_requirement target eligibility "
                 "application_method preparation cost recruitment lifecycle").split()
ATTACHMENT_KEYS = {"parent_document_version_id", "position", "file_name", "official_url", "file_sha256",
                   "document_version_id", "role", "read_status", "disclosure", "status_reason"}
PLACE_PURPOSES = {"event_venue", "project_area", "application_office", "submission"}
MAP_PURPOSES = {"event_venue", "project_area"}  # 지도 핀·동네 필터에 쓰는 장소 용도. 제출처·접수처는 상세에만.
# 공개 응답에 남기지 않는 세션·서명·일회성·인증·서버 내부 경로 query 키(이름 일부만 맞아도 거부).
UNSAFE_QUERY_PARTS = ("token", "sig", "session", "expire", "auth", "credential", "secret", "password", "key",
                      "file_path", "file_nm")
PRIVATE = re.compile(r"01[016-9]-?\d{3,4}-?\d{4}|\d{6}-?[1-4]\d{6}|[\w.+-]+@[\w-]+\.[\w.]+")  # 휴대전화·주민번호·전자우편
QUOTE_LIMIT, NOTICE_QUOTE_LIMIT, NOTE_LIMIT = 300, 2000, 200  # 첨부 인용 1개·공지별 첨부 인용 합·설명 문구(code point)
FULL_DATE = re.compile(r"(?<!\d)(?:(20\d\d)\s*(?:[.-]|년)\s*(\d{1,2})\s*(?:[.-]|월)\s*(\d{1,2})|((?:19|20)\d\d)(\d\d)(\d\d))(?!\d)")


def missing_text(field, attachments):
    """not_stated 사실의 화면 문구. 제안서의 '확인 필요'와 '미기재' 결정 규칙과 같다."""
    if field["knowledge"] != "not_stated":
        return None
    if attachments is None:  # 첨부 정보가 없는 기존 공개본: 지금 화면 문구를 유지한다.
        return "확인한 자료에 미기재(첨부 확인 여부 모름)"
    complete = all(a["read_status"] == "read" and a["disclosure"] == "public" for a in attachments)
    return "확인한 자료에 미기재" if complete else "첨부파일 확인 필요"


def last_date(notice):
    """프런트 citizenLastDate(dates.dart)의 '신청 기간·진행 일정 known 값 중 가장 늦은 날'."""
    # shortcut: 연·월·일을 모두 적은 날짜만 읽는 축약판이다. 연도 없는 월·일·열린 끝·'N일간'은 옮기지 않았으므로
    # 그런 표기를 예제에 넣으면 dates.dart 시험과 함께 맞춘다.
    texts = []
    for name in ["application_period", "occurrences"]:
        field = notice[name]
        if field["knowledge"] == "known":
            texts += field["value"] if type(field["value"]) is list else [field["value"]]
    return max([day for text in texts for day in full_dates(text)], default=None)


def full_dates(text):
    """'2026. 12. 12.'·'2026년 12월 31일'·'2026-12-03'·'20311231'(dates.dart의 fy·cy 갈래)."""
    days = []
    for match in FULL_DATE.finditer(text):
        y, m, d = match.group(1, 2, 3) if match.group(1) else match.group(4, 5, 6)
        try:
            days.append(datetime(int(y), int(m), int(d)).date())
        except ValueError:
            pass
    return days


def public_text(value, limit):
    return value is None or type(value) is str and value.strip() and len(value) <= limit and not PRIVATE.search(value)


def public_url(url):
    """Java(ReviewedImportReader·CitizenPublicationContent.source)와 같이 8192자 이하 http(s)·host 필수·사용자 정보 금지.
    공백·제어 문자(URI.create 거부), 경로 매개변수(;jsessionid), 위험한 query 키 이름도 거부한다."""
    # shortcut: query는 키 이름 부분 일치로만 거른다. 재접근 확인은 비공개 검토 기록이 맡고, 새 서명 방식이 나오면 목록에 더한다.
    if url is None:
        return True
    if type(url) is not str or len(url) > 8192 or re.search(r"[\s\x00-\x1f\x7f]", url):
        return False
    try:
        parts = urlsplit(url)
        keys = [key.lower() for key, _ in parse_qsl(parts.query, keep_blank_values=True)]
        host = parts.hostname
    except ValueError:
        return False
    return (parts.scheme in {"http", "https"} and bool(host) and "@" not in parts.netloc and ";" not in parts.path
            and not any(word in key for key in keys for word in UNSAFE_QUERY_PARTS))


def check_fact(value, evidence_ids, name=None, purpose_required=False):
    base = {"value", "knowledge", "evidence_ids", "reason"}
    extra = {"purpose", "check_note"} | ({"place_purposes"} if name == "locations" else set())
    assert base <= set(value) <= base | extra
    assert value["knowledge"] in {"known", "not_stated", "ambiguous", "not_applicable"}
    assert set(value["evidence_ids"]) <= evidence_ids
    if value["knowledge"] == "known":
        assert value["value"] is not None and value["evidence_ids"]
    else:
        assert value["value"] is None and value["reason"]
    assert public_text(value.get("purpose"), 100) and public_text(value.get("check_note"), NOTE_LIMIT)
    assert not purpose_required or value.get("purpose")
    assert not value.get("check_note") or value["knowledge"] == "known"
    if "place_purposes" in value:  # 장소 값마다 용도 코드 하나
        assert type(value["place_purposes"]) is list and all(type(code) is str for code in value["place_purposes"])
        values = value["value"] if type(value["value"]) is list else [value["value"]]
        assert value["knowledge"] == "known" and len(value["place_purposes"]) == len(values)
        assert set(value["place_purposes"]) <= PLACE_PURPOSES


def check_locator(locator):
    assert set(locator) == {"kind", "item", "page", "table", "row", "column", "image"}
    assert locator["kind"] in {"text", "table_cell", "image"}
    assert locator["item"] is None or type(locator["item"]) is str and locator["item"].strip()
    for key in ["page", "table", "row", "column", "image"]:
        assert locator[key] is None or type(locator[key]) is int and locator[key] >= 1
    cell = [locator["table"], locator["row"], locator["column"]]
    assert None not in cell if locator["kind"] == "table_cell" else cell == [None, None, None]
    assert (locator["image"] is not None) == (locator["kind"] == "image")


def check_attachment_notice(notice, sources, texts, legacy_keys, hidden=frozenset()):
    """첨부 제안 키가 생략·null·배열인 공개 notice(현행·이력) 하나를 검사하고 근거 사전을 돌려준다.
    hidden은 비공개 검토본에서 공개 제한 첨부에 연결된 D03 버전이다."""
    assert legacy_keys <= set(notice) <= legacy_keys | {"attachments", "other_periods"}
    attachments = notice.get("attachments")
    periods = notice.get("other_periods")
    assert attachments is None or type(attachments) is list
    assert periods is None or type(periods) is list
    refs = {source["document_version_id"]: source for source in sources}
    assert list(refs) == sorted(refs) and set(refs) == set(notice["source_version_ids"])
    for version, source in refs.items():
        assert source["text_sha256"] == texts[version]["text_sha256"] and public_url(source["official_url"])
    attached, slots = {}, set()
    for item in attachments or []:
        assert set(item) == ATTACHMENT_KEYS and item["parent_document_version_id"] in refs
        assert type(item["position"]) is int and item["position"] >= 1
        assert (item["parent_document_version_id"], item["position"]) not in slots
        slots.add((item["parent_document_version_id"], item["position"]))
        assert item["role"] in {"notice", "form", "other", "unknown"}
        assert item["read_status"] in {"read", "partial", "failed", "unread"}
        assert item["disclosure"] in {"public", "restricted"}
        public = item["disclosure"] == "public"
        assert (item["status_reason"] is None) == (item["read_status"] == "read" and public)
        assert public_text(item["status_reason"], NOTE_LIMIT) and public_text(item["file_name"], 255)
        assert item["file_name"] is not None or not public  # 파일명은 공개 가능할 때만
        assert item["file_sha256"] is None or re.fullmatch("[0-9a-f]{64}", item["file_sha256"])
        assert public_url(item["official_url"])
        if not public:  # 공개 제한 첨부는 허용된 메타데이터만. 문서·인용은 sources·links·evidence에 없다.
            assert item["official_url"] is None and item["file_sha256"] is None
        readable = item["read_status"] in {"read", "partial"} and public
        assert (item["document_version_id"] is not None) == readable
        if readable:  # 판독한 첨부는 별도 문서 버전으로 출처에 들어가고 받은 파일 hash가 있다.
            assert item["file_sha256"] and item["document_version_id"] in refs and item["document_version_id"] not in attached
            # 첨부 문서의 출처 주소는 공식 공고 상세(부모 문서)로 연결한다.
            assert refs[item["document_version_id"]]["official_url"] == refs[item["parent_document_version_id"]]["official_url"]
            attached[item["document_version_id"]] = item
    assert not set(attached) & {item["parent_document_version_id"] for item in attachments or []}
    evidence, attachment_quotes = {}, 0
    for item in notice["evidence"]:
        base = {"evidence_id", "document_version_id", "block_id", "quote", "start_char", "end_char", "text_sha256"}
        assert base <= set(item) <= base | {"locator"} and item["evidence_id"] not in evidence
        evidence[item["evidence_id"]] = item
        doc = texts[item["document_version_id"]]
        assert item["document_version_id"] in refs and item["text_sha256"] == doc["text_sha256"]
        block = next(b["text"] for b in doc["block_index"] if b["block_id"] == item["block_id"])
        start, end = item["start_char"], item["end_char"]
        assert type(start) is int and type(end) is int and 0 <= start < end <= len(block)  # Java도 범위 밖을 거부한다
        assert block[start:end] == item["quote"]
        if item["document_version_id"] in attached:  # 첨부 근거: 위치 필수, 길이·개인정보 기준
            assert item.get("locator") is not None and public_text(item["quote"], QUOTE_LIMIT)
            attachment_quotes += len(item["quote"])
        if item.get("locator") is not None:
            check_locator(item["locator"])
    assert attachment_quotes <= NOTICE_QUOTE_LIMIT
    # 공개 제한 문서는 출처·인용(그리고 인용에 기대는 사실 참조)에서 모두 빠져야 한다.
    assert not hidden & (set(refs) | {item["document_version_id"] for item in notice["evidence"]})
    for name in CITIZEN_FACTS:
        check_fact(notice[name], set(evidence), name)
    for period in periods or []:
        check_fact(period, set(evidence), purpose_required=True)
        assert period["knowledge"] in {"known", "ambiguous"}
    locations = notice["locations"]
    if "attachments" in notice and locations["knowledge"] == "known":  # 새 계약의 장소는 용도 코드 필수
        assert "place_purposes" in locations
        if re.search("제출|접수|열람", locations.get("purpose") or ""):  # 제출처·접수처 코드 누락 거부
            assert set(locations["place_purposes"]) & {"submission", "application_office"}
    forms = {version for version, item in attached.items() if item["role"] == "form"}
    for value in [notice[name] for name in CITIZEN_FACTS] + (periods or []):
        if value["knowledge"] == "known":  # 빈 서식의 예시 날짜·빈칸은 사실값 근거가 아니다.
            assert not {evidence[i]["document_version_id"] for i in value["evidence_ids"]} & forms
    document_of = {version: source["document_id"] for version, source in refs.items()}
    links = {link["document_id"]: link for link in notice["document_links"]}
    assert len(links) == len(notice["document_links"]) and set(links) == set(document_of.values())
    for link in links.values():
        assert link["role"] in {"original", "correction", "cancellation", "repost"} and link["evidence_ids"]
        assert all(document_of[evidence[i]["document_version_id"]] == link["document_id"] for i in link["evidence_ids"])
    return evidence


def check_attachment_examples(data, legacy_documents):
    fixture = data["citizen-attachment-sources"]
    texts = {doc["document_version_id"]: doc for doc in fixture["documents"]}
    for doc in texts.values():
        assert hashlib.sha256(doc["cleaned_text"].encode("utf-8")).hexdigest() == doc["text_sha256"]
        assert all(block["text"] in doc["cleaned_text"] for block in doc["block_index"])
    texts.update(legacy_documents)
    legacy_detail = data["citizen-detail-response"]["data"]
    legacy = legacy_detail["notice"]
    legacy_keys = set(legacy)
    assert not {"attachments", "other_periods"} & legacy_keys
    # 기존 공개본과 새 키의 세 형태: 키 생략·명시적 null은 기존 문구, []는 첨부 없음 확인.
    for variant, expected in [("omit", "확인한 자료에 미기재(첨부 확인 여부 모름)"), (None, "확인한 자료에 미기재(첨부 확인 여부 모름)"),
                              ([], "확인한 자료에 미기재")]:
        notice = json.loads(json.dumps(legacy))
        if variant != "omit":  # 새 계약 notice: 첨부 키가 있으면 장소 용도 코드도 있다.
            notice["attachments"], notice["other_periods"] = variant, variant
            notice["locations"]["place_purposes"] = ["event_venue"]
        check_attachment_notice(notice, legacy_detail["sources"], texts, legacy_keys)
        assert missing_text(notice["cost"], notice.get("attachments")) == expected
        assert last_date(notice) == last_date(legacy)
    notices = {}
    for name in ATTACHMENT_EXAMPLES:
        envelope = data[name]
        assert set(envelope) == {"schema_version", "snapshot_id", "generated_at", "data"}
        assert envelope["schema_version"] == "citizen-api-v1" and str(UUID(envelope["snapshot_id"])) == envelope["snapshot_id"]
        assert set(envelope["data"]) == {"created_at", "data_kind", "mode", "timezone", "notice", "sources", "history"}
        notice, sources = envelope["data"]["notice"], envelope["data"]["sources"]
        assert set(notice) == legacy_keys | {"attachments", "other_periods"}
        for source in sources:
            assert set(source) == set(legacy_detail["sources"][0])
        review = fixture["review_attachments"][name]
        hidden = {r["document_version_id"] for r in review if r["disclosure"] == "restricted" and r["document_version_id"]}
        assert hidden <= set(texts)  # 비공개 검토본은 공개 제한 첨부와 D03 버전의 연결을 보존한다
        notices[name] = notice, check_attachment_notice(notice, sources, texts, legacy_keys, hidden)
        assert len(review) == len(notice["attachments"])
        for r, a in zip(review, notice["attachments"]):
            if r["disclosure"] == "public":
                assert a == r
            else:  # 공개본은 허용된 메타데이터만, 파일명은 공개 가능할 때만
                assert a == {**r, "file_name": a["file_name"], "official_url": None, "file_sha256": None, "document_version_id": None}
                assert a["file_name"] in {r["file_name"], None}
        entries = envelope["data"]["history"]["entries"]
        assert entries[0]["after"] == {"notice": notice, "sources": sources}
        for entry in entries:  # 상세는 과거 공개 상태도 그대로 반환하므로 같은 공개 기준을 적용한다
            for state in [entry["before"], entry["after"]]:
                if state is not None:
                    check_attachment_notice(state["notice"], state["sources"], texts, legacy_keys, hidden)

    def items(notice_evidence, field):
        notice, evidence = notice_evidence
        return {(evidence[i].get("locator") or {}).get("item") for i in field["evidence_ids"]}

    namphung = notices["citizen-attachment-namphung"]
    notice = namphung[0]
    assert notice["event_id"] == "00505ed0-15f9-5a31-b7ab-684aa9b6d60b"
    attachment = notice["attachments"][0]
    assert attachment["file_name"] == "주민공고문(남풍저수지).hwpx" and attachment["read_status"] == "read"
    assert attachment["official_url"] is None  # 재접근을 확인하지 못한 직접 내려받기 주소는 싣지 않는다
    period = notice["application_period"]
    assert "2026. 11. 28. ~ 2026. 12. 12." in period["value"] and "의견서 제출" in period["purpose"] and "4" in items(namphung, period)
    places = notice["locations"]
    assert places["value"] == "안성시청 제1별관 2층 건설관리과" and "5" in items(namphung, places)
    assert places["place_purposes"] == ["submission"] and not set(places["place_purposes"]) & MAP_PURPOSES
    regions = notice["regions"]
    assert "보개면 남풍리 580번지 일원" in regions["value"] and {None, "2"} <= items(namphung, regions)
    assert "산15-4" in regions["check_note"]
    use = [p for p in notice["other_periods"] if p["purpose"] == "시설 사용 기간"]
    assert len(use) == 1 and "3" in items(namphung, use[0])
    end = datetime(2031, 12, 31).date()
    assert full_dates(use[0]["value"]) == [end]
    # 프런트 '지난 소식 숨김'(lastDate가 오늘보다 앞이면 숨김): 시설 사용 기간은 계산에 들어가지 않는다.
    assert last_date(notice) == datetime(2026, 12, 12).date()
    assert not last_date(notice) < datetime(2026, 12, 12).date() and last_date(notice) < datetime(2026, 12, 13).date()
    for other, _ in notices.values():
        assert last_date(other) is None or last_date(other) < end
    assert missing_text(notice["cost"], notice["attachments"]) == "확인한 자료에 미기재"
    partial = notices["citizen-attachment-partial"][0]
    assert missing_text(partial["cost"], partial["attachments"]) == "첨부파일 확인 필요"
    assert partial["application_method"]["knowledge"] == "ambiguous" and partial["application_period"]["knowledge"] == "known"
    assert {a["read_status"] for a in partial["attachments"]} == {"read", "partial", "failed", "unread"}
    assert [a["disclosure"] for a in partial["attachments"]].count("restricted") == 1
    forms = notices["citizen-attachment-forms"][0]
    assert missing_text(forms["cost"], forms["attachments"]) == "확인한 자료에 미기재"
    assert [a["role"] for a in forms["attachments"]].count("form") == 2
    assert forms["locations"]["place_purposes"] == ["event_venue", "application_office"]
    # 공개 제한 첨부가 하나라도 있으면 '미기재'를 확정하지 않는다.
    restricted = json.loads(json.dumps(forms))
    restricted["attachments"].append({**partial["attachments"][3], "parent_document_version_id": forms["source_version_ids"][0], "position": 4})
    check_attachment_notice(restricted, data["citizen-attachment-forms"]["data"]["sources"], texts, legacy_keys)
    assert missing_text(restricted["cost"], restricted["attachments"]) == "첨부파일 확인 필요"
    conflict, conflict_evidence = notices["citizen-attachment-conflict"]
    disputed = conflict["application_period"]
    assert disputed["knowledge"] == "ambiguous" and conflict["relations"][0]["type"] == "corrects"
    assert len({conflict_evidence[i]["document_version_id"] for i in disputed["evidence_ids"]}) >= 2


def _notice(data, name):
    return data[f"citizen-attachment-{name}"]["data"]["notice"]


def _set_fact(name, field, value, evidence):
    return lambda data: _notice(data, name).__setitem__(field, {"value": value, "knowledge": "known", "evidence_ids": evidence, "reason": None})


def _leak_restricted(data):
    """공개 제한 문서(비공개 검토본에만 연결)를 공개 출처·문서 연결·인용에 남긴다."""
    envelope = data["citizen-attachment-partial"]["data"]
    doc = next(d for d in data["citizen-attachment-sources"]["documents"] if d["document_version_id"].endswith("000000000042"))
    leaked = {**envelope["sources"][0], "document_id": "40000000-0000-4000-8000-000000000041",
              "document_version_id": doc["document_version_id"], "title": "참가자명단(합성).hwp", "text_sha256": doc["text_sha256"]}
    leaked["checks"] = [{**check, "text_sha256": doc["text_sha256"]} for check in leaked["checks"]]
    envelope["sources"] = sorted(envelope["sources"] + [leaked], key=lambda s: s["document_version_id"])
    notice = envelope["notice"]
    notice["source_version_ids"].append(doc["document_version_id"])
    notice["document_links"].append({"document_id": leaked["document_id"], "role": "original", "evidence_ids": ["leak"]})
    block, quote = doc["block_index"][0]["text"], "가상참가자 1"
    notice["evidence"].append({"evidence_id": "leak", "document_version_id": doc["document_version_id"], "block_id": "list",
                               "quote": quote, "start_char": block.index(quote), "end_char": block.index(quote) + len(quote),
                               "text_sha256": doc["text_sha256"]})


def _history_private(data):
    """공개 이력의 before에 개인정보가 든 과거 공개 상태를 넣는다."""
    detail = data["citizen-attachment-namphung"]["data"]
    before = json.loads(json.dumps({"notice": detail["notice"], "sources": detail["sources"]}))
    before["notice"]["regions"]["check_note"] = "담당자 010-1234-5678에게 확인이 필요합니다."
    detail["history"]["entries"].append({"kind": "changed", "snapshot_id": data["citizen-attachment-namphung"]["snapshot_id"],
                                         "published_at": detail["created_at"], "action": "publish", "before": before,
                                         "after": {"notice": detail["notice"], "sources": detail["sources"]}})


def _attachment(name, index, key, value):
    return lambda data: _notice(data, name)["attachments"][index].__setitem__(key, value)


EMINWON = "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?user_file_nm=a.hwpx&sys_file_nm=b.hwpx&file_path=/ntishome/x"
# 부정 사례: (이름, 변형, 실패해야 하는 assert 줄의 일부). 다른 이유로 실패하면 자체 시험이 실패한다.
NEGATIVE_CASES = [
    ("시설 사용 기간을 진행 일정에", _set_fact("namphung", "occurrences", "사용개시일로부터 2031년 12월 31일까지", ["att1-item3"]),
     "last_date(notice) == datetime(2026, 12, 12)"),
    ("YYYYMMDD 2031 종료일을 진행 일정에", _set_fact("namphung", "occurrences", "20311231", ["att1-item3"]),
     "last_date(notice) == datetime(2026, 12, 12)"),
    ("시설 사용 종료일 틀림", lambda d: _notice(d, "namphung")["other_periods"][0].__setitem__("value", "사용개시일로부터 2031년 12월 30일까지"),
     "full_dates(use[0][\"value\"]) == [end]"),
    ("직접 내려받기 주소", _attachment("namphung", 0, "official_url", EMINWON), "public_url(item[\"official_url\"])"),
    ("서비스 키 주소", _attachment("partial", 0, "official_url", "https://example.org/files/1?serviceKey=abc"),
     "public_url(item[\"official_url\"])"),
    ("사용자 정보 주소", lambda d: d["citizen-attachment-conflict"]["data"]["sources"][0].__setitem__(
        "official_url", "https://user:pw@example.org/synthetic-attachment"), "public_url(source[\"official_url\"])"),
    ("공백 든 주소", _attachment("partial", 0, "official_url", "https://example.org/files/1 2"), "public_url(item[\"official_url\"])"),
    ("장소 용도 생략", lambda d: _notice(d, "namphung")["locations"].pop("place_purposes"), "\"place_purposes\" in locations"),
    ("장소 용도 객체", lambda d: _notice(d, "namphung")["locations"].__setitem__("place_purposes", {"0": "submission"}),
     "type(value[\"place_purposes\"]) is list"),
    ("제출처를 행사장 코드로", lambda d: _notice(d, "namphung")["locations"].__setitem__("place_purposes", ["event_venue"]),
     "{\"submission\", \"application_office\"}"),
    ("장소 용도 개수 틀림", lambda d: _notice(d, "forms")["locations"].__setitem__("place_purposes", ["event_venue"]),
     "len(value[\"place_purposes\"]) == len(values)"),
    ("첨부 근거 위치 누락", lambda d: _notice(d, "namphung")["evidence"][1].pop("locator"), "item.get(\"locator\") is not None"),
    ("인용 끝이 블록 밖", lambda d: _notice(d, "namphung")["evidence"][4].__setitem__("end_char", 999), "0 <= start < end <= len(block)"),
    ("제한 첨부에 문서 버전", _attachment("partial", 3, "document_version_id", "40000000-0000-4000-8000-000000000042"), "== readable"),
    ("제한 문서가 출처·인용에 남음", _leak_restricted, "not hidden &"),
    ("제한 첨부에 파일 hash", _attachment("partial", 3, "file_sha256", "8" * 64), "item[\"file_sha256\"] is None"),
    ("공개 첨부 파일명 없음", _attachment("partial", 0, "file_name", None), "item[\"file_name\"] is not None or not public"),
    ("검토본과 다른 공개 첨부", _attachment("partial", 0, "file_name", "다른이름.pdf"), "assert a == r"),
    ("판독 이유에 휴대전화", _attachment("partial", 1, "status_reason", "담당자 010-1234-5678에게 문의"), "public_text(item[\"status_reason\"]"),
    ("이력 before에 개인정보", _history_private, "public_text(value.get(\"check_note\")"),
    ("판독 실패인데 버전 있음", _attachment("partial", 1, "document_version_id", "40000000-0000-4000-8000-000000000012"), "== readable"),
    ("표 칸 행 누락", lambda d: _notice(d, "partial")["evidence"][4]["locator"].__setitem__("row", None), "None not in cell"),
    ("서식 근거로 사실값", _set_fact("forms", "preparation", "참가 신청서", ["att2-title"]), "& forms"),
    ("충돌 근거 한쪽만", lambda d: _notice(d, "conflict")["application_period"].__setitem__("evidence_ids", ["corr-body"]), ">= 2"),
]


def check_negative_cases(data, legacy_documents):
    """부정 사례가 모두 의도한 assert에서 실패하는지 확인한다(누구나 validate_examples.py로 재현)."""
    for label, mutate, expected in NEGATIVE_CASES:
        changed = json.loads(json.dumps(data))
        mutate(changed)
        for name in ATTACHMENT_EXAMPLES:  # 현행 상태를 고쳤으면 첫 이력 항목도 같이 맞춘다(다른 이유의 실패 방지)
            detail = changed[name]["data"]
            detail["history"]["entries"][0]["after"] = json.loads(json.dumps({"notice": detail["notice"], "sources": detail["sources"]}))
        try:
            check_attachment_examples(changed, legacy_documents)
        except AssertionError as error:
            line = traceback.extract_tb(error.__traceback__)[-1].line
            assert expected in line, f"부정 사례 '{label}'가 다른 검사에서 실패: {line}"
        else:
            raise AssertionError(f"부정 사례 '{label}'가 통과함")
    return len(NEGATIVE_CASES)


def main():
    folder = Path(__file__).parent / "examples"
    data = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")}
    config = data["config-response"]
    request = data["matches-request"]
    response = data["matches-response"]
    detail = data["event-response"]
    events = data["public-events"]
    assert len(config["data"]["points"]) == 5
    assert request["point_id"] in {p["point_id"] for p in config["data"]["points"]}
    assert set(request["weekly_hours"]) == {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
    for envelope in [config, response, detail]:
        assert set(envelope) == {"schema_version", "snapshot_id", "generated_at", "data"}
        assert envelope["snapshot_id"] == config["snapshot_id"]
        assert envelope["data"]["data_kind"] == "synthetic"
    ids = {event["event_id"] for event in events}
    assert len(ids) == len(events)
    counts = {state: sum(e["classification"] == state for e in events) for state in ["candidate", "needs_check", "cancelled"]}
    assert response["data"]["counts"] == counts
    selected = [e for e in events if e["classification"] == request["selection"]]
    assert response["data"]["items"] == selected
    assert detail["data"]["event"] == selected[0]
    assert detail["data"]["event"]["event_id"] in ids
    for group in response["data"]["overlap_groups"]:
        assert set(group["event_ids"]) <= {e["event_id"] for e in selected}
        assert len(set(group["event_ids"])) >= 2
        assert group["start_at"] < group["end_at"]
    for event in events:
        assert event["source_refs"] and all(ref["last_verified_at"] for ref in event["source_refs"])
        assert set(event["types"]) <= {"construction", "event", "traffic"}
    assert {t for e in events for t in e["types"]} == {"construction", "event", "traffic"}
    input_data = data["ai-input"]
    extraction = data["ai-extraction"]
    assert extraction["document_version_id"] == input_data["document_version_id"]
    assert extraction["schema_version"] == "extract-schema-v1"
    blocks = {b["block_id"]: b["text"] for b in input_data["blocks"]}
    evidence_ids = set()
    for evidence in extraction["evidence"]:
        text = blocks[evidence["block_id"]]
        assert text[evidence["start_char"]:evidence["end_char"]] == evidence["quote"]
        assert hashlib.sha256(text.encode("utf-8")).hexdigest() == evidence["text_sha256"]
        evidence_ids.add(evidence["evidence_id"])

    def field_value(value, allowed_evidence):
        assert set(value) == {"value", "knowledge", "evidence_ids", "reason"}
        assert value["knowledge"] in {"known", "not_stated", "ambiguous", "not_applicable"}
        assert set(value["evidence_ids"]) <= allowed_evidence
        if value["knowledge"] == "known":
            assert value["value"] is not None and value["evidence_ids"]
        else:
            assert value["value"] is None and value["reason"]

    def fields(value, allowed_evidence):
        if isinstance(value, dict):
            for key in ["evidence_ids", "lifecycle_evidence_ids"]:
                if key in value:
                    assert set(value[key]) <= allowed_evidence
            if value.get("lifecycle") == "cancelled":
                assert value["lifecycle_evidence_ids"]
            if set(value) == {"value", "knowledge", "evidence_ids", "reason"}:
                field_value(value, allowed_evidence)
            for field in value.get("field_values", {}).values():
                field_value(field, allowed_evidence)
            for child in value.values():
                fields(child, allowed_evidence)
        elif isinstance(value, list):
            for child in value:
                fields(child, allowed_evidence)

    fields(extraction["items"], evidence_ids)
    citizen_input, citizen_output = data["citizen-ai-input"], data["citizen-ai-extraction"]
    assert citizen_input["data_kind"] == "synthetic"
    assert set(citizen_output) == {"schema_version", "document_version_id", "items", "evidence", "warnings"}
    assert citizen_output["schema_version"] == "extract-citizen-v1"
    assert citizen_output["document_version_id"] == citizen_input["document_version_id"]
    citizen_blocks = {block["block_id"]: block["text"] for block in citizen_input["blocks"]}
    citizen_evidence = set()
    for evidence in citizen_output["evidence"]:
        assert set(evidence) == {"evidence_id", "block_id", "quote", "start_char", "end_char", "text_sha256"}
        assert evidence["evidence_id"] not in citizen_evidence
        citizen_evidence.add(evidence["evidence_id"])
        block = citizen_blocks[evidence["block_id"]]
        assert type(evidence["start_char"]) is int and type(evidence["end_char"]) is int
        assert 0 <= evidence["start_char"] < evidence["end_char"] <= len(block)
        assert block[evidence["start_char"]:evidence["end_char"]] == evidence["quote"]
        assert hashlib.sha256(block.encode("utf-8")).hexdigest() == evidence["text_sha256"]
    raw_fields = {"application_period", "occurrences", "regions", "locations", "residency_requirement", "target",
                  "eligibility", "application_method", "preparation", "cost", "recruitment", "lifecycle"}
    categories, item_ids = set(), set()
    for item in citizen_output["items"]:
        assert set(item) == {"local_item_id", "title", "categories"} | raw_fields
        assert item["local_item_id"] not in item_ids
        item_ids.add(item["local_item_id"])
        for name in {"title", "categories"} | raw_fields:
            field_value(item[name], citizen_evidence)
        assert item["title"]["value"] is None or type(item["title"]["value"]) is str and item["title"]["value"].strip()
        selected = item["categories"]["value"]
        if selected is None:
            assert item["categories"]["knowledge"] == "ambiguous"
        else:
            assert type(selected) is list and selected and len(selected) == len(set(selected))
            assert set(selected) <= {"education", "support", "culture", "construction_traffic", "living"}
            categories.update(selected)
        for name in raw_fields:
            raw = item[name]["value"]
            assert raw is None or type(raw) is str or type(raw) is list
            if type(raw) is str:
                assert raw.strip()
            if type(raw) is list:
                assert all(type(entry) is str and entry.strip() for entry in raw) and len(raw) == len(set(raw))
    fields(citizen_output["items"], citizen_evidence)
    assert categories == {"education", "support", "culture", "construction_traffic", "living"}
    facts = data["event-facts-response"]
    assert set(facts) == {"schema_version", "snapshot_id", "generated_at", "data"}
    assert facts["schema_version"] == "api-v1" and facts["data"]["data_kind"] == "synthetic"
    event = facts["data"]["event"]
    for identifier in [facts["snapshot_id"], event["revision_id"]]:
        assert str(UUID(identifier)) == identifier
    assert facts["generated_at"].endswith("Z")
    datetime.fromisoformat(facts["generated_at"].replace("Z", "+00:00"))
    assert not {"classification", "reason_codes", "distance_m", "distance_basis", "time_overlap_minutes", "matched_occurrence_ids"} & event.keys()
    assert event["area_membership"] in {"verified", "uncertain"}
    reviewed = json.loads((folder.parent.parent / "backend/examples/reviewed-import.json").read_text(encoding="utf-8"))
    documents = {doc["document_version_id"]: doc for doc in reviewed["documents"]}
    refs = {ref["document_version_id"]: ref for ref in event["source_refs"]}
    assert len(refs) == len(event["source_refs"]) and set(refs) == set(event["source_version_ids"])
    for version, ref in refs.items():
        doc = documents[version]
        assert ref["document_id"] == doc["document_id"] and ref["url"] == doc["official_url"] and ref["is_fixture"]
    citations = {item["evidence_id"] for item in event["evidence"]}
    assert len(citations) == len(event["evidence"])
    for item in event["evidence"]:
        doc = documents[item["document_version_id"]]
        text = next(block["text"] for block in doc["block_index"] if block["block_id"] == item["block_id"])
        assert text[item["start_char"]:item["end_char"]] == item["quote"]
        assert item["text_sha256"] == doc["text_sha256"] == hashlib.sha256(doc["cleaned_text"].encode("utf-8")).hexdigest()
        assert item["source_document_id"] == doc["document_id"] and item["document_version_id"] in refs and item["is_fixture"]
    fields(event, citations)
    assert set(event["field_values"]) == {"applicability", "exceptions", "route_names", "stop_names", "directions"}
    for name, value in event["field_values"].items():
        assert event[name] == value["value"]
    for location in event["locations"]:
        assert set(location["field_values"]) == {"name", "address"}
        for name, value in location["field_values"].items():
            assert location[name] == value["value"]
    citizen_list = data["citizen-list-response"]
    citizen_detail = data["citizen-detail-response"]
    citizen_input = json.loads((folder.parent.parent / "backend/examples/citizen-reviewed-import.json").read_text(encoding="utf-8"))
    citizen_documents = {doc["document_version_id"]: doc for doc in citizen_input["documents"]}
    for envelope in [citizen_list, citizen_detail]:
        assert set(envelope) == {"schema_version", "snapshot_id", "generated_at", "data"}
        assert envelope["schema_version"] == "citizen-api-v1"
        assert str(UUID(envelope["snapshot_id"])) == envelope["snapshot_id"] == citizen_list["snapshot_id"]
        assert envelope["data"]["data_kind"] == "synthetic" and envelope["data"]["mode"] == "current"
        assert envelope["data"]["timezone"] == "Asia/Seoul"
        assert datetime.fromisoformat(envelope["data"]["created_at"].replace("Z", "+00:00")) <= datetime.fromisoformat(envelope["generated_at"].replace("Z", "+00:00"))
    common = {"created_at", "data_kind", "mode", "timezone", "sources"}
    assert set(citizen_list["data"]) == common | {"notice_count", "notices"}
    assert set(citizen_detail["data"]) == common | {"notice", "history"}
    assert citizen_list["data"]["notice_count"] == len(citizen_list["data"]["notices"]) == 1
    notice = citizen_detail["data"]["notice"]
    assert citizen_list["data"]["notices"] == [notice]
    assert citizen_list["data"]["created_at"] == citizen_detail["data"]["created_at"]
    assert citizen_detail["data"]["sources"] == citizen_list["data"]["sources"]
    fact_names = set("application_period occurrences regions locations residency_requirement target eligibility application_method preparation cost recruitment lifecycle".split())
    assert set(notice) == fact_names | {"event_id", "revision_id", "title", "categories", "source_version_ids", "document_links", "relations", "evidence"}
    assert notice["categories"] and set(notice["categories"]) <= {"education", "support", "culture", "construction_traffic", "living"}
    assert notice["categories"] == citizen_input["events"][0]["revision"]["categories"]
    assert len(set(notice["categories"])) == len(notice["categories"])
    for name in ["event_id", "revision_id"]:
        assert str(UUID(notice[name])) == notice[name]
    public_sources = {item["document_version_id"]: item for item in citizen_detail["data"]["sources"]}
    assert set(public_sources) == set(notice["source_version_ids"])
    for version, source in public_sources.items():
        assert set(source) == set("document_id document_version_id publisher official_url title official_number published_date collected_at text_sha256 last_verified_at latest_check_attempt_at check_result checks".split())
        original = citizen_documents[version]
        assert source["document_id"] == original["document_id"] and source["official_url"] == original["official_url"]
        assert source["text_sha256"] == original["text_sha256"] == hashlib.sha256(original["cleaned_text"].encode("utf-8")).hexdigest()
        assert source["last_verified_at"] == original["last_verified_at"]
        assert source["latest_check_attempt_at"] == original["latest_check_attempt_at"]
        for check in source["checks"]:
            assert set(check) == {"checked_at", "result", "text_sha256"}
    citations = {item["evidence_id"] for item in notice["evidence"]}
    assert len(citations) == len(notice["evidence"])
    for evidence in notice["evidence"]:
        original = citizen_documents[evidence["document_version_id"]]
        block = next(item["text"] for item in original["block_index"] if item["block_id"] == evidence["block_id"])
        assert block[evidence["start_char"]:evidence["end_char"]] == evidence["quote"]
        assert evidence["text_sha256"] == original["text_sha256"]
    fields(notice, citations)
    assert notice["application_period"]["value"] != notice["occurrences"]["value"]
    assert notice["cost"]["value"] is None and notice["cost"]["knowledge"] == "not_stated"
    history = citizen_detail["data"]["history"]
    assert set(history) == {"scope", "completeness", "status", "window", "entries", "error"}
    assert history["scope"] == "same_data_kind_published_snapshots" and history["completeness"] == "unknown"
    assert history["status"] == "available" and history["error"] is None
    window = history["window"]
    assert set(window) == {"from_version", "to_version", "has_more", "next_before_version", "limit"}
    assert all(type(window[name]) is int for name in ["from_version", "to_version", "limit"])
    assert type(window["has_more"]) is bool
    assert window == {"from_version": 0, "to_version": 0, "has_more": False, "next_before_version": None, "limit": 1000}
    assert len(history["entries"]) == 1
    entry = history["entries"][0]
    assert set(entry) == {"kind", "snapshot_id", "published_at", "action", "before", "after"}
    assert entry["kind"] == "first_observed" and entry["before"] is None and entry["action"] == "publish"
    assert entry["snapshot_id"] == citizen_detail["snapshot_id"] and entry["published_at"] == citizen_detail["data"]["created_at"]
    assert entry["after"] == {"notice": notice, "sources": citizen_detail["data"]["sources"]}
    check_attachment_examples(data, citizen_documents)
    negatives = check_negative_cases(data, citizen_documents)
    print(f"PASS: {len(data)} JSON files; legacy/citizen list/detail/source/AI evidence consistent; attachment proposal checked with {negatives} negative cases (synthetic except Namphung sample).")


if __name__ == "__main__":
    main()
