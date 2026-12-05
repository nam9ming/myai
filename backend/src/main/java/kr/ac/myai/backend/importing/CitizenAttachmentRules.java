package kr.ac.myai.backend.importing;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.node.JsonNodeFactory;
import com.fasterxml.jackson.databind.node.NullNode;
import com.fasterxml.jackson.databind.node.ObjectNode;

import java.net.URI;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * 첨부 근거 계약(contracts/citizen-attachment-evidence.md)의 선택 키 규칙.
 * 검토 입력·조회 검증·새 발행 검증이 같은 규칙을 쓰도록 한곳에 둔다.
 * 선택 키가 없는 기존 revision·공개본에는 아무 조건도 더하지 않는다.
 */
public final class CitizenAttachmentRules {
    /** 호출하는 쪽의 오류 형식(입력 422·공개본 검증 실패)으로 거부한다. */
    public interface Check { void check(boolean condition, String field); }

    private static final String RELATION_FIELDS = "from_document_id to_document_id type reason created_at";
    private static final Set<String> ATTACHMENT_KEYS = Set.of("parent_document_version_id", "position", "file_name", "official_url",
            "file_sha256", "document_version_id", "role", "read_status", "disclosure", "status_reason");
    private static final Set<String> LOCATOR_KEYS = Set.of("kind", "item", "page", "table", "row", "column", "image");
    private static final Set<String> PLACE_CODES = Set.of("event_venue", "project_area", "application_office", "submission");
    /** 지도 핀과 동네 필터에 쓰는 장소. 접수처·제출처는 상세에만 보인다. */
    public static final Set<String> MAP_CODES = Set.of("event_venue", "project_area");
    // 아래 패턴은 계약 예시 검증기(contracts/validate_examples.py)와 같다. Python의 \d·\w처럼 유니코드 기준으로 읽는다.
    private static final Pattern ITEM = Pattern.compile("\\d{1,3}(?:-\\d{1,3}){0,3}|[가-힣]|[A-Za-z]|[ⅰ-ⅻⅠ-Ⅻ]{1,4}", Pattern.UNICODE_CHARACTER_CLASS);
    // 휴대전화·주민번호·전자우편. 이름·주소는 잡지 못하므로 사람 검토를 대신하지 않는다.
    private static final Pattern PRIVATE = Pattern.compile(
            "(?<!\\d)01[016-9]-?\\d{3,4}-?\\d{4}(?!\\d)|(?<!\\d)\\d{6}-?[1-4]\\d{6}(?!\\d)|[\\w.+-]+@[\\w-]+\\.[\\w.]+", Pattern.UNICODE_CHARACTER_CLASS);
    // shortcut: 세션·서명·일회성 주소는 query 키 이름으로만 거른다. 값에 든 서명이나 새 서명 방식이 나오면 규칙에 더한다.
    private static final Pattern UNSAFE_QUERY_KEY = Pattern.compile("token|signature|session|expir|credential|secret|passw(?:or)?d"
            + "|(?:service|api|access|private|client)_?key|file_?path|file_?nm|^x-amz-|^(?:sig|sign|pwd|auth|authorization|auth_?key)$",
            Pattern.CASE_INSENSITIVE);
    // shortcut: 접수처·제출처 판정은 사람 검토가 기준이다. 이 단어 규칙은 용도 쌍이 빠진 장소를 일부 찾는 보조 수단이라
    // 단어가 없는 접수처는 잡지 못한다. 쌍이 있으면 검토자가 고른 코드를 그대로 따른다(계약: 사람 판정 우선).
    private static final Pattern OFFICE_WORDS = Pattern.compile("제출|접수|열람");
    private static final int QUOTE_LIMIT = 300, NOTICE_QUOTE_LIMIT = 2000, NOTE_LIMIT = 200, PURPOSE_LIMIT = 100, FILE_NAME_LIMIT = 255;

    private CitizenAttachmentRules() { }

