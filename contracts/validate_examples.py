"""Check cross-file consistency of synthetic interface examples (stdlib only)."""
from pathlib import Path
import hashlib
import json
import re
from datetime import datetime
from uuid import UUID

# 첨부 근거 제안(citizen-attachment-evidence.md)의 예제. 기존 상세 예제는 첨부 정보가 없는 기존 공개본 역할을 한다.
ATTACHMENT_EXAMPLES = ["citizen-attachment-namphung", "citizen-attachment-partial", "citizen-attachment-forms", "citizen-attachment-conflict"]
CITIZEN_FACTS = ("application_period occurrences regions locations residency_requirement target eligibility "
                 "application_method preparation cost recruitment lifecycle").split()
ATTACHMENT_KEYS = {"parent_document_version_id", "position", "file_name", "official_url", "file_sha256",
                   "document_version_id", "role", "read_status", "status_reason"}


def missing_text(field, attachments):
    """not_stated 사실의 화면 문구. 제안서의 '확인 필요'와 '미기재' 결정 규칙과 같다."""
    if field["knowledge"] != "not_stated":
        return None
    if attachments is None:  # 첨부 정보가 없는 기존 공개본: 지금 화면 문구를 유지한다.
        return "확인한 자료에 미기재(첨부 확인 여부 모름)"
    return "확인한 자료에 미기재" if all(a["read_status"] == "read" for a in attachments) else "첨부파일 확인 필요"


def check_fact(value, evidence_ids, purpose_required=False):
    base = {"value", "knowledge", "evidence_ids", "reason"}
    assert base <= set(value) <= base | {"purpose", "check_note"}
    assert value["knowledge"] in {"known", "not_stated", "ambiguous", "not_applicable"}
    assert set(value["evidence_ids"]) <= evidence_ids
    if value["knowledge"] == "known":
        assert value["value"] is not None and value["evidence_ids"]
    else:
        assert value["value"] is None and value["reason"]
    for key in ["purpose", "check_note"]:
        assert value.get(key) is None or type(value[key]) is str and value[key].strip()
    assert not purpose_required or value.get("purpose")
    assert not value.get("check_note") or value["knowledge"] == "known"


def check_locator(locator):
    assert set(locator) == {"kind", "item", "page", "table", "row", "column", "image"}
    assert locator["kind"] in {"text", "table_cell", "image"}
    assert locator["item"] is None or type(locator["item"]) is str and locator["item"].strip()
    for key in ["page", "table", "row", "column", "image"]:
        assert locator[key] is None or type(locator[key]) is int and locator[key] >= 1
    cell = [locator["table"], locator["row"], locator["column"]]
    assert None not in cell if locator["kind"] == "table_cell" else cell == [None, None, None]
    assert (locator["image"] is not None) == (locator["kind"] == "image")


