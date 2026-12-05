"""Check cross-file consistency of synthetic interface examples (stdlib only)."""
from pathlib import Path
import hashlib
import json
import re
import traceback
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

# 첨부 근거 제안(citizen-attachment-evidence.md). 기대값은 공개 응답이 아니라 비공개 검토본 고정본
# (examples/citizen-attachment-review.json, revision별)에서 가져온다. 기존 상세 예제는 첨부 정보가 없는 기존 공개본이다.
# 이 검사는 제안의 의미를 고정하는 예시 검증기다. 실제 강제는 Java 발행 단계(CitizenPublicationContent.snapshot())가 맡는다.
# publish=True(새 발행 검증): 이번에 발행하는 상태에만 정책(링크 query·개인정보·길이·장소 쌍 필수)을 더한다.
# publish=False(조회 검증): 이력·복구 상태를 포함해 모든 상태에 구조·참조·검토본 대조·Java 링크 형식만 본다.
ATTACHMENT_EXAMPLES = ["citizen-attachment-namphung", "citizen-attachment-partial", "citizen-attachment-forms", "citizen-attachment-conflict"]
CITIZEN_FACTS = ("application_period occurrences regions locations residency_requirement target eligibility "
                 "application_method preparation cost recruitment lifecycle").split()
ATTACHMENT_KEYS = {"parent_document_version_id", "position", "file_name", "official_url", "file_sha256",
                   "document_version_id", "role", "read_status", "disclosure", "status_reason"}
REVIEW_KEYS = {"event_id", "source_version_ids", "restricted_document_version_ids", "attachments"}
SOURCE_KEYS = set(("document_id document_version_id publisher official_url title official_number published_date collected_at "
                   "text_sha256 last_verified_at latest_check_attempt_at check_result checks").split())
CHECK_KEYS = {"checked_at", "result", "text_sha256"}
EVIDENCE_KEYS = {"evidence_id", "document_version_id", "block_id", "quote", "start_char", "end_char", "text_sha256"}
RELATION_KEYS = {"from_document_id", "to_document_id", "type", "reason", "created_at"}
PLACE_CODES = {"event_venue", "project_area", "application_office", "submission"}
OFFICE_CODES = {"application_office", "submission"}  # 지도 핀·동네 필터에서 빼고 상세에만 보이는 장소
OFFICE_WORDS = re.compile("제출|접수|열람")
PRIVATE = re.compile(r"(?<!\d)01[016-9]-?\d{3,4}-?\d{4}(?!\d)|(?<!\d)\d{6}-?[1-4]\d{6}(?!\d)|[\w.+-]+@[\w-]+\.[\w.]+")  # 휴대전화·주민번호·전자우편
ITEM = re.compile(r"\d{1,3}(?:-\d{1,3}){0,3}|[가-힣]|[A-Za-z]|[ⅰ-ⅻⅠ-Ⅻ]{1,4}")  # 원문 항목 식별자(fullmatch)
# 공개 응답에 남기지 않는 세션·서명·일회성·인증·서버 내부 경로 query 키. 'searchKeyword'·'boardKey'처럼
# 운영 공개본(2026-12-01 사본, 출처 574건)에 있는 평범한 키는 걸리지 않게 이름 규칙을 좁혔다.
UNSAFE_QUERY_KEY = re.compile(r"token|signature|session|expir|credential|secret|passw(?:or)?d|(?:service|api|access|private|client)_?key"
                              r"|file_?path|file_?nm|^x-amz-|^(?:sig|sign|pwd|auth|authorization|auth_?key)$", re.I)
URI_ILLEGAL = re.compile(r'[\s\x00-\x1f\x7f"<>\\^`{|}]')  # java.net.URI.create가 거부하는 ASCII 문자
QUOTE_LIMIT, NOTICE_QUOTE_LIMIT, NOTE_LIMIT = 300, 2000, 200  # 첨부 인용 1개·공지별 첨부 인용 합·설명 문구(code point)
FULL_DATE = re.compile(r"(?<!\d)(?:(20\d\d)\s*(?:[.-]|년)\s*(\d{1,2})\s*(?:[.-]|월)\s*(\d{1,2})|((?:19|20)\d\d)(\d\d)(\d\d))(?!\d)")


MISSING_LEGACY = ("확인한 자료에 미기재", "원문에 첨부파일이 있다면 함께 확인해 주세요.")


def missing_text(field, attachments):
    """not_stated 사실의 화면 (문구, 안내). 제안서의 '확인 필요'와 '미기재' 결정 표와 같다."""
    if field["knowledge"] != "not_stated":
        return None
    if attachments is None:  # 키 생략과 null은 같다: 지금 화면의 문구와 첨부 안내를 그대로 둔다.
        return MISSING_LEGACY
    complete = all(a["read_status"] == "read" and a["disclosure"] == "public" for a in attachments)
    return ("확인한 자료에 미기재", None) if complete else ("첨부파일 확인 필요", None)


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


def private_free(text):
    return not PRIVATE.search(text)


def text_or_none(value):
    return value is None or type(value) is str and bool(value.strip())


