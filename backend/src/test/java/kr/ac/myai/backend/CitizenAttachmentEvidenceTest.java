package kr.ac.myai.backend;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import kr.ac.myai.backend.exception.ApiException;
import kr.ac.myai.backend.importing.CitizenAttachmentRules;
import kr.ac.myai.backend.importing.ImportException;
import kr.ac.myai.backend.importing.ReviewedImportReader;
import kr.ac.myai.backend.publication.CitizenPublicationContent;
import kr.ac.myai.backend.publication.PublicationCommand;
import kr.ac.myai.backend.publication.PublicationContent;
import kr.ac.myai.backend.publication.PublicationException;
import kr.ac.myai.backend.repository.CitizenGeocodeRepository;
import kr.ac.myai.backend.repository.PublicSnapshotRepository;
import kr.ac.myai.backend.repository.PublicationRepository;
import kr.ac.myai.backend.service.CitizenNoticeService;
import kr.ac.myai.backend.source.SourceView;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;
import java.util.function.Consumer;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

/**
 * 첨부 근거 계약(contracts/citizen-attachment-evidence.md)의 호환판 시험. DB 없이 입력 검증 → 발행 → 조회 서비스를 잇는다.
 * 실제 승인·발행·복구는 CitizenAttachmentMySqlTest가 같은 예시로 거친다.
 */
class CitizenAttachmentEvidenceTest {
    private static final String PHONE = "담당자 010-1234-5678에게 문의";
    private static final String SESSION_URL = "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?user_file_nm=a.hwpx&sys_file_nm=b.hwpx&file_path=/ntishome/x";
    private static final String RESTRICTED_VERSION = "40000000-0000-4000-8000-000000000042";
    private static final String RESTRICTED_DOCUMENT = "40000000-0000-4000-8000-000000000041";
    @TempDir Path root;
    private final ObjectMapper mapper = new ObjectMapper();
    private final ReviewedImportReader reader = new ReviewedImportReader();
    private final PublicationContent shared = new PublicationContent(reader, mapper);
    private final CitizenPublicationContent content = new CitizenPublicationContent(shared, mapper);
    private final PublicSnapshotRepository repository = mock(PublicSnapshotRepository.class);
    private final CitizenGeocodeRepository geocodes = mock(CitizenGeocodeRepository.class);
    private final CitizenNoticeService service = new CitizenNoticeService(repository, geocodes, content, shared, mapper);
    private final Map<String, SourceView> documents = new HashMap<>();
    private final Map<String, PublicationRepository.Snapshot> snapshots = new HashMap<>();
    private final Map<String, Instant> created = new HashMap<>();
    private final List<PublicSnapshotRepository.CitizenHistoric> audits = new ArrayList<>();
    private CitizenAttachmentExamples examples;

    @BeforeEach
    void publicationHistory() throws Exception {
        examples = new CitizenAttachmentExamples();
        when(repository.head(CitizenPublicationContent.CHANNEL)).thenAnswer(call -> audits.isEmpty() ? Optional.empty() : Optional.of(audits.getLast().snapshotId()));
        when(repository.citizenPublished(anyString())).thenAnswer(call -> Optional.ofNullable(snapshots.get(call.<String>getArgument(0)))
                .map(row -> new PublicSnapshotRepository.Published(row, CitizenPublicationContent.SCHEMA_VERSION, created.get(row.id()), audits.getLast().snapshotId())));
        when(repository.citizenHistory(anyString(), anyString(), nullable(Long.class), anyInt())).thenAnswer(call -> {
            var page = new ArrayList<PublicSnapshotRepository.CitizenHistoric>();
            for (var audit : audits) {
                String revision = null;
                for (var notice : mapper.readTree(snapshots.get(audit.snapshotId()).canonical()).path("notices")) {
                    if (notice.path("event_id").asText().equals(call.getArgument(0))) revision = notice.path("revision_id").asText();
                }
                page.add(new PublicSnapshotRepository.CitizenHistoric(audit.snapshotId(), revision, audit.publishedAt(), audit.action(), audit.version(), audit.beforeId()));
            }
            return new PublicSnapshotRepository.CitizenHistory(audits.size() - 1, 0, audits.size() - 1, page);
        });
        when(repository.citizenAudits(anyString(), anyInt())).thenAnswer(call -> new PublicSnapshotRepository.CitizenAudits(audits.size() - 1, List.copyOf(audits)));
    }

    @ParameterizedTest
    @ValueSource(strings = {"namphung", "partial", "forms", "conflict", "legacy"})
    void contractExampleGoesFromReviewInputToTheSamePublicDetail(String name) throws Exception {
        JsonNode example = examples.example(name);
        JsonNode expected = example.path("notice");
        Instant at = Instant.parse(example.path("created_at").asText());
        var snapshot = snapshot(UUID.randomUUID().toString(), at, approved(examples.input(example, example.path("data_kind").asText(), 0)));
        publish(snapshot, at, "publish");
        var detail = service.notice(UUID.fromString(expected.path("event_id").asText()), UUID.fromString(snapshot.id()), null, 1000).path("data");
        assertThat(detail.path("notice")).isEqualTo(expected);
        assertThat(detail.path("sources")).isEqualTo(example.path("sources"));
        assertThat(detail.path("history").path("status").asText()).isEqualTo("available");
        var entry = detail.path("history").path("entries").get(0);
        assertThat(entry.path("kind").asText()).isEqualTo("first_observed");
        assertThat(entry.path("after").path("notice")).isEqualTo(expected);
        // 첨부 목록은 상세에만 싣는다. 목록 notice는 그 키 하나만 다르다.
        var listed = service.list(null).path("data").path("notices").get(0);
        assertThat(listed.has("attachments")).isFalse();
        assertThat(listed).isEqualTo(((ObjectNode) expected.deepCopy()).without("attachments"));
        assertThat(expected.has("attachments")).isEqualTo(!name.equals("legacy"));
        assertThat(service.places(null).path("data").path("notices")).hasSize(1);
        assertThat(service.changes(null, 20).path("data").path("changes")).isEmpty();
    }

    @Test
    void revisionWithoutOptionalKeysKeepsItsPayloadAndSnapshotBytes() throws Exception {
        // 호환판을 넣기 전 코드로 만든 값이다. 선택 키가 없는 기존 revision·공개본의 bytes와 hash는 그대로여야 한다.
        java.nio.file.Files.copy(Path.of("examples/citizen-source.txt"), root.resolve("citizen-source.txt"));
        var batch = reader.read(Path.of("examples/citizen-reviewed-import.json"), root);
        assertThat(batch.events().getFirst().payloadSha256()).isEqualTo("9f53ec8bad4780facbc0f81e4f52a2692c54e9fa2e28080d9458044f0dd4103e");
        var document = batch.documents().getFirst();
        documents.put(document.versionId(), view(document));
        var snapshot = snapshot("20000000-0000-4000-8000-000000000090", Instant.parse("2026-11-18T00:00:00Z"), row(batch.events().getFirst().payloadJson()));
        assertThat(snapshot.checksum()).isEqualTo("b5c4905f43dbb0ac5906d0694b23b4210aa46066ec410d675962f507d11029ef");
        assertThat(snapshot.canonical()).doesNotContain("attachments", "other_periods", "locator", "purpose", "check_note", "place_purposes");
    }