    /** 비공개 검토본(revision)의 첨부·공개 제한 규칙. 공개본에는 제한 문서 ID가 남지 않아 입력·발행 때만 볼 수 있다. */
    public static void review(JsonNode revision, Check check) {
        var sources = strings(revision.path("source_version_ids"));
        var restricted = new HashSet<String>();
        if (revision.has("restricted_document_version_ids")) {
            JsonNode ids = revision.get("restricted_document_version_ids");
            check.check(ids.isArray(), "restricted_document_version_ids");
            for (JsonNode id : ids) check.check(id.isTextual() && sources.contains(id.textValue()) && restricted.add(id.textValue()), "restricted_document_version_ids");
        }
        JsonNode attachments = revision.path("attachments");
        check.check(attachments.isMissingNode() || attachments.isNull() || attachments.isArray(), "attachments");
        var keys = new HashSet<>(ATTACHMENT_KEYS);
        keys.add("public_file_name");
        var versions = new HashSet<String>();
        for (JsonNode item : attachments) {
            check.check(item.isObject() && names(item).equals(keys), "attachments");
            // file_name은 비공개 원래 이름이고, 공개본에는 승인한 public_file_name만 나간다.
            check.check(textOrNull(item.path("file_name")) && textOrNull(item.path("public_file_name")), "attachments.file_name");
            JsonNode version = item.path("document_version_id");
            boolean open = "public".equals(item.path("disclosure").textValue());
            // 판독한 첨부는 공개 제한이어도 D03 버전에 연결한다. 읽지 못한 첨부에는 버전이 없다.
            // 첨부마다 D03 버전이 따로 있다. 제한 첨부는 투영에서 버전이 지워지므로 같은 버전을 두 번 쓰는지 여기서 본다.
            if (Set.of("read", "partial").contains(item.path("read_status").asText())) {
                check.check(version.isTextual() && sources.contains(version.textValue()) && versions.add(version.textValue()), "attachments.document_version_id");
            } else check.check(version.isNull(), "attachments.document_version_id");
            check.check(!open || !item.path("public_file_name").isNull(), "attachments.public_file_name");
            check.check(version.isNull() || restricted.contains(version.textValue()) != open, "attachments.disclosure");
        }
    }

    /**
     * 공개 제한 첨부도 부모 본문 문서와 공식 주소·문서 역할이 같아야 한다.
     * 투영하면 제한 첨부의 문서 버전이 지워져 {@link #verify}가 이 대조를 하지 못하므로 검토 입력에서 본다.
     * sources는 문서 버전 → document_id·official_url을 가진 입력 문서다.
     */
    public static void restrictedParents(JsonNode event, JsonNode revision, Map<String, JsonNode> sources, Check check) {
        var roles = new HashMap<String, String>();
        for (JsonNode link : event.path("document_links")) roles.put(link.path("document_id").asText(), link.path("role").asText());
        for (JsonNode item : revision.path("attachments")) {
            JsonNode version = item.path("document_version_id");
            if (!version.isTextual() || "public".equals(item.path("disclosure").textValue())) continue;
            JsonNode own = sources.get(version.textValue()), parent = sources.get(item.path("parent_document_version_id").asText());
            check.check(own != null && parent != null, "attachments.parent_document_version_id");
            if (own == null || parent == null) continue;
            check.check(own.path("official_url").equals(parent.path("official_url")), "sources.official_url");
            String role = roles.get(own.path("document_id").asText());
            check.check(role != null && role.equals(roles.get(parent.path("document_id").asText())), "document_links.role");
        }
    }