def public_text(value, limit):
    return text_or_none(value) and (value is None or len(value) <= limit and private_free(value))


def java_url(url):
    """조회 시점 규칙: Java(ReviewedImportReader·CitizenPublicationContent.source())와 같다.
    null 거부, 8192자 이하, URI 문법, 소문자 http/https 스킴(Java는 대소문자를 구분해 비교), host 필수, 사용자 정보 금지."""
    if type(url) is not str or len(url) > 8192 or URI_ILLEGAL.search(url) or not url.startswith(("http://", "https://")):
        return False
    try:
        parts = urlsplit(url)
        return bool(parts.hostname) and "@" not in parts.netloc
    except ValueError:
        return False


def publish_url(url):
    """새 발행 시점에만 더하는 링크 정책: 경로 매개변수(;jsessionid)와 위험한 query 키 이름을 거부한다.
    과거 공개본(조회 시 검증)에는 소급하지 않는다."""
    # shortcut: query는 키 이름 규칙으로만 거른다. 재접근 확인은 비공개 검토 기록이 맡고, 새 서명 방식이 나오면 규칙에 더한다.
    parts = urlsplit(url)
    return ";" not in parts.path and not any(UNSAFE_QUERY_KEY.search(key) for key, _ in parse_qsl(parts.query, keep_blank_values=True))


def project(item):
    """검토본 첨부 → 공개 첨부. 공개 제한이면 허용된 메타데이터만, 파일명은 공개 승인된 이름만 남긴다."""
    public = item["disclosure"] == "public"
    return {"parent_document_version_id": item["parent_document_version_id"], "position": item["position"],
            "file_name": item["public_file_name"], "official_url": item["official_url"] if public else None,
            "file_sha256": item["file_sha256"] if public else None,
            "document_version_id": item["document_version_id"] if public else None,
            "role": item["role"], "read_status": item["read_status"], "disclosure": item["disclosure"],
            "status_reason": item["status_reason"]}


def check_review(review, texts):
    """비공개 검토본 기록(기대값의 원천)의 규칙을 보고 공개 제한 문서 집합을 돌려준다."""
    assert set(review) == REVIEW_KEYS
    private_sources = review["source_version_ids"]
    assert len(set(private_sources)) == len(private_sources)
    restricted = set(review["restricted_document_version_ids"])
    assert restricted <= set(private_sources)
    linked = set()
    for item in review["attachments"] or []:
        assert set(item) == ATTACHMENT_KEYS | {"public_file_name"}
        version = item["document_version_id"]
        if item["read_status"] in {"read", "partial"}:  # 판독한 첨부는 D03 버전 연결 필수(공개 제한이어도)
            assert version is not None and version in texts and version in private_sources
        else:
            assert version is None
        assert item["disclosure"] != "public" or item["public_file_name"] is not None
        assert version is None or (version in restricted) == (item["disclosure"] == "restricted")
        if version is not None and item["disclosure"] == "restricted":
            linked.add(version)
    assert linked <= restricted
    return restricted


def check_fact(value, evidence_ids, publish, allow_places=False, purpose_required=False):
    base = {"value", "knowledge", "evidence_ids", "reason"}
    assert base <= set(value) <= base | {"purpose", "check_note"} | ({"place_purposes"} if allow_places else set())
    assert value["knowledge"] in {"known", "not_stated", "ambiguous", "not_applicable"}
    assert set(value["evidence_ids"]) <= evidence_ids
    if value["knowledge"] == "known":
        assert value["value"] is not None and value["evidence_ids"]
    else:
        assert value["value"] is None and value["reason"]
    assert text_or_none(value.get("purpose")) and text_or_none(value.get("check_note"))
    if publish:  # 새 발행: 설명 문구의 개인정보·길이
        assert value["reason"] is None or private_free(value["reason"])
        assert public_text(value.get("purpose"), 100) and public_text(value.get("check_note"), NOTE_LIMIT)
    assert not purpose_required or value.get("purpose")
    assert not value.get("check_note") or value["knowledge"] == "known"


def check_places(locations, evidence, publish):
    """장소 값마다 {value, code, evidence_ids} 쌍. 값 순서와 1:1이고 값은 그 근거 인용에 그대로 있다."""
    if "place_purposes" in locations:
        values = locations["value"] if type(locations["value"]) is list else [locations["value"]]
        pairs = locations["place_purposes"]
        assert locations["knowledge"] == "known" and type(pairs) is list
        assert [pair.get("value") if type(pair) is dict else None for pair in pairs] == values
        for pair in pairs:
            assert set(pair) == {"value", "code", "evidence_ids"} and pair["code"] in PLACE_CODES
            assert pair["evidence_ids"] and set(pair["evidence_ids"]) <= set(locations["evidence_ids"])
            quotes = [evidence[i]["quote"] for i in pair["evidence_ids"]]
            assert any(pair["value"] in quote for quote in quotes)
            if any(OFFICE_WORDS.search(quote) for quote in quotes):  # 제출·접수·열람 근거의 장소
                assert pair["code"] in OFFICE_CODES
    elif publish and locations["knowledge"] == "known":  # 새 발행: 제출·접수·열람 근거가 있는 장소는 코드 필수
        assert not any(OFFICE_WORDS.search(evidence[i]["quote"]) for i in locations["evidence_ids"])