    @Test
    void restrictedAttachmentLeavesOnlyMinimalMetadataInThePublication() throws Exception {
        JsonNode example = examples.example("partial");
        var input = examples.input(example, "synthetic", 0);
        // 공개 제한 문서로 이어지는 관계도 함께 빠져야 한다.
        ((ObjectNode) input.path("events").get(0)).withArray("relations").addObject().put("from_document_id", RESTRICTED_DOCUMENT)
                .put("to_document_id", "40000000-0000-4000-8000-000000000001").put("type", "duplicates").put("reason", "합성 관계")
                .put("created_at", "2026-12-01T02:00:00Z").put("reviewed_by", "synthetic-reviewer");
        var row = approved(input);
        // 버전은 올리지 않는다. 검토본에는 제한 문서의 연결·인용·원래 파일명이 남는다(감사 원본 보존).
        assertThat(mapper.readTree(row.payload()).path("schema_version").asText()).isEqualTo("citizen-revision-v1");
        assertThat(row.payload()).contains(RESTRICTED_VERSION, RESTRICTED_DOCUMENT, "참가자명단(합성).hwp", "private-" + RESTRICTED_VERSION);
        var snapshot = snapshot(UUID.randomUUID().toString(), Instant.parse("2026-12-05T00:00:00Z"), row);
        String quote = examples.texts.get(RESTRICTED_VERSION).path("block_index").get(0).path("text").asText();
        assertThat(snapshot.canonical()).doesNotContain(RESTRICTED_VERSION, RESTRICTED_DOCUMENT, "참가자명단", "private-" + RESTRICTED_VERSION, quote, "public_file_name");
        var notice = mapper.readTree(snapshot.canonical()).path("notices").get(0);
        assertThat(notice).isEqualTo(example.path("notice"));
        assertThat(notice.path("attachments").get(3)).isEqualTo(mapper.readTree("""
                {"parent_document_version_id":"40000000-0000-4000-8000-000000000002","position":4,"file_name":null,"official_url":null,
                 "file_sha256":null,"document_version_id":null,"role":"other","read_status":"read","disclosure":"restricted",
                 "status_reason":"개인정보가 있어 파일명과 내용을 공개하지 않습니다."}"""));
        assertThat(notice.path("relations")).isEmpty();
        assertThat(mapper.readTree(snapshot.canonical()).path("sources")).hasSize(2);
        assertThat(mapper.readTree(snapshot.canonical()).path("schema_version").asText()).isEqualTo("citizen-snapshot-v1");
    }

    @Test
    void restrictingOnlyTheOlderVersionKeepsTheDocumentWithItsPublicVersion() throws Exception {
        // 공개 결정의 단위는 문서 버전이다. 같은 첨부 문서의 옛 버전(가리기 전)만 제한하고 새 버전은 공개한다.
        JsonNode example = examples.example("partial");
        String attachmentDocument = "40000000-0000-4000-8000-000000000011";
        var input = examples.input(example, "synthetic", 0);
        for (var document : input.path("documents")) {
            if (document.path("document_version_id").asText().equals(RESTRICTED_VERSION)) ((ObjectNode) document).put("document_id", attachmentDocument);
            else if (document.path("document_id").asText().equals(attachmentDocument)) ((ObjectNode) document).put("version_no", 2);
        }
        var links = (ArrayNode) input.path("events").get(0).path("document_links");
        links.remove(2);
        var cited = (ArrayNode) links.get(1).path("evidence_ids");
        cited.add("private-" + RESTRICTED_VERSION);
        var row = approved(input);
        assertThat(row.payload()).contains("private-" + RESTRICTED_VERSION);
        var snapshot = snapshot(UUID.randomUUID().toString(), Instant.parse("2026-12-05T00:00:00Z"), row);
        // 제한한 버전과 그 인용만 빠지고, 문서 연결은 공개 버전의 인용으로 남는다(계약 예시의 공개 상세와 같다).
        String quote = examples.texts.get(RESTRICTED_VERSION).path("block_index").get(0).path("text").asText();
        assertThat(snapshot.canonical()).doesNotContain(RESTRICTED_VERSION, quote);
        assertThat(mapper.readTree(snapshot.canonical()).path("notices").get(0)).isEqualTo(example.path("notice"));
        assertThat(mapper.readTree(snapshot.canonical()).path("sources")).isEqualTo(example.path("sources"));
        // 공개 버전의 인용이 하나도 남지 않는 문서 연결은 입력에서 거부한다(발행에서 처음 막히지 않게).
        cited.removeAll().add("private-" + RESTRICTED_VERSION);
        examples.writeSources(input, root);
        assertThatThrownBy(() -> reader.read(input.toString().getBytes(StandardCharsets.UTF_8), root))
                .isInstanceOfSatisfying(ImportException.class, failure -> assertThat(failure.field()).isEqualTo("document_links.evidence_ids"));
    }

    @Test
    void sameDocumentVersionMustHaveOneDisclosureDecisionInOnePublication() throws Exception {
        JsonNode partial = examples.example("partial");
        var first = approved(examples.input(partial, "synthetic", 0));
        Instant at = Instant.parse("2026-12-05T00:00:00Z");
        for (var candidate : examples.read("citizen-attachment-shared-document").path("candidates")) {
            String other = candidate.path("revision_ids").get(1).asText();
            var second = approved(examples.input(examples.minimalState(other, partial.path("sources")), "synthetic", 0));
            if (candidate.path("expect").asText().equals("accept")) {
                var snapshot = snapshot(UUID.randomUUID().toString(), at, first, second);
                assertThat(snapshot.canonical()).doesNotContain(RESTRICTED_VERSION);
                assertThat(mapper.readTree(snapshot.canonical()).path("notices")).hasSize(2);
            } else {
                // 한 공지는 제한하고 다른 공지는 공개하면 공유 출처로 제한 문서가 새므로 발행 전에 거부한다.
                assertThatThrownBy(() -> snapshot(UUID.randomUUID().toString(), at, first, second))
                        .isInstanceOfSatisfying(PublicationException.class, failure -> {
                            assertThat(failure.field()).isEqualTo("restricted_document_version_ids");
                            assertThat(failure.getMessage()).contains("document_version_id=" + RESTRICTED_VERSION);
                        });
                // 그 공지만 따로 발행하면 공개 결정이 하나라서 통과한다.
                assertThat(snapshot(UUID.randomUUID().toString(), at, second).canonical()).contains(RESTRICTED_VERSION);
            }
        }
    }

