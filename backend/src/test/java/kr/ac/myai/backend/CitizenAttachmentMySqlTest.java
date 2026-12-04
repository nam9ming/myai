package kr.ac.myai.backend;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import kr.ac.myai.backend.importing.ReviewedImportReader;
import kr.ac.myai.backend.publication.PublicationCommand;
import kr.ac.myai.backend.publication.PublicationCommandReader;
import kr.ac.myai.backend.publication.PublicationException;
import kr.ac.myai.backend.service.PublicationService;
import kr.ac.myai.backend.service.ReviewedImportService;
import kr.ac.myai.backend.service.SnapshotExportService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import static org.assertj.core.api.Assertions.*;

/**
 * 첨부 근거 계약 예시를 실제 경로(검토 입력 → 승인 → 시민 발행 → HTTP 조회 → 복구)로 통과시킨다.
 * 계약 문서의 '발행 → 복구 → 이력 조회' 시나리오를 호환판에서 확인한다.
 */
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = "app.calculation.workdir=")
@ActiveProfiles("public")
@EnabledIfEnvironmentVariable(named = "MYAI_MYSQL_TESTS", matches = "true")
class CitizenAttachmentMySqlTest {
    @Autowired JdbcTemplate jdbc;
    @Autowired ReviewedImportReader imports;
    @Autowired ReviewedImportService importer;
    @Autowired PublicationCommandReader commands;
    @Autowired PublicationService publication;
    @Autowired SnapshotExportService exports;
    @LocalServerPort int port;
    @TempDir Path root;
    final ObjectMapper mapper = new ObjectMapper();
    final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();
    final Set<String> ownedSnapshots = new HashSet<>();
    boolean testDatabaseVerified;
    CitizenAttachmentExamples examples;

    @DynamicPropertySource
    static void testDatabase(DynamicPropertyRegistry registry) {
        String url = System.getenv("DB_URL");
        if (url == null || !url.startsWith("jdbc:mysql://")
                || !Set.of("/myai_test", "/myai_citizen_test").contains(URI.create(url.substring(5)).getRawPath())) {
            throw new IllegalStateException("첨부 근거 시험은 전용 myai_test 또는 myai_citizen_test DB_URL이 필요합니다.");
        }
        registry.add("spring.datasource.url", () -> url);
    }

    @BeforeEach
    void verifyDatabaseAndUnusedCitizenChannel() throws Exception {
        assertThat(jdbc.queryForObject("SELECT DATABASE()", String.class)).isIn("myai_test", "myai_citizen_test");
        testDatabaseVerified = true;
        assertThat(jdbc.queryForList("SELECT snapshot_id FROM publication_heads WHERE channel_key = 'citizen:current'"))
                .as("기존 시민 head는 시험이 덮어쓰거나 초기화하지 않는다").isEmpty();
        examples = new CitizenAttachmentExamples();
    }

    @AfterEach
    void removeOnlyOwnedSnapshots() {
        if (!testDatabaseVerified) return;
        for (String id : ownedSnapshots) jdbc.update("DELETE FROM publication_audits WHERE after_snapshot_id = ?", id);
        for (String id : ownedSnapshots) jdbc.update("DELETE FROM publication_heads WHERE snapshot_id = ?", id);
        for (String id : ownedSnapshots) jdbc.update("DELETE FROM snapshot_revisions WHERE snapshot_id = ?", id);
        for (String id : ownedSnapshots) jdbc.update("DELETE FROM snapshots WHERE snapshot_id = ?", id);
        ownedSnapshots.clear();
        http.close();
    }