def check_locator(locator):
    assert set(locator) == {"kind", "item", "page", "table", "row", "column", "image"}
    assert locator["kind"] in {"text", "table_cell", "image"}
    assert locator["item"] is None or type(locator["item"]) is str and ITEM.fullmatch(locator["item"])
    for key in ["page", "table", "row", "column", "image"]:
        assert locator[key] is None or type(locator[key]) is int and locator[key] >= 1
    cell = [locator["table"], locator["row"], locator["column"]]
    assert None not in cell if locator["kind"] == "table_cell" else cell == [None, None, None]
    assert (locator["image"] is not None) == (locator["kind"] == "image")


def check_public_state(notice, sources, review, texts, legacy_keys, publish):
    """공개 상태 하나(현행 상세 또는 이력의 before·after)를 그 revision의 비공개 검토본과 대조한다.
    publish=True는 이번에 새로 발행하는 상태로, 새 발행 정책(링크 query·개인정보·길이·장소 쌍 필수)까지 적용한다."""
    restricted = check_review(review, texts)
    assert review["event_id"] == notice["event_id"]
    assert legacy_keys <= set(notice) <= legacy_keys | {"attachments", "other_periods"}
    attachments, periods = notice.get("attachments"), notice.get("other_periods")
    assert periods is None or type(periods) is list
    versions = notice["source_version_ids"]
    assert len(set(versions)) == len(versions)
    refs = {}
    for source in sources:
        assert set(source) == SOURCE_KEYS and all(set(check) == CHECK_KEYS for check in source["checks"])
        assert source["document_version_id"] not in refs
        refs[source["document_version_id"]] = source
        fixed = texts[source["document_version_id"]]
        assert source["text_sha256"] == fixed["text_sha256"] and source["document_id"] == fixed["document_id"]
        assert java_url(source["official_url"]) and (not publish or publish_url(source["official_url"]))
    assert list(refs) == sorted(refs) and set(refs) == set(versions)
    assert set(versions) == set(review["source_version_ids"]) - restricted  # 공개 출처 = 검토본 출처 − 공개 제한 문서
    # 첨부의 기대값은 검토본이다: 파일명·공개 여부·연결을 공개 응답에서 추정하지 않는다.
    assert attachments is None if review["attachments"] is None else attachments == [project(item) for item in review["attachments"]]
    attached, slots = {}, set()
    for item in attachments or []:
        assert set(item) == ATTACHMENT_KEYS and item["parent_document_version_id"] in refs
        assert type(item["position"]) is int and item["position"] >= 1
        assert (item["parent_document_version_id"], item["position"]) not in slots
        slots.add((item["parent_document_version_id"], item["position"]))
        assert item["role"] in {"notice", "form", "other", "unknown"}
        assert item["read_status"] in {"read", "partial", "failed", "unread"}
        assert item["disclosure"] in {"public", "restricted"}
        assert (item["status_reason"] is None) == (item["read_status"] == "read" and item["disclosure"] == "public")
        assert text_or_none(item["status_reason"]) and text_or_none(item["file_name"])
        assert not publish or public_text(item["status_reason"], NOTE_LIMIT) and public_text(item["file_name"], 255)
        assert item["file_sha256"] is None or re.fullmatch("[0-9a-f]{64}", item["file_sha256"])
        url = item["official_url"]
        assert url is None or java_url(url) and (not publish or publish_url(url))
        if item["document_version_id"] is not None:  # 판독한 공개 첨부: 출처에 있고, 출처 주소는 공식 공고 상세(부모)와 같다
            assert item["file_sha256"] and item["document_version_id"] in refs and item["document_version_id"] not in attached
            assert refs[item["document_version_id"]]["official_url"] == refs[item["parent_document_version_id"]]["official_url"]
            attached[item["document_version_id"]] = item
    assert not set(attached) & {item["parent_document_version_id"] for item in attachments or []}
    evidence, attachment_quotes = {}, 0
    for item in notice["evidence"]:
        assert EVIDENCE_KEYS <= set(item) <= EVIDENCE_KEYS | {"locator"} and item["evidence_id"] not in evidence
        evidence[item["evidence_id"]] = item
        doc = texts[item["document_version_id"]]
        assert item["document_version_id"] in refs and item["text_sha256"] == doc["text_sha256"]
        block = next(b["text"] for b in doc["block_index"] if b["block_id"] == item["block_id"])
        start, end = item["start_char"], item["end_char"]
        assert type(start) is int and type(end) is int and 0 <= start < end <= len(block)  # Java도 범위 밖을 거부한다
        assert block[start:end] == item["quote"]
        if item["document_version_id"] in attached:  # 첨부 근거: 위치 필수, 새 발행이면 길이·개인정보 기준
            assert item.get("locator") is not None and (not publish or public_text(item["quote"], QUOTE_LIMIT))
            attachment_quotes += len(item["quote"])
        if item.get("locator") is not None:
            check_locator(item["locator"])
    assert not publish or attachment_quotes <= NOTICE_QUOTE_LIMIT
    assert not restricted & (set(refs) | {item["document_version_id"] for item in notice["evidence"]})
    for name in CITIZEN_FACTS:
        check_fact(notice[name], set(evidence), publish, allow_places=name == "locations")
    for period in periods or []:
        check_fact(period, set(evidence), publish, purpose_required=True)
        assert period["knowledge"] in {"known", "ambiguous"}
    check_places(notice["locations"], evidence, publish)
    forms = {version for version, item in attached.items() if item["role"] == "form"}
    for value in [notice[name] for name in CITIZEN_FACTS] + (periods or []):
        # 빈 서식의 예시 날짜·빈칸은 사실값 근거가 아니다. 새 발행은 확인 상태와 무관하게, 조회 검증은 확정한 사실만 본다.
        if publish or value["knowledge"] == "known":
            assert not {evidence[i]["document_version_id"] for i in value["evidence_ids"]} & forms
    document_of = {version: texts[version]["document_id"] for version in refs}  # D03 고정본의 버전→문서 매핑
    public_documents = set(document_of.values())
    links = {link["document_id"]: link for link in notice["document_links"]}
    assert len(links) == len(notice["document_links"]) and set(links) == public_documents
    for link in links.values():
        assert set(link) == {"document_id", "role", "evidence_ids"}
        assert link["role"] in {"original", "correction", "cancellation", "repost"} and link["evidence_ids"]
        assert all(document_of[evidence[i]["document_version_id"]] == link["document_id"] for i in link["evidence_ids"])
    for version, item in attached.items():  # 첨부 문서의 역할은 부모 본문 문서의 역할을 따른다
        assert links[document_of[version]]["role"] == links[document_of[item["parent_document_version_id"]]]["role"]
    for relation in notice["relations"]:  # 관계 양끝도 공개 문서 안에 있어야 한다(제한 문서 금지)
        assert set(relation) == RELATION_KEYS and (not publish or private_free(relation["reason"]))
        assert {relation["from_document_id"], relation["to_document_id"]} <= public_documents
    return evidence