def check_attachment_examples(data):
    texts = {doc["document_version_id"]: doc for doc in data["citizen-attachment-sources"]["documents"]}
    for doc in texts.values():
        assert hashlib.sha256(doc["cleaned_text"].encode("utf-8")).hexdigest() == doc["text_sha256"]
        assert all(block["text"] in doc["cleaned_text"] for block in doc["block_index"])
    legacy = data["citizen-detail-response"]["data"]["notice"]
    assert not {"attachments", "other_periods"} & legacy.keys()
    assert missing_text(legacy["cost"], legacy.get("attachments")) == "확인한 자료에 미기재(첨부 확인 여부 모름)"
    base_keys = set(legacy) | {"attachments", "other_periods"}
    notices = {}
    for name in ATTACHMENT_EXAMPLES:
        envelope = data[name]
        assert set(envelope) == {"schema_version", "snapshot_id", "generated_at", "data"}
        assert envelope["schema_version"] == "citizen-api-v1" and str(UUID(envelope["snapshot_id"])) == envelope["snapshot_id"]
        assert set(envelope["data"]) == {"created_at", "data_kind", "mode", "timezone", "notice", "sources", "history"}
        notice, sources = envelope["data"]["notice"], envelope["data"]["sources"]
        assert set(notice) == base_keys
        refs = {source["document_version_id"]: source for source in sources}
        assert list(refs) == sorted(refs) and set(refs) == set(notice["source_version_ids"])
        for version, source in refs.items():
            assert set(source) == set(data["citizen-detail-response"]["data"]["sources"][0])
            assert source["text_sha256"] == texts[version]["text_sha256"]
        attached, slots = {}, set()
        for item in notice["attachments"]:
            assert set(item) == ATTACHMENT_KEYS and item["parent_document_version_id"] in refs
            assert type(item["position"]) is int and item["position"] >= 1
            assert (item["parent_document_version_id"], item["position"]) not in slots
            slots.add((item["parent_document_version_id"], item["position"]))
            assert type(item["file_name"]) is str and item["file_name"].strip()
            assert item["official_url"] is None or item["official_url"].startswith(("https://", "http://"))
            assert item["file_sha256"] is None or re.fullmatch("[0-9a-f]{64}", item["file_sha256"])
            assert item["role"] in {"notice", "form", "other", "unknown"}
            assert item["read_status"] in {"read", "partial", "failed", "unread"}
            assert (item["status_reason"] is None) == (item["read_status"] == "read")
            readable = item["read_status"] in {"read", "partial"}
            assert (item["document_version_id"] is not None) == readable
            if readable:  # 판독한 첨부는 별도 문서 버전으로 출처에 들어가고 받은 파일 hash가 있다.
                assert item["file_sha256"] and item["document_version_id"] in refs and item["document_version_id"] not in attached
                attached[item["document_version_id"]] = item
        assert not set(attached) & {item["parent_document_version_id"] for item in notice["attachments"]}
        evidence = {}
        for item in notice["evidence"]:
            base = {"evidence_id", "document_version_id", "block_id", "quote", "start_char", "end_char", "text_sha256"}
            assert base <= set(item) <= base | {"locator"} and item["evidence_id"] not in evidence
            evidence[item["evidence_id"]] = item
            doc = texts[item["document_version_id"]]
            assert item["document_version_id"] in refs and item["text_sha256"] == doc["text_sha256"]
            block = next(b["text"] for b in doc["block_index"] if b["block_id"] == item["block_id"])
            assert block[item["start_char"]:item["end_char"]] == item["quote"]
            assert item.get("locator") is not None or item["document_version_id"] not in attached  # 첨부 근거는 위치 필수
            if item.get("locator") is not None:
                check_locator(item["locator"])
        for name_ in CITIZEN_FACTS:
            check_fact(notice[name_], set(evidence))
        for period in notice["other_periods"]:
            check_fact(period, set(evidence), purpose_required=True)
            assert period["knowledge"] in {"known", "ambiguous"}
        forms = {version for version, item in attached.items() if item["role"] == "form"}
        for value in [notice[name_] for name_ in CITIZEN_FACTS] + notice["other_periods"]:
            if value["knowledge"] == "known":  # 빈 서식의 예시 날짜·빈칸은 사실값 근거가 아니다.
                assert not {evidence[i]["document_version_id"] for i in value["evidence_ids"]} & forms
        document_of = {version: source["document_id"] for version, source in refs.items()}
        links = {link["document_id"]: link for link in notice["document_links"]}
        assert len(links) == len(notice["document_links"]) and set(links) == set(document_of.values())
        for link in links.values():
            assert link["role"] in {"original", "correction", "cancellation", "repost"} and link["evidence_ids"]
            assert all(document_of[evidence[i]["document_version_id"]] == link["document_id"] for i in link["evidence_ids"])
        assert envelope["data"]["history"]["entries"][0]["after"] == {"notice": notice, "sources": sources}
        notices[name] = notice, evidence

    def items(notice_evidence, field):
        notice, evidence = notice_evidence
        return {(evidence[i].get("locator") or {}).get("item") for i in field["evidence_ids"]}

    namphung = notices["citizen-attachment-namphung"]
    notice = namphung[0]
    assert notice["event_id"] == "00505ed0-15f9-5a31-b7ab-684aa9b6d60b"
    assert notice["attachments"][0]["file_name"] == "주민공고문(남풍저수지).hwpx" and notice["attachments"][0]["read_status"] == "read"
    period = notice["application_period"]
    assert "2026. 11. 28. ~ 2026. 12. 12." in period["value"] and "의견서 제출" in period["purpose"] and "4" in items(namphung, period)
    assert notice["locations"]["value"] == "안성시청 제1별관 2층 건설관리과" and "5" in items(namphung, notice["locations"])
    regions = notice["regions"]
    assert "남풍리 580번지 일원" in regions["value"] and {None, "2"} <= items(namphung, regions) and "산15-4" in regions["check_note"]
    use = [p for p in notice["other_periods"] if p["purpose"] == "시설 사용 기간"]
    assert len(use) == 1 and "2031" in use[0]["value"] and "3" in items(namphung, use[0])
    # 프런트의 '지난 소식 숨김'은 신청 기간·진행 일정의 known 값만 보므로 시설 사용 기간이 섞이면 안 된다.
    assert "2031" not in json.dumps([notice["application_period"]["value"], notice["occurrences"]["value"]])
    assert missing_text(notice["cost"], notice["attachments"]) == "확인한 자료에 미기재"
    partial = notices["citizen-attachment-partial"][0]
    assert missing_text(partial["cost"], partial["attachments"]) == "첨부파일 확인 필요"
    assert partial["application_method"]["knowledge"] == "ambiguous" and partial["application_period"]["knowledge"] == "known"
    assert {a["read_status"] for a in partial["attachments"]} == {"partial", "failed", "unread"}
    forms = notices["citizen-attachment-forms"][0]
    assert missing_text(forms["cost"], forms["attachments"]) == "확인한 자료에 미기재"
    assert [a["role"] for a in forms["attachments"]].count("form") == 2
    conflict, conflict_evidence = notices["citizen-attachment-conflict"]
    disputed = conflict["application_period"]
    assert disputed["knowledge"] == "ambiguous" and conflict["relations"][0]["type"] == "corrects"
    assert len({conflict_evidence[i]["document_version_id"] for i in disputed["evidence_ids"]}) >= 2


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
    check_attachment_examples(data)
    print(f"PASS: {len(data)} JSON files; legacy/citizen list/detail/source/AI evidence consistent; attachment proposal checked (synthetic except Namphung sample).")


if __name__ == "__main__":
    main()