    @Test
    void syntheticContractExamplesArePublishedTogetherAndReadBack() throws Exception {
        var expected = new HashMap<String, JsonNode>();
        var revisions = new ArrayList<String>();
        JsonNode partial = examples.example("partial");
        for (String name : List.of("partial", "forms", "conflict", "legacy")) {
            JsonNode example = examples.example(name);
            String revision = approve(examples.remap(examples.input(example, "synthetic", 0)));
            revisions.add(revision);
            var state = mapper.createObjectNode();
            state.set("notice", examples.<ObjectNode>remap(example.path("notice").deepCopy()).put("revision_id", revision));
            state.set("sources", examples.remap(example.path("sources")));
            expected.put(state.path("notice").path("event_id").asText(), state);
        }
        // 같은 첨부 문서를 한 공지는 제한하고 다른 공지는 공개하면 발행을 거부하고 head를 만들지 않는다.
        var candidates = examples.read("citizen-attachment-shared-document").path("candidates");
        String open = approve(examples.remap(examples.input(examples.minimalState(candidates.get(1).path("revision_ids").get(1).asText(), partial.path("sources")), "synthetic", 0)));
        var mixed = new ArrayList<>(revisions);
        mixed.add(open);
        assertThatThrownBy(() -> publish("synthetic", null, mixed)).isInstanceOfSatisfying(PublicationException.class, failure -> {
            assertThat(failure.code()).isEqualTo("PUBLICATION_VALIDATION_ERROR");
            assertThat(failure.field()).isEqualTo("restricted_document_version_ids");
        });
        assertThat(jdbc.queryForList("SELECT snapshot_id FROM publication_heads WHERE channel_key = 'citizen:current'")).isEmpty();
        // 두 공지가 모두 제한하면 통과한다.
        revisions.add(approve(examples.remap(examples.input(examples.minimalState(candidates.get(0).path("revision_ids").get(1).asText(), partial.path("sources")), "synthetic", 0))));
        var published = publish("synthetic", null, revisions);
        String canonical = canonical(published.snapshotId());
        String restricted = examples.remap("40000000-0000-4000-8000-000000000042");
        assertThat(canonical).doesNotContain(restricted, examples.remap("40000000-0000-4000-8000-000000000041"), "참가자명단", "public_file_name", "restricted_document_version_ids");
        assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM event_revisions WHERE payload_json LIKE ?", Long.class, "%" + restricted + "%"))
                .as("비공개 검토본에는 제한 문서 연결이 남는다").isGreaterThanOrEqualTo(2);

        var listed = ok("/api/v1/citizen/notices").path("data");
        assertThat(listed.path("notice_count").intValue()).isEqualTo(5);
        for (var notice : listed.path("notices")) {
            assertThat(notice.has("attachments")).isFalse();
            JsonNode state = expected.get(notice.path("event_id").asText());
            if (state != null) assertThat(notice).isEqualTo(((ObjectNode) state.path("notice").deepCopy()).without("attachments"));
        }
        for (var item : expected.entrySet()) {
            var detail = ok("/api/v1/citizen/notices/" + item.getKey() + "?snapshot_id=" + published.snapshotId()).path("data");
            assertThat(detail.path("notice")).isEqualTo(item.getValue().path("notice"));
            assertThat(sorted(detail.path("sources"))).isEqualTo(sorted(item.getValue().path("sources")));
            var entries = detail.path("history").path("entries");
            assertThat(entries).hasSize(1);
            assertThat(entries.get(0).path("after").path("notice")).isEqualTo(item.getValue().path("notice"));
        }
        // 방문 접수처는 지도 대상이 아니라 좌표를 못 찾은 장소로도 세지 않는다. 장소 값은 행사장 3곳과 접수처 1곳이다.
        var places = ok("/api/v1/citizen/notices/places").path("data");
        assertThat(places.path("notices")).hasSize(5);
        assertThat(places.path("unresolved_count").intValue()).isLessThanOrEqualTo(3);
        assertThat(ok("/api/v1/citizen/notices/changes").path("data").path("changes")).isEmpty();
    }