    @ParameterizedTest
    @CsvSource({
            "partial,attachment_url_space,attachments.official_url", "namphung,place_pairs_object,locations.place_purposes",
            "namphung,place_pairs_null,locations.place_purposes", "forms,place_order,locations.place_purposes",
            "forms,place_count,locations.place_purposes", "namphung,place_value_not_quoted,locations.place_purposes.value",
            "namphung,place_code_unknown,locations.place_purposes", "namphung,place_pairs_on_other_fact,field_value",
            "namphung,locator_missing,evidence.locator", "namphung,locator_item_phone,evidence.locator.item",
            "partial,locator_cell_row_missing,evidence.locator.table", "partial,locator_page_differs_from_block,evidence.locator.page",
            "partial,locator_page_missing_for_paged_block,evidence.locator.page", "namphung,review_version_null,attachments.document_version_id",
            "partial,failed_with_version,attachments.document_version_id", "partial,public_without_approved_name,attachments.public_file_name",
            "partial,restricted_version_not_listed,attachments.disclosure", "partial,restricted_evidence_as_fact,field_value.evidence_ids",
            "forms,form_evidence_as_fact,field_value.evidence_ids", "conflict,role_differs_from_parent,document_links.role",
            "forms,form_evidence_as_unstated_fact,field_value.evidence_ids", "forms,form_evidence_as_period,field_value.evidence_ids",
            "partial,restricted_url_differs_from_parent,sources.official_url", "partial,restricted_role_differs_from_parent,document_links.role",
            "partial,restricted_versions_shared,attachments.document_version_id",
            "namphung,period_without_purpose,other_periods", "namphung,period_not_stated,other_periods",
            "namphung,check_note_on_unknown,field_value.check_note", "partial,duplicate_position,attachments.position",
            "partial,status_reason_missing,attachments.status_reason", "partial,read_status_unknown,attachments.read_status",
            "namphung,unknown_revision_key,events.revision", "namphung,unknown_attachment_key,attachments",
            "namphung,empty_link_key,events.document_links", "namphung,empty_document_key,documents"})
    void reviewInputRejectsInvalidOptionalKeys(String name, String change, String field) throws Exception {
        var input = examples.input(examples.example(name), "synthetic", 0);
        var revision = (ObjectNode) input.path("events").get(0).path("revision");
        var attachments = revision.path("attachments");
        var locations = (ObjectNode) revision.path("locations");
        switch (change) {
            case "attachment_url_space" -> attachment(attachments, 0).put("official_url", "https://example.org/files/1 2");
            case "place_pairs_object" -> locations.putObject("place_purposes").put("0", "submission");
            case "place_pairs_null" -> locations.putNull("place_purposes");
            case "place_order" -> locations.putArray("value").add("합성문화센터 1층 안내실").add("합성문화센터");
            case "place_count" -> ((ArrayNode) locations.path("place_purposes")).remove(1);
            case "place_value_not_quoted" -> { locations.put("value", "안성시청 민원실"); ((ObjectNode) locations.path("place_purposes").get(0)).put("value", "안성시청 민원실"); }
            case "place_code_unknown" -> ((ObjectNode) locations.path("place_purposes").get(0)).put("code", "office");
            case "place_pairs_on_other_fact" -> ((ObjectNode) revision.path("regions")).putArray("place_purposes");
            case "locator_missing" -> ((ObjectNode) input.path("evidence").get(1)).remove("locator");
            case "locator_item_phone" -> ((ObjectNode) input.path("evidence").get(1).path("locator")).put("item", "010-1234-5678");
            case "locator_cell_row_missing" -> ((ObjectNode) input.path("evidence").get(4).path("locator")).putNull("row");
            // D03 블록(p2-item4)은 2쪽이다. 쪽이 확인된 블록의 인용을 다른 쪽으로 표시할 수 없다.
            case "locator_page_differs_from_block" -> ((ObjectNode) input.path("evidence").get(5).path("locator")).put("page", 1);
            case "locator_page_missing_for_paged_block" -> ((ObjectNode) input.path("evidence").get(5).path("locator")).putNull("page");
            case "review_version_null" -> attachment(attachments, 0).putNull("document_version_id");
            case "failed_with_version" -> attachment(attachments, 1).put("document_version_id", "40000000-0000-4000-8000-000000000012");
            case "public_without_approved_name" -> attachment(attachments, 0).putNull("public_file_name");
            case "restricted_version_not_listed" -> revision.putArray("restricted_document_version_ids");
            case "restricted_evidence_as_fact" -> revision.putObject("cost").put("value", "합성 값").put("knowledge", "known").putNull("reason")
                    .putArray("evidence_ids").add("private-" + RESTRICTED_VERSION);
            case "form_evidence_as_fact" -> revision.putObject("preparation").put("value", "참가 신청서").put("knowledge", "known").putNull("reason")
                    .putArray("evidence_ids").add("att2-title");
            // 서식 인용은 확인 상태와 무관하게 사실 근거가 아니다(검토 입력과 새 발행).
            case "form_evidence_as_unstated_fact" -> revision.putObject("preparation").putNull("value").put("knowledge", "not_stated")
                    .put("reason", "서식에 빈칸만 있음").putArray("evidence_ids").add("att2-title");
            case "form_evidence_as_period" -> revision.putArray("other_periods").addObject().putNull("value").put("knowledge", "ambiguous")
                    .put("reason", "서식의 작성 예시와 본문이 다름").put("purpose", "작성 예시 기간").putArray("evidence_ids").add("att1-item1").add("att2-title");
            // 공개 제한 첨부는 투영에서 문서 버전이 지워진다. 부모 본문 문서와의 주소·역할 대조는 입력에서 받는다.
            case "restricted_url_differs_from_parent" -> input.path("documents").forEach(document -> {
                if (document.path("document_version_id").asText().equals(RESTRICTED_VERSION)) ((ObjectNode) document).put("official_url", "https://example.org/another-notice");
            });
            case "restricted_role_differs_from_parent" -> input.path("events").get(0).path("document_links").forEach(link -> {
                if (link.path("document_id").asText().equals(RESTRICTED_DOCUMENT)) ((ObjectNode) link).put("role", "correction");
            });
            // 서로 다른 제한 첨부가 같은 D03 버전을 쓸 수 없다. 투영하면 제한 첨부의 버전이 지워져 조회 검증의 중복 검사가 보지 못한다.
            case "restricted_versions_shared" -> attachment(attachments, 1).put("read_status", "read").put("disclosure", "restricted")
                    .put("role", "form").put("status_reason", "합성 비공개 자료").put("document_version_id", RESTRICTED_VERSION);
            case "role_differs_from_parent" -> ((ObjectNode) input.path("events").get(0).path("document_links").get(3)).put("role", "original");
            case "period_without_purpose" -> ((ObjectNode) revision.path("other_periods").get(0)).remove("purpose");
            case "period_not_stated" -> ((ObjectNode) revision.path("other_periods").get(0)).putNull("value").put("knowledge", "not_stated")
                    .put("reason", "합성").putArray("evidence_ids");
            case "check_note_on_unknown" -> ((ObjectNode) revision.path("cost")).put("check_note", "확인 필요");
            case "duplicate_position" -> attachment(attachments, 1).put("position", 1);
            case "status_reason_missing" -> attachment(attachments, 0).putNull("status_reason");
            case "read_status_unknown" -> attachment(attachments, 2).put("read_status", "pending");
            case "unknown_revision_key" -> revision.put("attachment_notes", "비공개 메모");
            // 선택 키가 없는 객체는 이름이 빈 키도 받지 않는다(문서 연결은 공개본에 통째로 실린다).
            case "empty_link_key" -> ((ObjectNode) input.path("events").get(0).path("document_links").get(0)).put("", "합성 내부 메모");
            case "empty_document_key" -> ((ObjectNode) input.path("documents").get(0)).put("", "합성 내부 메모");
            default -> attachment(attachments, 0).put("raw_asset_path", "private/file.hwpx");
        }
        examples.writeSources(input, root);
        assertThatThrownBy(() -> reader.read(input.toString().getBytes(StandardCharsets.UTF_8), root))
                .isInstanceOfSatisfying(ImportException.class, failure -> assertThat(failure.field()).isEqualTo(field));
    }

