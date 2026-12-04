package kr.ac.myai.backend;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Pattern;

/**
 * 첨부 근거 계약 예시(contracts/examples/citizen-attachment-*.json)를 검토 입력(citizen-reviewed-import-v1)으로 되돌리는 시험 도우미.
 * 공개 응답에 없는 값(첨부 원래 이름·공개 제한 문서 연결·원문 글자)은 계약의 검토본·문서 고정본에서 가져온다.
 */
final class CitizenAttachmentExamples {
    static final String FACTS = "application_period occurrences regions locations residency_requirement target eligibility application_method preparation cost recruitment lifecycle";
    static final String[] NAMES = {"namphung", "partial", "forms", "conflict"};
    private static final Path FOLDER = Path.of("../contracts/examples");
    private static final Pattern UUID_TEXT = Pattern.compile("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}");
    final ObjectMapper mapper = new ObjectMapper();
    final Map<String, JsonNode> texts = new HashMap<>();
    final JsonNode reviews;
    private final Map<String, String> ids = new HashMap<>();

    CitizenAttachmentExamples() throws IOException {
        for (var doc : read("citizen-attachment-sources").path("documents")) texts.put(doc.path("document_version_id").asText(), doc);
        // 기존 합성 상세 예제(첨부 정보 없음)의 원문은 백엔드 입력 예제에 있다.
        for (var doc : mapper.readTree(Path.of("examples/citizen-reviewed-import.json").toFile()).path("documents")) texts.put(doc.path("document_version_id").asText(), doc);
        reviews = read("citizen-attachment-review").path("revisions");
    }

    JsonNode read(String name) throws IOException { return mapper.readTree(FOLDER.resolve(name + ".json").toFile()); }

    /** 예시 응답의 data(created_at·data_kind·notice·sources·history). 'legacy'는 첨부 정보가 없는 기존 상세 예제다. */
    JsonNode example(String name) throws IOException {
        return read(name.equals("legacy") ? "citizen-detail-response" : "citizen-attachment-" + name).path("data");
    }

    /** 공개 상태({notice, sources})와 그 revision의 검토본으로 입력을 만든다. 원문 파일은 {@link #writeSources}가 쓴다. */
    ObjectNode input(JsonNode state, String kind, long expectedRevisionNo) {
        JsonNode notice = state.path("notice");
        JsonNode review = reviews.path(notice.path("revision_id").asText());
        var published = new HashMap<String, JsonNode>();
        state.path("sources").forEach(source -> published.put(source.path("document_version_id").asText(), source));
        var input = mapper.createObjectNode().put("schema_version", "citizen-reviewed-import-v1").put("data_kind", kind);
        var documents = input.putArray("documents");
        var evidence = input.putArray("evidence");
        notice.path("evidence").forEach(item -> evidence.add(item.deepCopy()));
        var event = mapper.createObjectNode().put("event_id", notice.path("event_id").asText());
        var links = event.putArray("document_links");
        var linked = new HashSet<String>();
        for (var link : notice.path("document_links")) { links.add(link.deepCopy()); linked.add(link.path("document_id").asText()); }
        for (var id : review.path("source_version_ids")) {
            String version = id.asText();
            JsonNode fixed = texts.get(version);
            String hash = fixed.path("text_sha256").asText();
            // 공개 응답에 출처가 없는 문서(공개 제한 등)는 같은 공지의 본문 출처 값으로 D03을 채운다(합성).
            ObjectNode document = (published.containsKey(version) ? published.get(version) : state.path("sources").get(0)).deepCopy();
            document.put("document_id", fixed.path("document_id").asText()).put("document_version_id", version).put("text_sha256", hash);
            if (!published.containsKey(version)) document.put("title", "첨부 문서(합성)");
            document.put("version_no", 1).put("raw_asset_path", version + ".txt").put("raw_sha256", hash)
                    .put("cleaned_text", fixed.path("cleaned_text").asText()).put("preprocessing_version", "manual-v1")
                    .put("use_review", "allowed").put("use_note", "계약 예시 시험 자료").put("collection_method", "synthetic_manual");
            document.set("block_index", fixed.path("block_index").deepCopy());
            document.putArray("redaction_log");
            int index = 0;
            for (var check : document.path("checks")) {
                ((ObjectNode) check).put("check_id", UUID.nameUUIDFromBytes((version + index++).getBytes(StandardCharsets.UTF_8)).toString())
                        .put("reviewer_id", "synthetic-reviewer").put("text_sha256", hash).put("note", "계약 예시 대조");
            }
            documents.add(document);
            if (linked.add(fixed.path("document_id").asText())) {
                // 공개 응답에 연결이 없는 문서도 검토본에서는 근거와 함께 연결돼 있어야 한다.
                JsonNode block = fixed.path("block_index").get(0);
                String quote = block.path("text").asText();
                var locator = evidence.addObject().put("evidence_id", "private-" + version).put("document_version_id", version)
                        .put("block_id", block.path("block_id").asText()).put("quote", quote).put("start_char", 0)
                        .put("end_char", quote.codePointCount(0, quote.length())).put("text_sha256", hash)
                        .putObject("locator").put("kind", "text").putNull("item");
                locator.set("page", block.path("page").deepCopy());
                locator.putNull("table").putNull("row").putNull("column").putNull("image");
                links.addObject().put("document_id", fixed.path("document_id").asText()).put("role", "original").putArray("evidence_ids").add("private-" + version);
            }
        }
        var relations = event.putArray("relations");
        for (var relation : notice.path("relations")) relations.add(((ObjectNode) relation.deepCopy()).put("reviewed_by", "synthetic-reviewer"));
        event.putArray("suspected_duplicate_ids");
        event.put("split_group_id", UUID.nameUUIDFromBytes(("split" + notice.path("event_id").asText()).getBytes(StandardCharsets.UTF_8)).toString())
                .put("expected_revision_no", expectedRevisionNo);
        var revision = event.putObject("revision").put("revision_id", notice.path("revision_id").asText())
                .put("event_id", notice.path("event_id").asText()).put("revision_no", expectedRevisionNo + 1);
        for (String field : ("title categories " + FACTS).split(" ")) revision.set(field, notice.get(field).deepCopy());
        if (notice.has("other_periods")) revision.set("other_periods", notice.get("other_periods").deepCopy());
        if (notice.has("attachments")) {
            revision.set("attachments", review.path("attachments").deepCopy());
            revision.set("restricted_document_version_ids", review.path("restricted_document_version_ids").deepCopy());
        }
        revision.putArray("human_overrides");
        revision.put("review_status", "needs_review").put("reviewer_id", "synthetic-reviewer").put("reviewed_at", "2026-12-04T03:00:00Z")
                .put("publication_intent", "hidden").put("origin", "human");
        revision.set("source_version_ids", review.path("source_version_ids").deepCopy());
        revision.putArray("originating_run_ids");
        input.putArray("events").add(event);
        return input;
    }