    /**
     * 검토본 revision을 공개 notice로 투영한다. 공개 제한 문서 버전과 그 인용, 공개 버전이 남지 않은 문서의 연결·관계는 뺀다.
     * 선택 키는 있을 때만 싣는다. 선택 키가 없는 revision은 예전과 같은 키·순서(같은 canonical bytes)를 낸다.
     */
    public static ObjectNode project(JsonNode event, JsonNode revision, Iterable<JsonNode> evidence, Map<String, String> documentOf, Check check) {
        var restricted = strings(revision.path("restricted_document_version_ids"));
        var withheld = new HashSet<String>();
        for (JsonNode item : evidence) if (restricted.contains(item.path("document_version_id").asText())) withheld.add(item.path("evidence_id").asText());
        var notice = JsonNodeFactory.instance.objectNode();
        for (String field : ("event_id revision_id title categories " + ReviewedImportReader.CITIZEN_FACT_NAMES).split(" ")) copy(notice, revision, field, check);
        if (revision.has("other_periods")) notice.set("other_periods", revision.get("other_periods").deepCopy());
        if (revision.has("attachments")) notice.set("attachments", publicAttachments(revision.get("attachments")));
        check.check(revision.has("source_version_ids"), "source_version_ids");
        var versions = notice.putArray("source_version_ids");
        var hidden = new HashSet<String>();
        var shown = new HashSet<String>();
        for (JsonNode id : revision.path("source_version_ids")) {
            String document = documentOf.get(id.asText());
            check.check(document != null, "source_version_ids");
            if (restricted.contains(id.asText())) hidden.add(document);
            else { shown.add(document); versions.add(id.deepCopy()); }
        }
        // 공개 결정의 단위는 문서 버전이다. 공개 버전이 하나라도 남은 문서는 연결·관계를 유지하고 제한한 버전의 인용만 뺀다.
        hidden.removeAll(shown);
        check.check(event.has("document_links"), "document_links");
        var links = notice.putArray("document_links");
        for (JsonNode link : event.path("document_links")) {
            if (hidden.contains(link.path("document_id").asText())) continue;
            JsonNode copy = link.deepCopy();
            if (!withheld.isEmpty() && copy.path("evidence_ids").isArray()) {
                var kept = ((ObjectNode) copy).putArray("evidence_ids");
                for (JsonNode id : link.path("evidence_ids")) if (!withheld.contains(id.asText())) kept.add(id.deepCopy());
                // 공개 인용이 하나도 남지 않으면 그 문서를 공개 출처로 둘 근거가 없다.
                check.check(!kept.isEmpty(), "document_links.evidence_ids");
            }
            links.add(copy);
        }
        check.check(event.path("relations").isArray(), "relations");
        var relations = notice.putArray("relations");
        for (JsonNode relation : event.path("relations")) {
            if (hidden.contains(relation.path("from_document_id").asText()) || hidden.contains(relation.path("to_document_id").asText())) continue;
            var item = relations.addObject();
            for (String field : RELATION_FIELDS.split(" ")) copy(item, relation, field, check);
        }
        var selected = ReviewedImportReader.citizenEvidenceIds(notice, notice);
        var citations = notice.putArray("evidence");
        for (JsonNode item : evidence) {
            if (selected.contains(item.path("evidence_id").asText()) && !restricted.contains(item.path("document_version_id").asText())) citations.add(item.deepCopy());
        }
        return notice;
    }

    private static JsonNode publicAttachments(JsonNode attachments) {
        if (!attachments.isArray()) return attachments.deepCopy();
        var result = JsonNodeFactory.instance.arrayNode();
        for (JsonNode item : attachments) {
            // 공개 제한 첨부는 위치·성격·상태와 승인한 파일명만 남긴다.
            boolean open = "public".equals(item.path("disclosure").textValue());
            var target = result.addObject();
            target.set("parent_document_version_id", value(item, "parent_document_version_id"));
            target.set("position", value(item, "position"));
            target.set("file_name", value(item, "public_file_name"));
            for (String key : List.of("official_url", "file_sha256", "document_version_id")) target.set(key, open ? value(item, key) : NullNode.instance);
            for (String key : List.of("role", "read_status", "disclosure", "status_reason")) target.set(key, value(item, key));
        }
        return result;
    }