    @ParameterizedTest
    @CsvSource({
            "namphung,session_download_url,attachments.official_url", "partial,source_service_key,sources.official_url",
            "partial,source_path_parameter,sources.official_url", "namphung,reason_phone,field_value.reason",
            "partial,status_reason_phone,attachments.status_reason", "partial,status_reason_too_long,attachments.status_reason",
            "namphung,check_note_email,field_value.check_note", "namphung,purpose_too_long,field_value.purpose",
            "partial,file_name_resident_number,attachments.file_name", "conflict,relation_reason_phone,relations.reason",
            "namphung,office_without_pairs,locations.place_purposes",
            "namphung,attachment_quote_too_long,evidence.quote", "namphung,attachment_quotes_total_too_long,evidence.quote"})
    void newPublicationRejectsWhatReviewInputAloneCannotJudge(String name, String change, String field) throws Exception {
        var input = examples.input(examples.example(name), "synthetic", 0);
        var revision = (ObjectNode) input.path("events").get(0).path("revision");
        var attachments = revision.path("attachments");
        switch (change) {
            case "session_download_url" -> attachment(attachments, 0).put("official_url", SESSION_URL);
            case "source_service_key" -> input.path("documents").forEach(document -> ((ObjectNode) document).put("official_url", "https://example.org/synthetic-attachment?serviceKey=abc"));
            case "source_path_parameter" -> input.path("documents").forEach(document -> ((ObjectNode) document).put("official_url", "https://example.org/view.do;jsessionid=ABC"));
            case "reason_phone" -> ((ObjectNode) revision.path("cost")).put("reason", PHONE);
            case "status_reason_phone" -> attachment(attachments, 1).put("status_reason", PHONE);
            case "status_reason_too_long" -> attachment(attachments, 1).put("status_reason", "가".repeat(201));
            case "check_note_email" -> ((ObjectNode) revision.path("regions")).put("check_note", "문의 someone@example.org");
            case "purpose_too_long" -> ((ObjectNode) revision.path("application_period")).put("purpose", "가".repeat(101));
            case "file_name_resident_number" -> attachment(attachments, 0).put("public_file_name", "명단 900101-1234567.pdf");
            case "relation_reason_phone" -> ((ObjectNode) input.path("events").get(0).path("relations").get(0)).put("reason", PHONE);
            case "office_without_pairs" -> ((ObjectNode) revision.path("locations")).remove("place_purposes");
            case "attachment_quote_too_long" -> longAttachmentQuotes(input, 1, 301);
            default -> longAttachmentQuotes(input, 7, 300);
        }
        // 입력 검증은 통과한다. 개인정보 패턴·길이·링크 정책·접수처 용도 쌍은 새 발행 때만 본다.
        var row = approved(input);
        assertThatThrownBy(() -> snapshot(UUID.randomUUID().toString(), Instant.parse("2026-12-05T00:00:00Z"), row))
                .isInstanceOfSatisfying(PublicationException.class, failure -> assertThat(failure.field()).isEqualTo(field));
    }

    @Test
    void newPublicationFailureNamesTheNoticeOrSource() throws Exception {
        Instant at = Instant.parse("2026-12-05T00:00:00Z");
        // 공개본은 전부 아니면 전무다. 세 공지 가운데 어느 것이 막았는지 메시지에서 바로 찾을 수 있어야 한다.
        var partial = approved(examples.input(examples.example("partial"), "synthetic", 0));
        var forms = approved(examples.input(examples.example("forms"), "synthetic", 0));
        var broken = examples.input(examples.example("conflict"), "synthetic", 0);
        ((ObjectNode) broken.path("events").get(0).path("revision").path("cost")).put("reason", "문의 someone@example.org");
        var conflict = approved(broken);
        assertThatThrownBy(() -> snapshot(UUID.randomUUID().toString(), at, partial, forms, conflict))
                .isInstanceOfSatisfying(PublicationException.class, failure -> {
                    assertThat(failure.field()).isEqualTo("field_value.reason");
                    assertThat(failure.getMessage()).contains("event_id=40000000-0000-4000-8000-000000000204", "revision_id=40000000-0000-4000-8000-000000000205")
                            .doesNotContain("someone@example.org");
                });
        var input = examples.input(examples.example("forms"), "synthetic", 0);
        input.path("documents").forEach(document -> ((ObjectNode) document).put("official_url", "https://example.org/synthetic-attachment?serviceKey=abc"));
        var keyed = approved(input);
        assertThatThrownBy(() -> snapshot(UUID.randomUUID().toString(), at, keyed))
                .isInstanceOfSatisfying(PublicationException.class, failure -> {
                    assertThat(failure.field()).isEqualTo("sources.official_url");
                    assertThat(failure.getMessage()).contains("document_version_id=40000000-0000-4000-8000-000000000102").doesNotContain("serviceKey");
                });
    }

    @Test
    void newPublicationAcceptsOrdinaryQueryKeysAndUncodedPlacesOfExistingReviews() throws Exception {
        var input = examples.input(examples.example("partial"), "synthetic", 0);
        attachment(input.path("events").get(0).path("revision").path("attachments"), 0).put("official_url", "https://example.org/files/1?boardKey=123&searchKeyword=a");
        assertThatCode(() -> snapshot(UUID.randomUUID().toString(), Instant.parse("2026-12-05T00:00:00Z"), approved(input))).doesNotThrowAnyException();
        // 첨부를 확인하지 않은 공지(attachments=null)는 '접수' 근거가 있어도 용도 쌍을 요구하지 않는다(모든 장소를 지금처럼 쓴다).
        var unchecked = examples.input(examples.example("forms"), "synthetic", 0);
        var revision = (ObjectNode) unchecked.path("events").get(0).path("revision");
        revision.putNull("attachments");
        ((ObjectNode) revision.path("locations")).remove("place_purposes");
        var snapshot = snapshot(UUID.randomUUID().toString(), Instant.parse("2026-12-05T00:00:00Z"), approved(unchecked));
        assertThat(snapshot.canonical()).contains("방문 접수", "\"attachments\":null").doesNotContain("place_purposes");
        assertThat(CitizenAttachmentRules.publishUrl("https://www.anseong.go.kr/portal/saeol/gosiView.do?notAncmtMgtNo=75381&mId=0501040000")).isTrue();
        for (String unsafe : List.of("?token=1", "?X-Amz-Signature=1", "?expires=1", "?sys_file_nm=a", "?auth=1", ";jsessionid=1", "?a=1&SERVICEKEY=2")) {
            assertThat(CitizenAttachmentRules.publishUrl("https://example.org/file" + unsafe)).as(unsafe).isFalse();
        }
    }