def is_new_publication(detail):
    """이 응답의 현행 상태가 이번 발행으로 생긴 것인지(마지막 감사가 publish이고 그 after가 현행). 복구(rollback)는 아니다."""
    entries = detail["history"]["entries"]
    return bool(entries) and entries[-1]["action"] == "publish" and entries[-1]["after"] == {"notice": detail["notice"], "sources": detail["sources"]}


def check_shared_disclosure(revision_ids, reviews, texts):
    """같은 공개본에 들어갈 revision들: 같은 문서 버전의 공개 결정이 서로 다르면 발행 전에 거부한다."""
    restricted, public = set(), set()
    for revision in revision_ids:
        hidden = check_review(reviews[revision], texts)
        restricted |= hidden
        public |= set(reviews[revision]["source_version_ids"]) - hidden
    assert not restricted & public


def check_history(history, notice, reviews, texts, legacy_keys):
    """백엔드가 돌려주는 과거→현재 순서의 공개 이력. 모든 before·after에 같은 조회 검증(check_public_state)을 적용한다.
    과거 공개본의 개인정보·새 링크 정책은 조회 시 막지 않고 배포 전 전수 대조에서 판정·기록한다."""
    assert history["status"] == "available" and type(history["entries"]) is list  # 빈 entries도 정상
    previous_time, previous_after = None, None
    for index, entry in enumerate(history["entries"]):
        assert set(entry) == {"kind", "snapshot_id", "published_at", "action", "before", "after"}
        before, after = entry["before"], entry["after"]
        assert {"first_observed": before is None and after is not None, "observed": before is None,
                "changed": before is not None and after is not None, "withdrawn": before is not None and after is None,
                "restored": before is None and after is not None}[entry["kind"]]
        published = datetime.fromisoformat(entry["published_at"].replace("Z", "+00:00"))
        assert previous_time is None or previous_time <= published  # 과거→현재
        assert index == 0 or before == previous_after  # 앞 항목의 after가 다음 항목의 before
        previous_time, previous_after = published, after
        for state in [before, after]:
            if state is not None:
                assert set(state) == {"notice", "sources"}
                revision = state["notice"]["revision_id"]
                assert state["notice"]["event_id"] == notice["event_id"] and revision in reviews
                check_public_state(state["notice"], state["sources"], reviews[revision], texts, legacy_keys, publish=False)