    /**
     * 공개 notice의 선택 키를 공개본 자체로 검증한다(조회 검증). sources는 문서 버전 → document_id·official_url을 가진 출처다.
     * 과거 공개본·복구본도 이 검사를 받으므로 개인정보·길이·새 링크 정책은 넣지 않는다({@link #publish}).
     */
    public static void verify(JsonNode notice, Map<String, JsonNode> sources, Check check) {
        var versions = strings(notice.path("source_version_ids"));
        var evidence = new HashMap<String, JsonNode>();
        for (JsonNode item : notice.path("evidence")) evidence.put(item.path("evidence_id").asText(), item);
        var roles = new HashMap<String, String>();
        for (JsonNode link : notice.path("document_links")) roles.put(link.path("document_id").asText(), link.path("role").asText());
        JsonNode attachments = notice.path("attachments");
        check.check(attachments.isMissingNode() || attachments.isNull() || attachments.isArray(), "attachments");
        var attached = new HashMap<String, JsonNode>();
        var parents = new HashSet<String>();
        var slots = new HashSet<String>();
        for (JsonNode item : attachments) {
            check.check(item.isObject() && names(item).equals(ATTACHMENT_KEYS), "attachments");
            String parent = item.path("parent_document_version_id").textValue();
            check.check(parent != null && versions.contains(parent) && sources.containsKey(parent), "attachments.parent_document_version_id");
            JsonNode position = item.path("position");
            check.check(position.isIntegralNumber() && position.canConvertToInt() && position.intValue() >= 1
                    && slots.add(parent + "#" + position.intValue()), "attachments.position");
            check.check(Set.of("notice", "form", "other", "unknown").contains(item.path("role").asText()), "attachments.role");
            String status = item.path("read_status").asText();
            check.check(Set.of("read", "partial", "failed", "unread").contains(status), "attachments.read_status");
            check.check(Set.of("public", "restricted").contains(item.path("disclosure").asText()), "attachments.disclosure");
            boolean open = item.path("disclosure").asText().equals("public");
            boolean read = status.equals("read") || status.equals("partial");
            check.check(textOrNull(item.path("status_reason")) && item.path("status_reason").isNull() == (status.equals("read") && open), "attachments.status_reason");
            check.check(textOrNull(item.path("file_name")) && (!open || !item.path("file_name").isNull()), "attachments.file_name");
            JsonNode hash = item.path("file_sha256"), url = item.path("official_url"), version = item.path("document_version_id");
            check.check(hash.isNull() || hash.isTextual() && hash.textValue().matches("[0-9a-f]{64}"), "attachments.file_sha256");
            check.check(url.isNull() || url.isTextual() && url(url.textValue()), "attachments.official_url");
            check.check(open || hash.isNull() && url.isNull(), "attachments.disclosure");
            // 판독한 공개 첨부만 공개 문서 버전을 가진다.
            check.check(version.isNull() != (open && read), "attachments.document_version_id");
            if (!version.isNull()) {
                String id = version.textValue();
                check.check(id != null && !hash.isNull() && versions.contains(id) && sources.containsKey(id) && attached.putIfAbsent(id, item) == null,
                        "attachments.document_version_id");
                // 첨부 문서의 출처 주소는 공식 공고 상세(부모 본문 문서)와 같고, 문서 역할도 부모를 따른다.
                check.check(sources.get(id).path("official_url").equals(sources.get(parent).path("official_url")), "sources.official_url");
                String role = roles.get(sources.get(id).path("document_id").asText());
                check.check(role != null && role.equals(roles.get(sources.get(parent).path("document_id").asText())), "document_links.role");
            }
            parents.add(parent);
        }
        check.check(Collections.disjoint(attached.keySet(), parents), "attachments.parent_document_version_id");
        var forms = new HashSet<String>();
        attached.forEach((version, item) -> { if (item.path("role").asText().equals("form")) forms.add(version); });
        for (JsonNode item : notice.path("evidence")) {
            JsonNode locator = item.path("locator");
            boolean present = !locator.isMissingNode() && !locator.isNull();
            // 첨부 근거에는 위치가 필수다(본문 근거는 생략할 수 있다).
            check.check(present || !attached.containsKey(item.path("document_version_id").asText()), "evidence.locator");
            if (present) locator(locator, check);
        }
        for (String name : ReviewedImportReader.CITIZEN_FACT_NAMES.split(" ")) fact(notice.path(name), evidence, forms, false, check);
        JsonNode periods = notice.path("other_periods");
        check.check(periods.isMissingNode() || periods.isNull() || periods.isArray(), "other_periods");
        for (JsonNode period : periods) fact(period, evidence, forms, true, check);
        places(notice.path("locations"), evidence, check);
    }