    @ParameterizedTest
    @ValueSource(strings = {"ambiguous", "not_stated"})
    void undecidedPlaceKeepsItsEvidenceAndIsPublishedWithoutPurposeCodes(String knowledge) throws Exception {
        // 상태 결정 규칙 4: 본문과 첨부가 서로 다르면 값은 비우고 양쪽 근거는 남긴다. 확정하지 않은 장소에는 용도 쌍을 요구하지 않는다.
        var input = examples.input(examples.example("namphung"), "synthetic", 0);
        ((ObjectNode) input.path("events").get(0).path("revision")).putObject("locations").putNull("value").put("knowledge", knowledge)
                .put("reason", "본문과 첨부의 제출 장소가 서로 다릅니다.").putArray("evidence_ids").add("att1-item5");
        var snapshot = snapshot(UUID.randomUUID().toString(), Instant.parse("2026-12-05T00:00:00Z"), approved(input));
        var locations = mapper.readTree(snapshot.canonical()).path("notices").get(0).path("locations");
        assertThat(locations.path("evidence_ids")).extracting(JsonNode::asText).containsExactly("att1-item5");
        assertThat(locations.has("place_purposes")).isFalse();
    }

    @Test
    void placeCodeConfirmedByTheReviewerIsNotOverriddenByOfficeWords() throws Exception {
        // 계약: 문장만으로 헷갈리면 사람 판정이 우선한다. 접수 안내가 섞인 문장의 장소도 검토자가 행사장으로 확인했으면 그대로 발행한다.
        var input = examples.input(examples.example("forms"), "synthetic", 0);
        ((ObjectNode) input.path("events").get(0).path("revision").path("locations").path("place_purposes").get(1)).put("code", "event_venue");
        var snapshot = snapshot(UUID.randomUUID().toString(), Instant.parse("2026-12-05T00:00:00Z"), approved(input));
        var pairs = mapper.readTree(snapshot.canonical()).path("notices").get(0).path("locations").path("place_purposes");
        assertThat(pairs.get(1).path("evidence_ids").get(0).asText()).isEqualTo("att1-item2");
        assertThat(pairs).extracting(pair -> pair.path("code").asText()).containsExactly("event_venue", "event_venue");
    }

    @Test
    void formCitationBanForEveryStateAppliesToNewPublicationOnly() throws Exception {
        Instant at = Instant.parse("2026-12-05T00:00:00Z");
        var original = snapshot(UUID.randomUUID().toString(), at, approved(examples.input(examples.example("forms"), "synthetic", 0)));
        // 예전에 허용됐던 모습: 확정하지 않은 사실이 서식 인용을 근거로 든 공개본.
        var old = altered(original, json -> ((ObjectNode) json.path("notices").get(0).path("preparation"))
                .put("reason", "서식에 빈칸만 있음").putArray("evidence_ids").add("att2-title"));
        // 조회 검증은 known만 본다. 이미 발행된 공개본과 복구본의 조회를 새로 막지 않는다.
        assertThatCode(() -> content.verifySnapshot(old, CitizenPublicationContent.SCHEMA_VERSION, at)).doesNotThrowAnyException();
        // 새 발행 검증은 확인 상태와 무관하게 거부한다.
        var failed = new ArrayList<String>();
        CitizenAttachmentRules.publish(mapper.readTree(old.canonical()).path("notices").get(0), (ok, field) -> { if (!ok) failed.add(field); });
        assertThat(failed).containsExactly("field_value.evidence_ids");
    }

    @Test
    void lookupOfAlreadyPublishedSnapshotsDoesNotApplyNewPublicationPolicy() throws Exception {
        JsonNode example = examples.example("namphung");
        Instant at = Instant.parse(example.path("created_at").asText());
        var original = snapshot(UUID.randomUUID().toString(), at, approved(examples.input(example, "real", 0)));
        // 이미 발행된 bytes는 고칠 수 없다. 과거 공개본의 서비스 키 주소·개인정보 패턴·긴 인용은 조회를 막지 않고 배포 전 전수 대조에서 판정한다.
        var old = altered(original, json -> {
            for (var source : json.path("sources")) ((ObjectNode) source).put("official_url", source.path("official_url").asText() + "&serviceKey=x");
            var notice = (ObjectNode) json.path("notices").get(0);
            ((ObjectNode) notice.path("regions")).put("check_note", PHONE);
            ((ObjectNode) notice.path("cost")).put("reason", PHONE);
            var quote = (ObjectNode) notice.path("evidence").get(1);
            quote.put("quote", "가".repeat(301)).put("end_char", quote.path("start_char").intValue() + 301);
            ((ObjectNode) notice.path("locations")).remove("place_purposes");
        });
        assertThatCode(() -> content.verifySnapshot(old, CitizenPublicationContent.SCHEMA_VERSION, at)).doesNotThrowAnyException();
        publish(old, at, "publish");
        String event = example.path("notice").path("event_id").asText();
        var detail = service.notice(UUID.fromString(event), UUID.fromString(old.id()), null, 1000).path("data");
        assertThat(detail.path("notice").path("regions").path("check_note").asText()).isEqualTo(PHONE);
        assertThat(detail.path("history").path("entries")).hasSize(1);
    }

    @Test
    void attachmentLinkFormatFollowsJavaUriRulesAtLookupAndPublication() throws Exception {
        JsonNode example = examples.example("partial");
        Instant at = Instant.parse(example.path("created_at").asText());
        var original = snapshot(UUID.randomUUID().toString(), at, approved(examples.input(example, "synthetic", 0)));
        // 계약 문서의 'Java URI 문법 경계' 확인. 비ASCII 경로·IPv6·인코딩 문자는 Python 예시 검증기와 같은 결론이다.
        for (String url : List.of("https://example.org/첨부/안내문.pdf", "http://[::1]/files/1", "https://example.org/a%20b.pdf", "https://example.org:8443/files/1#p2")) {
            var changed = altered(original, json -> attachment(json.path("notices").get(0).path("attachments"), 0).put("official_url", url));
            assertThatCode(() -> content.verifySnapshot(changed, CitizenPublicationContent.SCHEMA_VERSION, at)).as(url).doesNotThrowAnyException();
            assertThat(CitizenAttachmentRules.publishUrl(url)).as(url).isTrue();
        }
        // Java가 더 엄격한 경계: 잘못된 % 표기, 비ASCII·밑줄 host는 URI.create가 host를 읽지 못해 거부한다(Python 근사치는 받는다).
        for (String url : List.of("https://example.org/a%zz", "https://예시.kr/files/1", "https://my_host.example.org/files/1", "ftp://example.org/files/1",
                "https:///files/1", "https://example.org/a b", "//example.org/files/1")) {
            var changed = altered(original, json -> attachment(json.path("notices").get(0).path("attachments"), 0).put("official_url", url));
            assertThatThrownBy(() -> content.verifySnapshot(changed, CitizenPublicationContent.SCHEMA_VERSION, at)).as(url)
                    .isInstanceOfSatisfying(PublicationException.class, failure -> assertThat(failure.field()).isEqualTo("attachments.official_url"));
        }
        // 새 발행 정책은 인코딩한 키 이름도 풀어서 본다.
        assertThat(CitizenAttachmentRules.publishUrl("https://example.org/file?%74oken=1")).isFalse();
        // 인코딩한 세미콜론도 경로 매개변수로 본다. query 키와 같은 기준이다.
        for (String encoded : List.of("%3Bjsessionid=1", "%3bjsessionid=1")) {
            assertThat(CitizenAttachmentRules.publishUrl("https://example.org/file" + encoded)).as(encoded).isFalse();
        }
        assertThat(CitizenAttachmentRules.publishUrl("https://example.org/file?mId=0501&bIdx=1&currentPage=2&searchKeyword=%EA%B0%80")).isTrue();
    }