def check_attachment_examples(data, legacy_documents):
    fixture = data["citizen-attachment-sources"]
    texts = {doc["document_version_id"]: doc for doc in fixture["documents"]}
    for doc in texts.values():
        assert hashlib.sha256(doc["cleaned_text"].encode("utf-8")).hexdigest() == doc["text_sha256"]
        assert all(block["text"] in doc["cleaned_text"] for block in doc["block_index"])
    texts.update(legacy_documents)
    reviews = data["citizen-attachment-review"]["revisions"]
    legacy_detail = data["citizen-detail-response"]["data"]
    legacy = legacy_detail["notice"]
    legacy_keys = set(legacy)
    assert not {"attachments", "other_periods"} & legacy_keys
    # 기존 공개본 호환: 키 생략 = null, attachments=null만 더한 경우, 빈 배열. 기존 장소에 용도를 추정해 넣지 않는다.
    for variant in ["omit", "attachments_null", "both_null", "empty"]:
        notice, review = json.loads(json.dumps(legacy)), json.loads(json.dumps(reviews[legacy["revision_id"]]))
        if variant == "attachments_null":
            notice["attachments"] = None
        elif variant == "both_null":
            notice["attachments"] = notice["other_periods"] = None
        elif variant == "empty":
            notice["attachments"] = notice["other_periods"] = review["attachments"] = []
        check_public_state(notice, legacy_detail["sources"], review, texts, legacy_keys, publish=True)
        expected = ("확인한 자료에 미기재", None) if variant == "empty" else MISSING_LEGACY
        assert missing_text(notice["cost"], notice.get("attachments")) == expected
        assert last_date(notice) == last_date(legacy)
    check_history(legacy_detail["history"], legacy, reviews, texts, legacy_keys)
    notices = {}
    for name in ATTACHMENT_EXAMPLES:
        envelope = data[name]
        assert set(envelope) == {"schema_version", "snapshot_id", "generated_at", "data"}
        assert envelope["schema_version"] == "citizen-api-v1" and str(UUID(envelope["snapshot_id"])) == envelope["snapshot_id"]
        assert set(envelope["data"]) == {"created_at", "data_kind", "mode", "timezone", "notice", "sources", "history"}
        notice, sources = envelope["data"]["notice"], envelope["data"]["sources"]
        publish = is_new_publication(envelope["data"])
        assert notice["revision_id"] in reviews and (not publish or set(notice) == legacy_keys | {"attachments", "other_periods"})
        notices[name] = notice, check_public_state(notice, sources, reviews[notice["revision_id"]], texts, legacy_keys, publish)
        check_history(envelope["data"]["history"], notice, reviews, texts, legacy_keys)
    # 같은 공개본 안 공유 문서의 공개 결정(공지 두 건): 'accept'는 통과, 'reject'는 발행 전 거부여야 한다.
    for candidate in data["citizen-attachment-shared-document"]["candidates"]:
        try:
            check_shared_disclosure(candidate["revision_ids"], reviews, texts)
        except AssertionError as error:
            assert candidate["expect"] == "reject" and "not restricted & public" in traceback.extract_tb(error.__traceback__)[-1].line
        else:
            assert candidate["expect"] == "accept", candidate["label"]

    def items(notice_evidence, field):
        notice, evidence = notice_evidence
        return {(evidence[i].get("locator") or {}).get("item") for i in field["evidence_ids"]}

    # 남풍저수지 인수 값은 제안 revision의 상태에서 본다(복구로 현행이 과거 상태여도 같은 상태를 이력에서 찾는다).
    entries = data["citizen-attachment-namphung"]["data"]["history"]["entries"]
    assert [e["kind"] for e in entries[:2]] == ["first_observed", "changed"]  # 과거(첨부 정보 없음) → 현재
    assert "attachments" not in entries[0]["after"]["notice"]
    notice = entries[1]["after"]["notice"]
    namphung = notice, {item["evidence_id"]: item for item in notice["evidence"]}
    assert notice["event_id"] == "00505ed0-15f9-5a31-b7ab-684aa9b6d60b" and notice["revision_id"] == "a77a0000-0000-4000-8000-000000000002"
    attachment = notice["attachments"][0]
    assert attachment["file_name"] == "주민공고문(남풍저수지).hwpx" and attachment["read_status"] == "read"
    assert attachment["official_url"] is None  # 재접근을 확인하지 못한 직접 내려받기 주소는 싣지 않는다
    period = notice["application_period"]
    assert "2026. 11. 28. ~ 2026. 12. 12." in period["value"] and "의견서 제출" in period["purpose"] and "4" in items(namphung, period)
    places = notice["locations"]
    assert places["value"] == "안성시청 제1별관 2층 건설관리과" and "5" in items(namphung, places)
    assert [pair["code"] for pair in places["place_purposes"]] == ["submission"]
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
    assert missing_text(notice["cost"], notice["attachments"]) == ("확인한 자료에 미기재", None)
    partial = notices["citizen-attachment-partial"][0]
    assert missing_text(partial["cost"], partial["attachments"]) == ("첨부파일 확인 필요", None)
    assert partial["application_method"]["knowledge"] == "ambiguous" and partial["application_period"]["knowledge"] == "known"
    assert {a["read_status"] for a in partial["attachments"]} == {"read", "partial", "failed", "unread"}
    assert reviews[partial["revision_id"]]["restricted_document_version_ids"] and partial["attachments"][3]["file_name"] is None
    forms = notices["citizen-attachment-forms"][0]
    assert missing_text(forms["cost"], forms["attachments"]) == ("확인한 자료에 미기재", None)
    assert [a["role"] for a in forms["attachments"]].count("form") == 2
    assert [pair["code"] for pair in forms["locations"]["place_purposes"]] == ["event_venue", "application_office"]
    # 공개 제한 첨부가 하나라도 있으면 '미기재'를 확정하지 않는다.
    assert missing_text(forms["cost"], forms["attachments"] + [partial["attachments"][3]]) == ("첨부파일 확인 필요", None)
    conflict, conflict_evidence = notices["citizen-attachment-conflict"]
    disputed = conflict["application_period"]
    assert disputed["knowledge"] == "ambiguous" and conflict["relations"][0]["type"] == "corrects"
    assert len({conflict_evidence[i]["document_version_id"] for i in disputed["evidence_ids"]}) >= 2
    # 상충하는 두 마감일(12. 12.·12. 19.)이 각각 자기 근거 ID로 남아 있어야 한다.
    ends = {day for i in disputed["evidence_ids"] for day in full_dates(conflict_evidence[i]["quote"])}
    assert {datetime(2026, 12, 12).date(), datetime(2026, 12, 19).date()} <= ends