    public static void locator(JsonNode locator, Check check) {
        check.check(locator.isObject() && names(locator).equals(LOCATOR_KEYS), "evidence.locator");
        String kind = locator.path("kind").asText();
        check.check(Set.of("text", "table_cell", "image").contains(kind), "evidence.locator.kind");
        JsonNode item = locator.path("item");
        check.check(item.isNull() || item.isTextual() && ITEM.matcher(item.textValue()).matches(), "evidence.locator.item");
        for (String key : List.of("page", "table", "row", "column", "image")) {
            JsonNode number = locator.path(key);
            check.check(number.isNull() || number.isIntegralNumber() && number.canConvertToInt() && number.intValue() >= 1, "evidence.locator." + key);
        }
        long cell = List.of("table", "row", "column").stream().filter(key -> !locator.path(key).isNull()).count();
        check.check(cell == (kind.equals("table_cell") ? 3 : 0), "evidence.locator.table");
        check.check(locator.path("image").isNull() != kind.equals("image"), "evidence.locator.image");
    }

    private static void fact(JsonNode value, Map<String, JsonNode> evidence, Set<String> forms, boolean period, Check check) {
        check.check(textOrNull(value.path("purpose")), "field_value.purpose");
        check.check(textOrNull(value.path("check_note")), "field_value.check_note");
        String knowledge = value.path("knowledge").asText();
        boolean known = knowledge.equals("known");
        // check_note는 값은 맞지만 다른 표기가 있을 때만 쓴다.
        check.check(known || !value.hasNonNull("check_note"), "field_value.check_note");
        if (period) check.check(value.hasNonNull("purpose") && (known || knowledge.equals("ambiguous")), "other_periods");
        for (JsonNode id : value.path("evidence_ids")) {
            // 공개 사실값은 공개 근거만 쓴다. 빈 서식의 빈칸·작성 예시도 사실 근거가 아니다.
            JsonNode cited = evidence.get(id.asText());
            check.check(cited != null && !(known && forms.contains(cited.path("document_version_id").asText())), "field_value.evidence_ids");
        }
    }

    private static void places(JsonNode locations, Map<String, JsonNode> evidence, Check check) {
        if (!locations.has("place_purposes")) return;
        JsonNode pairs = locations.get("place_purposes");
        // 생략은 되지만 명시적 null·객체는 받지 않는다.
        check.check(pairs.isArray() && locations.path("knowledge").asText().equals("known"), "locations.place_purposes");
        var values = new ArrayList<String>();
        JsonNode value = locations.path("value");
        if (value.isArray()) value.forEach(item -> values.add(item.asText())); else values.add(value.asText());
        var allowed = strings(locations.path("evidence_ids"));
        var listed = new ArrayList<String>();
        for (JsonNode pair : pairs) {
            check.check(pair.isObject() && names(pair).equals(Set.of("value", "code", "evidence_ids")) && pair.path("value").isTextual()
                    && PLACE_CODES.contains(pair.path("code").asText()), "locations.place_purposes");
            String place = pair.path("value").textValue();
            listed.add(place);
            JsonNode ids = pair.path("evidence_ids");
            check.check(ids.isArray() && !ids.isEmpty(), "locations.place_purposes.evidence_ids");
            boolean quoted = false;
            for (JsonNode id : ids) {
                check.check(id.isTextual() && allowed.contains(id.textValue()) && evidence.containsKey(id.textValue()), "locations.place_purposes.evidence_ids");
                quoted |= evidence.get(id.textValue()).path("quote").asText().contains(place);
            }
            // 값은 그 근거 인용에 그대로 나와야 한다.
            check.check(quoted, "locations.place_purposes.value");
        }
        // 쌍의 값 순서가 locations.value와 같아야 코드가 어느 장소의 것인지 어긋나지 않는다.
        check.check(listed.equals(values), "locations.place_purposes");
    }