    /** 검토본 고정본에만 있는 revision(공유 문서 후보)의 가장 작은 공개 상태: 사실은 모두 미기재다. */
    ObjectNode minimalState(String revisionId, JsonNode sourcesOfSameBody) {
        JsonNode review = reviews.path(revisionId);
        var notice = mapper.createObjectNode().put("event_id", review.path("event_id").asText()).put("revision_id", revisionId).put("title", "합성 공유 문서 공지");
        notice.putArray("categories").add("living");
        for (String field : FACTS.split(" ")) notice.putObject(field).putNull("value").put("knowledge", "not_stated").put("reason", "합성 원문에 없음").putArray("evidence_ids");
        notice.putArray("attachments");
        notice.putArray("document_links");
        notice.putArray("relations");
        notice.putArray("evidence");
        var state = mapper.createObjectNode();
        state.set("notice", notice);
        state.set("sources", sourcesOfSameBody.deepCopy());
        return state;
    }

    /** 입력의 문서마다 원문 파일을 쓴다(정리된 글자를 원문 바이트로 쓴다). */
    void writeSources(JsonNode input, Path root) throws IOException {
        for (var document : input.path("documents")) {
            Files.writeString(root.resolve(document.path("raw_asset_path").asText()), document.path("cleaned_text").asText());
        }
    }

    /** DB를 함께 쓰는 시험이 서로 부딪히지 않게 모든 UUID를 이 도우미 안에서 일관되게 바꾼다. */
    <T extends JsonNode> T remap(T node) throws IOException {
        String text = UUID_TEXT.matcher(node.toString()).replaceAll(match -> remap(match.group()));
        @SuppressWarnings("unchecked") T result = (T) mapper.readTree(text);
        return result;
    }

    String remap(String id) {
        String mapped = ids.get(id);
        if (mapped == null) {
            mapped = UUID.randomUUID().toString();
            ids.put(id, mapped);
            ids.put(mapped, mapped); // 이미 바꾼 값을 다시 넘겨도 그대로 둔다.
        }
        return mapped;
    }
}