# ---- 자체 시험: 부정 사례는 정해 둔 assert 줄에서 실패해야 하고, 긍정 사례는 통과해야 한다.
def _example(data, name):
    return data[f"citizen-attachment-{name}"]["data"]


def _notice(data, name):
    return _example(data, name)["notice"]


def _review(data, name):
    return data["citizen-attachment-review"]["revisions"][_notice(data, name)["revision_id"]]


def _set_fact(name, field, value, evidence):
    return lambda data: _notice(data, name).__setitem__(field, {"value": value, "knowledge": "known", "evidence_ids": evidence, "reason": None})


def _review_attachment(name, index, key, value):
    """검토본 첨부를 바꾸고 공개 첨부를 다시 투영한다(발행 과정은 맞고 검토 입력이 틀린 경우)."""
    def mutate(data):
        review = _review(data, name)
        review["attachments"][index][key] = value
        _notice(data, name)["attachments"] = [project(item) for item in review["attachments"]]
    return mutate


def _public_attachment(name, index, key, value):
    """공개 첨부만 바꾼다(검토본과 어긋난 발행)."""
    return lambda data: _notice(data, name)["attachments"][index].__setitem__(key, value)


def _old_state(mutate):
    """남풍저수지 과거 공개 상태(첫 항목 after = 둘째 항목 before)를 함께 바꾼다."""
    def apply(data):
        entries = _example(data, "namphung")["history"]["entries"]
        mutate(entries[0]["after"])
        entries[1]["before"] = json.loads(json.dumps(entries[0]["after"]))
    return apply


def _leak_restricted(data):
    """검토본에서 공개 제한한 문서를 공개 출처·문서 연결·인용에 남긴다."""
    detail = _example(data, "partial")
    doc = next(d for d in data["citizen-attachment-sources"]["documents"] if d["document_version_id"].endswith("000000000042"))
    leaked = {**detail["sources"][0], "document_id": "40000000-0000-4000-8000-000000000041",
              "document_version_id": doc["document_version_id"], "title": "참가자명단(합성).hwp", "text_sha256": doc["text_sha256"]}
    leaked["checks"] = [{**check, "text_sha256": doc["text_sha256"]} for check in leaked["checks"]]
    detail["sources"] = sorted(detail["sources"] + [leaked], key=lambda s: s["document_version_id"])
    notice = detail["notice"]
    notice["source_version_ids"].append(doc["document_version_id"])
    notice["document_links"].append({"document_id": leaked["document_id"], "role": "original", "evidence_ids": ["leak"]})
    block, quote = doc["block_index"][0]["text"], "가상참가자 1"
    notice["evidence"].append({"evidence_id": "leak", "document_version_id": doc["document_version_id"], "block_id": "list",
                               "quote": quote, "start_char": block.index(quote), "end_char": block.index(quote) + len(quote),
                               "text_sha256": doc["text_sha256"]})


def _relation_to_restricted(data):
    _notice(data, "partial")["relations"].append({
        "from_document_id": "40000000-0000-4000-8000-000000000041", "to_document_id": "40000000-0000-4000-8000-000000000001",
        "type": "duplicates", "reason": "합성 관계", "created_at": "2026-12-01T02:00:00Z"})


def _set_source_url(name, index, url):
    return lambda data: _example(data, name)["sources"][index].__setitem__("official_url", url)