    /**
     * 검토 입력과 새 발행에만: 사실과 그 밖의 기간은 확인 상태와 무관하게 서식 문서를 인용하지 않는다.
     * 조회 검증({@link #verify})은 확정한 사실만 본다. 이미 발행된 공개본과 복구본의 조회를 새로 막지 않기 위해서다.
     */
    public static void formFree(JsonNode notice, Check check) {
        var forms = new HashSet<String>();
        for (JsonNode item : notice.path("attachments")) {
            if (item.path("role").asText().equals("form") && item.hasNonNull("document_version_id")) forms.add(item.path("document_version_id").asText());
        }
        if (forms.isEmpty()) return;
        var cited = new HashMap<String, String>();
        for (JsonNode item : notice.path("evidence")) cited.put(item.path("evidence_id").asText(), item.path("document_version_id").asText());
        var facts = new ArrayList<JsonNode>();
        for (String name : ReviewedImportReader.CITIZEN_FACT_NAMES.split(" ")) facts.add(notice.path(name));
        notice.path("other_periods").forEach(facts::add);
        for (JsonNode fact : facts) {
            for (JsonNode id : fact.path("evidence_ids")) check.check(!forms.contains(cited.get(id.asText())), "field_value.evidence_ids");
        }
    }

    /**
     * 새 발행 검증. 이번에 발행하는 notice에만 적용한다.
     * 과거 공개본·복구본을 읽는 조회 검증에는 넣지 않는다(이미 발행된 bytes는 고칠 수 없다).
     */
    public static void publish(JsonNode notice, Check check) {
        formFree(notice, check);
        var evidence = new HashMap<String, JsonNode>();
        for (JsonNode item : notice.path("evidence")) evidence.put(item.path("evidence_id").asText(), item);
        var attached = new HashSet<String>();
        for (JsonNode item : notice.path("attachments")) {
            check.check(clean(item.path("status_reason"), NOTE_LIMIT), "attachments.status_reason");
            check.check(clean(item.path("file_name"), FILE_NAME_LIMIT), "attachments.file_name");
            check.check(item.path("official_url").isNull() || publishUrl(item.path("official_url").asText()), "attachments.official_url");
            if (item.hasNonNull("document_version_id")) attached.add(item.path("document_version_id").asText());
        }
        int total = 0;
        for (JsonNode item : notice.path("evidence")) {
            if (!attached.contains(item.path("document_version_id").asText())) continue;
            total += length(item.path("quote").asText());
            check.check(clean(item.path("quote"), QUOTE_LIMIT), "evidence.quote");
        }
        check.check(total <= NOTICE_QUOTE_LIMIT, "evidence.quote");
        var facts = new ArrayList<JsonNode>();
        for (String name : ReviewedImportReader.CITIZEN_FACT_NAMES.split(" ")) facts.add(notice.path(name));
        notice.path("other_periods").forEach(facts::add);
        for (JsonNode fact : facts) {
            check.check(clean(fact.path("reason"), Integer.MAX_VALUE), "field_value.reason");
            check.check(clean(fact.path("purpose"), PURPOSE_LIMIT), "field_value.purpose");
            check.check(clean(fact.path("check_note"), NOTE_LIMIT), "field_value.check_note");
        }
        for (JsonNode relation : notice.path("relations")) check.check(clean(relation.path("reason"), Integer.MAX_VALUE), "relations.reason");
        JsonNode locations = notice.path("locations");
        // 첨부를 확인한(새로 검토한) 공지의 확정된 접수처·제출처에는 용도 쌍이 필수다. 기존 공개본과 attachments=null 공지는 그대로 둔다.
        // 확정하지 않은 장소(ambiguous·not_stated)는 쌍을 가질 수 없으므로 근거에 그 단어가 있어도 요구하지 않는다.
        if (!locations.has("place_purposes") && notice.path("attachments").isArray() && locations.path("knowledge").asText().equals("known")) {
            check.check(!office(locations.path("evidence_ids"), evidence), "locations.place_purposes");
        }
    }