    @Test
    void publishThenPublishWithNewKeysThenRollbackKeepsDetailHistoryAndChangesReadable() throws Exception {
        JsonNode example = examples.example("namphung");
        JsonNode before = example.path("history").path("entries").get(0).path("after");
        String event = examples.remap(example.path("notice").path("event_id").asText());
        // A: 첨부 정보가 없는 기존 공개본.
        String first = approve(examples.remap(examples.input(before, "real", 0)));
        var a = publish("real", null, List.of(first));
        String legacyBytes = canonical(a.snapshotId());
        assertThat(legacyBytes).doesNotContain("attachments", "other_periods", "locator", "place_purposes", "check_note", "purpose");
        var legacyDetail = ok("/api/v1/citizen/notices/" + event + "?snapshot_id=" + a.snapshotId()).path("data");
        var oldNotice = examples.<ObjectNode>remap(before.path("notice").deepCopy()).put("revision_id", first);
        assertThat(legacyDetail.path("notice")).isEqualTo(oldNotice);

        // B: 같은 사건에 attachments·other_periods·locator를 더한 revision(사람 수정 기록 포함)을 발행한다.
        String second = approve(withOverrides(examples.remap(examples.input(example, "real", 2)), event));
        var b = publish("real", a.headVersion(), List.of(second));
        var newNotice = examples.<ObjectNode>remap(example.path("notice").deepCopy()).put("revision_id", second);
        var detail = ok("/api/v1/citizen/notices/" + event + "?snapshot_id=" + b.snapshotId()).path("data");
        assertThat(detail.path("notice")).isEqualTo(newNotice);
        assertThat(sorted(detail.path("sources"))).isEqualTo(sorted(examples.remap(example.path("sources"))));
        assertThat(ok("/api/v1/citizen/notices").path("data").path("notices").get(0)).isEqualTo(newNotice.deepCopy().without("attachments"));
        var places = ok("/api/v1/citizen/notices/places").path("data").path("notices").get(0);
        assertThat(places.path("places")).isEmpty();
        assertThat(places.path("districts")).extracting(JsonNode::asText).containsExactly("보개면");
        String newBytes = canonical(b.snapshotId());

        // A로 복구해도 상세 이력과 변경 피드는 새 키가 든 B를 다시 읽는다(호환판이 롤백 하한인 이유).
        var restored = rollback(a.snapshotId(), b.headVersion());
        assertThat(canonical(a.snapshotId())).isEqualTo(legacyBytes);
        var current = ok("/api/v1/citizen/notices/" + event + "?snapshot_id=" + a.snapshotId()).path("data");
        assertThat(current.path("notice")).isEqualTo(oldNotice);
        var entries = current.path("history").path("entries");
        assertThat(current.path("history").path("status").asText()).isEqualTo("available");
        assertThat(entries).extracting(entry -> entry.path("kind").asText() + ":" + entry.path("action").asText() + ":" + entry.path("snapshot_id").asText())
                .containsExactly("first_observed:publish:" + a.snapshotId(), "changed:publish:" + b.snapshotId(), "changed:rollback:" + a.snapshotId());
        assertThat(entries.get(1).path("before")).isEqualTo(entries.get(0).path("after"));
        assertThat(entries.get(1).path("after").path("notice")).isEqualTo(newNotice);
        assertThat(entries.get(2).path("before")).isEqualTo(entries.get(1).path("after"));
        assertThat(entries.get(2).path("after").path("notice")).isEqualTo(oldNotice);

        var changes = ok("/api/v1/citizen/notices/changes").path("data").path("changes");
        assertThat(changes).extracting(change -> change.path("kind").asText() + ":" + change.path("head_version").longValue())
                .containsExactly("changed:" + restored.headVersion(), "changed:" + b.headVersion());
        var period = changes.get(1).path("fields").get(1);
        assertThat(period.path("field").asText()).isEqualTo("other_periods");
        assertThat(period.path("before").isNull()).isTrue();
        assertThat(period.path("after")).isEqualTo(mapper.readTree("[\"시설 사용 기간: 사용개시일로부터 2031년 12월 31일까지\"]"));
        assertThat(ok("/api/v1/citizen/notices/places").path("data").path("notices")).hasSize(1);

        // 내보내기는 복구 뒤에도 B의 canonical bytes·hash 그대로다.
        Files.createDirectories(root.resolve("exports"));
        var exported = exports.export(UUID.fromString(b.snapshotId()), root.resolve("exports"));
        byte[] bytes = Files.readAllBytes(root.resolve("exports").resolve(exported.fileName()));
        assertThat(new String(bytes, StandardCharsets.UTF_8)).isEqualTo(newBytes);
        assertThat(ReviewedImportReader.sha256(bytes)).isEqualTo(b.checksum()).isEqualTo(exported.checksum());
    }