GOSI = "https://www.anseong.go.kr/portal/saeol/gosiView.do?notAncmtMgtNo=75381&mId=0501040000"
EMINWON = "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?user_file_nm=a.hwpx&sys_file_nm=b.hwpx&file_path=/ntishome/x"
PHONE = "담당자 010-1234-5678에게 문의"
NEGATIVE_CASES = [
    ("시설 사용 기간을 진행 일정에", _set_fact("namphung", "occurrences", "사용개시일로부터 2031년 12월 31일까지", ["att1-item3"]),
     "last_date(notice) == datetime(2026, 12, 12)"),
    ("YYYYMMDD 2031 종료일을 진행 일정에", _set_fact("namphung", "occurrences", "20311231", ["att1-item3"]),
     "last_date(notice) == datetime(2026, 12, 12)"),
    ("시설 사용 종료일 틀림", lambda d: _notice(d, "namphung")["other_periods"][0].__setitem__("value", "사용개시일로부터 2031년 12월 30일까지"),
     "full_dates(use[0][\"value\"]) == [end]"),
    ("직접 내려받기 주소를 검토본에", _review_attachment("namphung", 0, "official_url", EMINWON), "java_url(url) and (not publish"),
    ("공백 든 첨부 주소", _review_attachment("partial", 0, "official_url", "https://example.org/files/1 2"), "java_url(url) and (not publish"),
    ("새 발행 출처에 serviceKey", _set_source_url("partial", 0, "https://example.org/synthetic-attachment?serviceKey=abc"),
     "publish_url(source[\"official_url\"])"),
    ("출처 주소에 사용자 정보", _set_source_url("conflict", 0, "https://user:pw@example.org/synthetic-attachment"),
     "java_url(source[\"official_url\"])"),
    ("출처 주소 대문자 스킴", _set_source_url("conflict", 0, "HTTPS://example.org/synthetic-attachment"), "java_url(source[\"official_url\"])"),
    ("출처 주소 null", _set_source_url("partial", 0, None), "java_url(source[\"official_url\"])"),
    ("장소 용도 생략", lambda d: _notice(d, "namphung")["locations"].pop("place_purposes"),
     "not any(OFFICE_WORDS.search(evidence[i][\"quote\"])"),
    ("장소 용도 객체", lambda d: _notice(d, "namphung")["locations"].__setitem__("place_purposes", {"0": "submission"}),
     "type(pairs) is list"),
    ("제출처를 행사장 코드로", lambda d: _notice(d, "namphung")["locations"]["place_purposes"][0].__setitem__("code", "event_venue"),
     "pair[\"code\"] in OFFICE_CODES"),
    ("장소 값 순서 뒤집기", lambda d: _notice(d, "forms")["locations"]["value"].reverse(), "== values"),
    ("장소 용도 개수 틀림", lambda d: _notice(d, "forms")["locations"]["place_purposes"].pop(), "== values"),
    ("첨부 근거 위치 누락", lambda d: _notice(d, "namphung")["evidence"][1].pop("locator"), "item.get(\"locator\") is not None"),
    ("locator.item에 전화번호", lambda d: _notice(d, "namphung")["evidence"][1]["locator"].__setitem__("item", "010-1234-5678"),
     "ITEM.fullmatch"),
    ("reason에 전화번호", lambda d: _notice(d, "namphung")["cost"].__setitem__("reason", PHONE), "private_free(value[\"reason\"])"),
    ("인용 끝이 블록 밖", lambda d: _notice(d, "namphung")["evidence"][4].__setitem__("end_char", 999), "0 <= start < end <= len(block)"),
    ("검토본 D03 ID null", _review_attachment("namphung", 0, "document_version_id", None), "version is not None and version in texts"),
    ("판독 실패인데 버전 있음", _review_attachment("partial", 1, "document_version_id", "40000000-0000-4000-8000-000000000012"),
     "assert version is None"),
    ("공개 첨부의 승인 파일명 없음", _review_attachment("partial", 0, "public_file_name", None), "item[\"public_file_name\"] is not None"),
    ("판독 이유에 휴대전화", _review_attachment("partial", 1, "status_reason", PHONE), "public_text(item[\"status_reason\"]"),
    ("제한 첨부 파일명 복원", _public_attachment("partial", 3, "file_name", "참가자명단(합성).hwp"), "== [project(item)"),
    ("제한 첨부에 문서 버전", _public_attachment("partial", 3, "document_version_id", "40000000-0000-4000-8000-000000000042"),
     "== [project(item)"),
    ("제한 첨부에 파일 hash", _public_attachment("partial", 3, "file_sha256", "8" * 64), "== [project(item)"),
    ("검토본과 다른 공개 파일명", _public_attachment("partial", 0, "file_name", "다른이름.pdf"), "== [project(item)"),
    ("제한 문서가 출처·인용에 남음", _leak_restricted, "- restricted"),
    ("relations에 제한 문서", _relation_to_restricted, "<= public_documents"),
    ("중복 문서 버전", lambda d: _notice(d, "partial")["source_version_ids"].append("40000000-0000-4000-8000-000000000002"),
     "len(set(versions)) == len(versions)"),
    ("과거 revision의 제한 문서", lambda d: d["citizen-attachment-review"]["revisions"]["752d2342-39a3-4931-95d3-f040c5a5f475"].__setitem__(
        "restricted_document_version_ids", ["dc3b4c5e-f7a2-571a-b289-326e44defb1f"]), "- restricted"),
    ("이력 sources에 비공개 키", _old_state(lambda state: state["sources"][0].__setitem__("raw_asset_path", "collection-gosi/x.html")),
     "set(source) == SOURCE_KEYS"),
    ("현재→과거 이력 순서", lambda d: _example(d, "namphung")["history"]["entries"].reverse(), "previous_time <= published"),
    ("표 칸 행 누락", lambda d: _notice(d, "partial")["evidence"][4]["locator"].__setitem__("row", None), "None not in cell"),
    ("서식 근거로 사실값", _set_fact("forms", "preparation", "참가 신청서", ["att2-title"]), "& forms"),
    ("서식 근거로 미기재 사실(새 발행)", lambda d: _notice(d, "forms").__setitem__("preparation", {
        "value": None, "knowledge": "not_stated", "evidence_ids": ["att2-title"], "reason": "서식에 빈칸만 있음"}), "& forms"),
    ("충돌 근거 한쪽만", lambda d: _notice(d, "conflict")["application_period"].__setitem__("evidence_ids", ["corr-body"]), ">= 2"),
    ("충돌의 옛 마감일 근거 빠짐", lambda d: _notice(d, "conflict")["application_period"].__setitem__(
        "evidence_ids", ["orig-body", "corr-body"]), "datetime(2026, 12, 19).date()} <= ends"),
    ("첨부 역할이 부모와 다름", lambda d: _notice(d, "conflict")["document_links"][3].__setitem__("role", "original"),
     "links[document_of[version]][\"role\"] =="),
    ("document_links에 허용 밖 키", lambda d: _notice(d, "namphung")["document_links"][0].__setitem__("raw_asset_path", "x"),
     "set(link) == {\"document_id\", \"role\", \"evidence_ids\"}"),
    ("출처 document_id가 D03 매핑과 다름", lambda d: _example(d, "partial")["sources"][0].__setitem__(
        "document_id", "40000000-0000-4000-8000-000000000999"), "source[\"document_id\"] == fixed[\"document_id\"]"),
    ("이력 상태에 허용 밖 키", _old_state(lambda state: state.__setitem__("reviewer_id", "x")), "set(state) == {\"notice\", \"sources\"}"),
]
def _restore_old_with_service_key(data):
    """과거 공개본(서비스 키 든 출처 주소)을 복구해 현행이 된 응답: 조회 검증만 받으므로 통과해야 한다."""
    _old_state(lambda state: state["sources"][0].__setitem__("official_url", GOSI + "&serviceKey=x"))(data)
    detail = _example(data, "namphung")
    entries = detail["history"]["entries"]
    old = json.loads(json.dumps(entries[0]["after"]))
    entries.append({"kind": "changed", "snapshot_id": entries[0]["snapshot_id"], "published_at": "2026-12-06T00:00:00Z",
                    "action": "rollback", "before": json.loads(json.dumps(entries[1]["after"])), "after": old})
    detail["notice"], detail["sources"] = json.loads(json.dumps(old["notice"])), json.loads(json.dumps(old["sources"]))