    /** 새 발행에만 더하는 링크 정책: 경로 매개변수(;jsessionid)와 세션·서명·일회성 query 키를 거부한다. */
    public static boolean publishUrl(String url) {
        try {
            URI uri = URI.create(url);
            // 풀어 쓴 경로로 본다. %3B로 적은 세미콜론도 서버가 풀어 해석할 수 있고 세션 값이 글자로 남는다.
            if (uri.getPath() != null && uri.getPath().contains(";")) return false;
            if (uri.getRawQuery() == null) return true;
            for (String part : uri.getRawQuery().split("&")) {
                String key = part.contains("=") ? part.substring(0, part.indexOf('=')) : part;
                try { key = URLDecoder.decode(key, StandardCharsets.UTF_8); }
                catch (IllegalArgumentException ignored) { /* 풀 수 없는 % 표기는 원래 글자로 대조한다. */ }
                if (UNSAFE_QUERY_KEY.matcher(key).find()) return false;
            }
            return true;
        } catch (IllegalArgumentException ex) { return false; }
    }

    /** 지금 Java 링크 규칙(조회 검증): 8192자 이하, URI 문법, 소문자 http/https, host 필수, 사용자 정보 금지. */
    private static boolean url(String url) {
        if (url.length() > 8192) return false;
        try {
            URI uri = URI.create(url);
            return ("http".equals(uri.getScheme()) || "https".equals(uri.getScheme())) && uri.getHost() != null && uri.getUserInfo() == null;
        } catch (IllegalArgumentException ex) { return false; }
    }

    private static boolean office(JsonNode ids, Map<String, JsonNode> evidence) {
        for (JsonNode id : ids) {
            JsonNode cited = evidence.get(id.asText());
            if (cited != null && OFFICE_WORDS.matcher(cited.path("quote").asText()).find()) return true;
        }
        return false;
    }

    private static boolean clean(JsonNode text, int limit) {
        return !text.isTextual() || length(text.textValue()) <= limit && !PRIVATE.matcher(text.textValue()).find();
    }

    private static int length(String text) { return text.codePointCount(0, text.length()); }

    private static boolean textOrNull(JsonNode value) {
        return value.isMissingNode() || value.isNull() || value.isTextual() && !value.textValue().isBlank();
    }

    private static void copy(ObjectNode target, JsonNode source, String field, Check check) {
        check.check(source.has(field), field);
        target.set(field, source.get(field).deepCopy());
    }

    private static JsonNode value(JsonNode item, String key) { return item.has(key) ? item.get(key).deepCopy() : NullNode.instance; }

    private static Set<String> names(JsonNode node) {
        var names = new HashSet<String>();
        node.fieldNames().forEachRemaining(names::add);
        return names;
    }

    private static Set<String> strings(JsonNode array) {
        var values = new LinkedHashSet<String>();
        array.forEach(value -> values.add(value.asText()));
        return values;
    }
}