    @ParameterizedTest
    @CsvSource({"notice_key,notices", "fact_key,field_value", "evidence_key,evidence", "attachment_key,attachments", "read_status,attachments.read_status",
            "restricted_with_hash,attachments.disclosure", "restricted_with_version,attachments.document_version_id",
            "public_without_name,attachments.file_name", "attachment_user_info,attachments.official_url", "attachment_scheme_case,attachments.official_url",
            "locator_item,evidence.locator.item", "locator_missing,evidence.locator", "pair_code,locations.place_purposes",
            "pairs_null,locations.place_purposes", "period_knowledge,other_periods", "periods_object,other_periods", "attached_role,document_links.role",
            "empty_root_key,snapshot", "empty_source_key,sources", "empty_check_key,sources.checks", "empty_link_key,document_links"})
    void lookupStillRejectsBrokenStructureOrReferencesOfOptionalKeys(String change, String field) throws Exception {
        JsonNode example = examples.example("partial");
        Instant at = Instant.parse(example.path("created_at").asText());
        var input = examples.input(example, "synthetic", 0);
        // 그 밖의 기간이 있는 공개본으로 시험한다(예시의 빈 목록에 합성 기간을 하나 더한다).
        ((ObjectNode) input.path("events").get(0).path("revision")).putArray("other_periods").addObject().put("value", "2026. 12. 19.(토) 10:00~12:00")
                .put("knowledge", "known").putNull("reason").put("purpose", "운영 일시").putArray("evidence_ids").add("att1-item2");
        var original = snapshot(UUID.randomUUID().toString(), at, approved(input));
        var broken = altered(original, json -> {
            var notice = (ObjectNode) json.path("notices").get(0);
            var attachments = notice.path("attachments");
            switch (change) {
                case "notice_key" -> notice.put("restricted_document_version_ids", "x");
                case "fact_key" -> ((ObjectNode) notice.path("cost")).put("public_file_name", "x");
                case "evidence_key" -> ((ObjectNode) notice.path("evidence").get(0)).put("raw_asset_path", "x");
                case "attachment_key" -> attachment(attachments, 0).put("public_file_name", "x");
                case "read_status" -> attachment(attachments, 0).put("read_status", "done");
                case "restricted_with_hash" -> attachment(attachments, 3).put("file_sha256", "8".repeat(64));
                case "restricted_with_version" -> attachment(attachments, 3).put("document_version_id", "40000000-0000-4000-8000-000000000012");
                case "public_without_name" -> attachment(attachments, 0).putNull("file_name");
                case "attachment_user_info" -> attachment(attachments, 0).put("official_url", "https://user:pw@example.org/files/1");
                case "attachment_scheme_case" -> attachment(attachments, 0).put("official_url", "HTTPS://example.org/files/1");
                case "locator_item" -> ((ObjectNode) notice.path("evidence").get(1).path("locator")).put("item", "제4항 참조");
                case "locator_missing" -> ((ObjectNode) notice.path("evidence").get(1)).putNull("locator");
                case "pair_code" -> ((ObjectNode) notice.path("locations").path("place_purposes").get(0)).put("code", "venue");
                case "pairs_null" -> ((ObjectNode) notice.path("locations")).putNull("place_purposes");
                case "period_knowledge" -> ((ObjectNode) notice.path("other_periods").get(0)).putNull("value").put("knowledge", "not_applicable")
                        .put("reason", "합성").putArray("evidence_ids");
                case "periods_object" -> notice.putObject("other_periods");
                // 선택 키가 없는 객체는 이름이 빈 키도 정확 비교에서 걸린다.
                case "empty_root_key" -> json.put("", "합성 내부 메모");
                case "empty_source_key" -> ((ObjectNode) json.path("sources").get(0)).put("", "합성 내부 메모");
                case "empty_check_key" -> ((ObjectNode) json.path("sources").get(0).path("checks").get(0)).put("", "합성 내부 메모");
                case "empty_link_key" -> ((ObjectNode) notice.path("document_links").get(0)).put("", "합성 내부 메모");
                default -> ((ObjectNode) notice.path("document_links").get(1)).put("role", "correction");
            }
        });
        assertThatThrownBy(() -> content.verifySnapshot(broken, CitizenPublicationContent.SCHEMA_VERSION, at))
                .isInstanceOfSatisfying(PublicationException.class, failure -> assertThat(failure.field()).isEqualTo(field));
        // 조회 경로에서는 무결성 오류다.
        publish(broken, at, "publish");
        assertThatThrownBy(() -> service.list(null)).isInstanceOfSatisfying(ApiException.class, failure -> assertThat(failure.code()).isEqualTo("SNAPSHOT_INVALID"));
    }

    @Test
    void optionalKeysMayBeOmittedOrNullInPublishedSnapshots() throws Exception {
        JsonNode example = examples.example("legacy");
        Instant at = Instant.parse("2026-12-05T00:00:00Z");
        var original = snapshot(UUID.randomUUID().toString(), at, approved(examples.input(example, "synthetic", 0)));
        for (String variant : List.of("attachments_null", "both_null", "empty", "field_nulls")) {
            var changed = altered(original, json -> {
                var notice = (ObjectNode) json.path("notices").get(0);
                switch (variant) {
                    case "attachments_null" -> notice.putNull("attachments");
                    case "both_null" -> notice.putNull("attachments").putNull("other_periods");
                    case "empty" -> { notice.putArray("attachments"); notice.putArray("other_periods"); }
                    default -> { ((ObjectNode) notice.path("cost")).putNull("purpose").putNull("check_note"); ((ObjectNode) notice.path("evidence").get(0)).putNull("locator"); }
                }
            });
            assertThatCode(() -> content.verifySnapshot(changed, CitizenPublicationContent.SCHEMA_VERSION, at)).as(variant).doesNotThrowAnyException();
        }
    }