    /** 직전 revision과 달라진 감사 대상(사실·새 선택 키·문서 연결·근거)마다 사람 수정 기록을 붙인다. */
    private ObjectNode withOverrides(ObjectNode input, String event) throws Exception {
        var previous = mapper.readTree(jdbc.queryForObject(
                "SELECT r.payload_json FROM event_revisions r JOIN events e ON e.current_review_revision_id = r.revision_id WHERE e.event_id = ?", String.class, event));
        String at = Instant.now().truncatedTo(ChronoUnit.MICROS).toString();
        var revision = (ObjectNode) input.path("events").get(0).path("revision");
        revision.put("reviewed_at", at);
        examples.writeSources(input, root);
        var next = mapper.readTree(imports.read(input.toString().getBytes(StandardCharsets.UTF_8), root).events().getFirst().payloadJson());
        var changes = revision.putArray("human_overrides");
        var paths = new ArrayList<>(ReviewedImportReader.CITIZEN_FIELDS);
        paths.addAll(List.of("event", "evidence"));
        for (String path : paths) {
            boolean top = path.equals("event") || path.equals("evidence");
            JsonNode was = top ? previous.path(path) : previous.path("revision").path(path), now = top ? next.path(path) : next.path("revision").path(path);
            if (was.isMissingNode()) was = mapper.nullNode();
            if (now.isMissingNode()) now = mapper.nullNode();
            if (was.equals(now)) continue;
            var change = changes.addObject().put("field_path", path).put("reason", "첨부에서 확인한 값과 근거 반영").put("reviewer", revision.path("reviewer_id").asText()).put("time", at);
            change.set("before", was);
            change.set("after", now);
            change.putArray("evidence_ids").add(next.path("evidence").get(0).path("evidence_id").asText());
        }
        assertThat(changes).extracting(change -> change.path("field_path").asText()).contains("attachments", "other_periods", "locations", "source_version_ids", "event", "evidence");
        return input;
    }

    private String approve(ObjectNode input) throws Exception {
        examples.writeSources(input, root);
        importer.importBatch(imports.read(input.toString().getBytes(StandardCharsets.UTF_8), root), "synthetic-importer");
        var event = input.path("events").get(0);
        return publication.execute(new PublicationCommand.Decision("citizen-review-command-v1", "approve", "계약 예시 검토",
                UUID.fromString(event.path("event_id").asText()), event.path("revision").path("revision_no").asLong(),
                List.of(event.path("document_links").get(0).path("evidence_ids").get(0).asText())), root, "synthetic-reviewer").revisionId();
    }

    private PublicationService.Result publish(String kind, Long expected, List<String> revisions) {
        var request = mapper.createObjectNode().put("schema_version", "citizen-publication-command-v1").put("action", "publish")
                .put("reason", "계약 예시 시민 공개").put("data_kind", kind);
        var selected = request.putArray("revision_ids");
        revisions.forEach(selected::add);
        if (expected == null) request.putNull("expected_head_version"); else request.put("expected_head_version", expected);
        var result = publication.execute(commands.read(request.toString().getBytes(StandardCharsets.UTF_8)), root, "synthetic-publisher");
        ownedSnapshots.add(result.snapshotId());
        return result;
    }

    private PublicationService.Result rollback(String id, long expected) {
        var request = mapper.createObjectNode().put("schema_version", "citizen-publication-command-v1").put("action", "rollback")
                .put("reason", "계약 예시 공개 복구").put("snapshot_id", id).put("expected_head_version", expected);
        return publication.execute(commands.read(request.toString().getBytes(StandardCharsets.UTF_8)), null, "synthetic-publisher");
    }

    private String canonical(String id) { return jdbc.queryForObject("SELECT canonical_json FROM snapshots WHERE snapshot_id = ?", String.class, id); }

    private List<JsonNode> sorted(JsonNode sources) {
        var result = new ArrayList<JsonNode>();
        sources.forEach(result::add);
        result.sort(java.util.Comparator.comparing(source -> source.path("document_version_id").asText()));
        return result;
    }

    private JsonNode ok(String path) throws Exception {
        var response = http.send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path)).timeout(Duration.ofSeconds(10)).GET().build(),
                HttpResponse.BodyHandlers.ofByteArray());
        assertThat(response.statusCode()).as(new String(response.body(), StandardCharsets.UTF_8)).isEqualTo(200);
        return mapper.readTree(response.body());
    }
}