POSITIVE_CASES = [
    ("빈 이력", lambda d: _example(d, "partial")["history"].__setitem__("entries", [])),
    ("과거 공개본을 복구해 현행이 돼도 조회 검증만 적용", _restore_old_with_service_key),
    ("과거 공개본의 개인정보 패턴은 조회 시 막지 않음(배포 전 전수 대조 대상)",
     _old_state(lambda state: state["notice"]["regions"].__setitem__("check_note", PHONE))),
    ("boardKey 든 첨부 주소", _review_attachment("partial", 0, "official_url", "https://example.org/files/1?boardKey=123")),
    ("과거 공개본에는 새 링크 정책을 소급하지 않음", _old_state(lambda state: state["sources"][0].__setitem__("official_url", GOSI + "&serviceKey=x"))),
]


def check_self_test(data, legacy_documents):
    def run(mutate):
        changed = json.loads(json.dumps(data))
        mutate(changed)
        for name in ATTACHMENT_EXAMPLES:  # 현행 상태를 고쳤으면 그 상태를 담은 마지막 이력 항목도 맞춘다(다른 이유의 실패 방지)
            detail = changed[name]["data"]
            entries = detail["history"]["entries"]
            if entries and entries[-1]["after"] and entries[-1]["after"]["notice"]["revision_id"] == detail["notice"]["revision_id"]:
                entries[-1]["after"] = json.loads(json.dumps({"notice": detail["notice"], "sources": detail["sources"]}))
        check_attachment_examples(changed, legacy_documents)

    for label, mutate, expected in NEGATIVE_CASES:
        try:
            run(mutate)
        except AssertionError as error:
            line = traceback.extract_tb(error.__traceback__)[-1].line
            assert expected in line, f"부정 사례 '{label}'가 다른 검사에서 실패: {line}"
        else:
            raise AssertionError(f"부정 사례 '{label}'가 통과함")
    for label, mutate in POSITIVE_CASES:
        try:
            run(mutate)
        except AssertionError as error:
            raise AssertionError(f"긍정 사례 '{label}'가 실패: {traceback.extract_tb(error.__traceback__)[-1].line}") from error
    return len(NEGATIVE_CASES), len(POSITIVE_CASES)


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
    negatives, positives = check_self_test(data, citizen_documents)
    print(f"PASS: {len(data)} JSON files; legacy/citizen list/detail/source/AI evidence consistent; attachment proposal checked against review fixtures with {negatives} negative/{positives} positive self-test cases (synthetic except Namphung sample).")


if __name__ == "__main__":
    main()