    @Test
    void placesUseOnlyVenuesAndProjectAreasWhenPurposeCodesExist() throws Exception {
        JsonNode forms = examples.example("forms"), namphung = examples.example("namphung");
        Instant at = Instant.parse("2026-12-05T00:00:00Z");
        var venue = geocode("합성문화센터");
        when(geocodes.currentImport()).thenReturn(Optional.of(new CitizenGeocodeRepository.GeocodeImport(
                "40000000-0000-4000-8000-000000000901", "a".repeat(64), "kakao-local", "tester", 1, 1, at)));
        var asked = new ArrayList<String>();
        when(geocodes.find(any(), any())).thenAnswer(call -> { asked.addAll(call.<Collection<String>>getArgument(1)); return Map.of(venue.locationSha256(), venue); });
        publish(snapshot(UUID.randomUUID().toString(), at, approved(examples.input(forms, "synthetic", 0))), at, "publish");
        var notice = service.places(null).path("data").path("notices").get(0);
        // 방문 접수처(application_office)는 좌표를 찾지도, 핀·동네에 쓰지도 않는다. 상세의 locations에는 그대로 남는다.
        assertThat(asked).containsExactly(venue.locationSha256());
        assertThat(notice.path("places")).hasSize(1);
        assertThat(notice.path("places").get(0).path("location_text").asText()).isEqualTo("합성문화센터");
        assertThat(notice.path("districts")).extracting(JsonNode::asText).containsExactly("공도읍");
        assertThat(service.places(null).path("data").path("unresolved_count").intValue()).isZero();
        // 남풍저수지: 제출처(submission)는 지도·동네에서 빠지고, 적용 지역의 보개면은 유지된다.
        asked.clear();
        publish(snapshot(UUID.randomUUID().toString(), at, approved(examples.input(namphung, "real", 0))), at, "publish");
        var area = service.places(null).path("data").path("notices").get(0);
        assertThat(asked).isEmpty();
        assertThat(area.path("places")).isEmpty();
        assertThat(area.path("scope").asText()).isEqualTo("places");
        assertThat(area.path("districts")).extracting(JsonNode::asText).containsExactly("보개면");
    }

    @Test
    void rollbackToAnOlderSnapshotStillReadsNewerSnapshotsInHistoryAndChanges() throws Exception {
        JsonNode example = examples.example("namphung");
        JsonNode before = example.path("history").path("entries").get(0).path("after");
        String event = example.path("notice").path("event_id").asText();
        Instant first = Instant.parse("2026-12-01T19:41:37.415577Z"), second = Instant.parse("2026-12-05T00:00:00Z");
        // A: 첨부 정보가 없는 기존 공개본 → B: 새 키가 든 공개본 → C: 판독 상태만 바뀐 공개본 → A로 복구.
        var a = snapshot(UUID.randomUUID().toString(), first, approved(examples.input(before, "real", 0)));
        var b = snapshot(UUID.randomUUID().toString(), second, approved(examples.input(example, "real", 0)));
        var readOnly = examples.input(example, "real", 0);
        var revision = (ObjectNode) readOnly.path("events").get(0).path("revision");
        revision.put("revision_id", "a77a0000-0000-4000-8000-0000000000c3");
        attachment(revision.path("attachments"), 0).put("read_status", "partial").put("status_reason", "삽입 도면의 글자는 일부만 판독했습니다.");
        var c = snapshot(UUID.randomUUID().toString(), second.plusSeconds(3600), approved(readOnly));
        publish(a, first, "publish");
        publish(b, second, "publish");
        publish(c, second.plusSeconds(3600), "publish");
        publish(a, second.plusSeconds(7200), "rollback");

        var detail = service.notice(UUID.fromString(event), UUID.fromString(a.id()), null, 1000).path("data");
        assertThat(detail.path("notice")).isEqualTo(before.path("notice"));
        assertThat(detail.path("notice").has("attachments")).isFalse();
        var entries = detail.path("history").path("entries");
        assertThat(entries).extracting(entry -> entry.path("kind").asText() + ":" + entry.path("action").asText())
                .containsExactly("first_observed:publish", "changed:publish", "changed:publish", "changed:rollback");
        assertThat(entries.get(1).path("before").path("notice")).isEqualTo(before.path("notice"));
        assertThat(entries.get(1).path("after").path("notice")).isEqualTo(example.path("notice"));
        assertThat(entries.get(1).path("after").path("sources")).isEqualTo(example.path("sources"));
        // 판독 상태만 바뀐 발행은 상세 이력에 남는다.
        assertThat(entries.get(2).path("after").path("notice").path("attachments").get(0).path("read_status").asText()).isEqualTo("partial");
        assertThat(entries.get(3).path("after").path("notice")).isEqualTo(before.path("notice"));

        var changes = service.changes(null, 20).path("data").path("changes");
        // 변경 피드에는 값이 바뀐 발행(B)과 복구만 나온다. 판독 상태만 바뀐 C는 없다.
        assertThat(changes).extracting(change -> change.path("kind").asText() + ":" + change.path("snapshot_id").asText())
                .containsExactly("changed:" + a.id(), "changed:" + b.id());
        var fields = changes.get(1).path("fields");
        // 그 밖의 기간은 신청 기간·진행 일정 다음, 장소 앞에 온다.
        assertThat(fields).extracting(item -> item.path("field").asText())
                .containsExactly("application_period", "other_periods", "locations", "application_method");
        assertThat(fields.get(1).path("before").isNull()).isTrue();
        assertThat(fields.get(1).path("after")).isEqualTo(mapper.readTree("[\"시설 사용 기간: 사용개시일로부터 2031년 12월 31일까지\"]"));
        assertThat(changes.get(0).path("fields").get(1).path("after").isNull()).isTrue();
        assertThat(changes.toString()).doesNotContain("read_status", "attachments");
    }

    @Test
    void changeFeedKeepsEachOtherPeriodApart() throws Exception {
        JsonNode example = examples.example("partial");
        Instant at = Instant.parse("2026-12-05T00:00:00Z");
        // 합성 기간: 7월이 시설 사용 기간에서 공사 기간으로 옮겨 간다. 값을 한 줄로 이으면 전후가 같아 보인다.
        var before = snapshot(UUID.randomUUID().toString(), at, approved(withPeriods(example, "40000000-0000-4000-8000-000000000005",
                List.of("2026년 6월", "2026년 7월"), List.of("2026년 8월"))));
        var after = snapshot(UUID.randomUUID().toString(), at.plusSeconds(3600), approved(withPeriods(example, "40000000-0000-4000-8000-0000000000c5",
                List.of("2026년 6월"), List.of("2026년 7월", "2026년 8월"))));
        publish(before, at, "publish");
        publish(after, at.plusSeconds(3600), "publish");
        var changes = service.changes(null, 20).path("data").path("changes");
        assertThat(changes).hasSize(1);
        assertThat(changes.get(0).path("fields")).hasSize(1);
        var field = changes.get(0).path("fields").get(0);
        assertThat(field.path("field").asText()).isEqualTo("other_periods");
        // 기간마다 '용도: 값' 한 줄이라 어느 기간이 바뀌었는지 보인다.
        assertThat(field.path("before")).isEqualTo(mapper.readTree("[\"시설 사용 기간: 2026년 6월, 2026년 7월\",\"공사 기간: 2026년 8월\"]"));
        assertThat(field.path("after")).isEqualTo(mapper.readTree("[\"시설 사용 기간: 2026년 6월\",\"공사 기간: 2026년 7월, 2026년 8월\"]"));
    }

    @Test
    void changeFeedSeesAPeriodValueSplitInTwo() throws Exception {
        JsonNode example = examples.example("partial");
        Instant at = Instant.parse("2026-12-05T00:00:00Z");
        // 합성 기간: 쉼표가 든 값 하나가 값 둘로 나뉜다. 표시 줄은 전후가 같지만 값 목록이 다르므로 변경이다.
        var before = snapshot(UUID.randomUUID().toString(), at, approved(withPeriods(example, "40000000-0000-4000-8000-000000000005",
                List.of("2026년 6월, 2026년 7월 제외"), List.of("2026년 8월"))));
        var after = snapshot(UUID.randomUUID().toString(), at.plusSeconds(3600), approved(withPeriods(example, "40000000-0000-4000-8000-0000000000c5",
                List.of("2026년 6월", "2026년 7월 제외"), List.of("2026년 8월"))));
        publish(before, at, "publish");
        publish(after, at.plusSeconds(3600), "publish");
        var changes = service.changes(null, 20).path("data").path("changes");
        assertThat(changes).hasSize(1);
        assertThat(changes.get(0).path("fields")).hasSize(1);
        assertThat(changes.get(0).path("fields").get(0).path("field").asText()).isEqualTo("other_periods");
    }

    private ObjectNode withPeriods(JsonNode example, String revisionId, List<String> use, List<String> construction) {
        var input = examples.input(example, "synthetic", 0);
        var revision = ((ObjectNode) input.path("events").get(0).path("revision")).put("revision_id", revisionId);
        var periods = revision.putArray("other_periods");
        for (var entry : List.of(Map.entry("시설 사용 기간", use), Map.entry("공사 기간", construction))) {
            var period = periods.addObject();
            period.set("value", mapper.valueToTree(entry.getValue()));
            period.put("knowledge", "known").putNull("reason").put("purpose", entry.getKey()).putArray("evidence_ids").add("att1-item2");
        }
        return input;
    }

    private void longAttachmentQuotes(ObjectNode input, int count, int length) {
        // 첨부 문서 전체를 한 블록으로 더해 긴 인용을 만든다(원문 글자는 그대로다).
        var document = (ObjectNode) input.path("documents").get(1);
        String text = document.path("cleaned_text").asText();
        document.withArray("block_index").addObject().put("block_id", "whole").putNull("page").put("text", text);
        var link = (ArrayNode) input.path("events").get(0).path("document_links").get(1).path("evidence_ids");
        for (int i = 0; i < count; i++) {
            String id = "long-" + i;
            var quote = input.withArray("evidence").addObject().put("evidence_id", id).put("document_version_id", document.path("document_version_id").asText())
                    .put("block_id", "whole").put("quote", text.substring(text.offsetByCodePoints(0, i), text.offsetByCodePoints(0, i + length)))
                    .put("start_char", i).put("end_char", i + length).put("text_sha256", document.path("text_sha256").asText());
            quote.putObject("locator").put("kind", "text").putNull("item").putNull("page").putNull("table").putNull("row").putNull("column").putNull("image");
            link.add(id);
        }
    }

    private static ObjectNode attachment(JsonNode attachments, int index) { return (ObjectNode) attachments.get(index); }

    private CitizenGeocodeRepository.Geocode geocode(String text) {
        return new CitizenGeocodeRepository.Geocode(ReviewedImportReader.sha256(text.getBytes(StandardCharsets.UTF_8)), text, "matched",
                new BigDecimal("37.0080000"), new BigDecimal("127.2797000"), "4155025000", "공도읍", "가상 장소", null, "keyword", Instant.parse("2026-12-05T00:00:00Z"));
    }

    /** 입력을 읽어(검증) 승인된 revision 행으로 만든다. 승인 명령 자체는 MySQL 시험이 거친다. */
    private PublicationRepository.Revision approved(ObjectNode input) throws Exception {
        examples.writeSources(input, root);
        var batch = reader.read(input.toString().getBytes(StandardCharsets.UTF_8), root);
        for (var document : batch.documents()) documents.put(document.versionId(), view(document));
        return row(batch.events().getFirst().payloadJson());
    }

    private SourceView view(kr.ac.myai.backend.importing.ReviewedBatch.Document document) {
        return new SourceView(new PublicationRepository.Document(document.id(), document.versionId(), document.versionNo(),
                document.textSha256(), document.metadataJson(), document.privateContentRef()));
    }

    private PublicationRepository.Revision row(String payloadJson) throws Exception {
        var payload = (ObjectNode) mapper.readTree(payloadJson);
        var revision = (ObjectNode) payload.path("revision");
        revision.put("review_status", "approved").put("publication_intent", "public");
        String json = payload.toString();
        return new PublicationRepository.Revision(revision.path("revision_id").asText(), revision.path("event_id").asText(), revision.path("revision_no").asLong(),
                "approved", "public", json, ReviewedImportReader.sha256(json.getBytes(StandardCharsets.UTF_8)), revision.path("revision_id").asText(), 1);
    }

    private PublicationRepository.Snapshot snapshot(String id, Instant at, PublicationRepository.Revision... rows) throws Exception {
        String kind = mapper.readTree(rows[0].payload()).path("data_kind").asText();
        var command = new PublicationCommand.CitizenPublish("citizen-publication-command-v1", "publish", "계약 예시 공개", kind,
                List.of(rows).stream().map(row -> UUID.fromString(row.id())).toList(), null);
        return content.snapshot(command, List.of(rows), documents, id, at);
    }

    private PublicationRepository.Snapshot altered(PublicationRepository.Snapshot original, Consumer<ObjectNode> change) throws Exception {
        var json = (ObjectNode) mapper.readTree(original.canonical());
        change.accept(json);
        String value = json.toString();
        return new PublicationRepository.Snapshot(original.id(), original.mode(), original.caseId(), value,
                ReviewedImportReader.sha256(value.getBytes(StandardCharsets.UTF_8)), original.kind(), null, null);
    }

    /** 공개 감사 한 줄을 더해 그 공개본을 head로 삼는다(발행·복구). */
    private void publish(PublicationRepository.Snapshot snapshot, Instant at, String action) {
        snapshots.put(snapshot.id(), snapshot);
        created.putIfAbsent(snapshot.id(), at);
        audits.add(new PublicSnapshotRepository.CitizenHistoric(snapshot.id(), null, at, action, audits.size(), audits.isEmpty() ? null : audits.getLast().snapshotId()));
    }
}
