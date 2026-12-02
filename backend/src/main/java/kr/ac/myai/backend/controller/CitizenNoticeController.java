package kr.ac.myai.backend.controller;

import com.fasterxml.jackson.databind.JsonNode;
import kr.ac.myai.backend.exception.ApiException;
import kr.ac.myai.backend.service.CitizenNoticeService;
import org.springframework.context.annotation.Profile;
import org.springframework.util.MultiValueMap;
import org.springframework.web.bind.annotation.*;

import java.util.UUID;

@RestController
@Profile("!fixture & !local-api")
@RequestMapping("/api/v1/citizen/notices")
public class CitizenNoticeController {
    private final CitizenNoticeService notices;

    public CitizenNoticeController(CitizenNoticeService notices) { this.notices = notices; }

    @GetMapping
    public JsonNode list(@RequestParam MultiValueMap<String, String> parameters) {
        return notices.list(snapshot(parameters, false));
    }

    // 아래 두 리터럴 경로는 /{eventId}보다 우선한다. Caddy가 넘기는 /api/v1/citizen/notices/* 안에 둔다.
    @GetMapping("/places")
    public JsonNode places(@RequestParam MultiValueMap<String, String> parameters) {
        return notices.places(snapshot(parameters, false));
    }

    @GetMapping("/changes")
    public JsonNode changes(@RequestParam MultiValueMap<String, String> parameters) {
        if (parameters.keySet().stream().anyMatch(key -> !key.equals("snapshot_id") && !key.equals("limit") && !key.equals("kinds")))
            throw ApiException.invalid("query", "지원하는 조회 조건을 확인해 주세요.");
        var rest = new org.springframework.util.LinkedMultiValueMap<>(parameters);
        Long limit = number(rest, "limit");
        rest.remove("limit");
        var kinds = kinds(rest.remove("kinds"));
        int max = CitizenNoticeService.MAX_CHANGES;
        int value = limit == null ? 20 : (int) Math.max(0, Math.min(limit, max + 1L));
        return notices.changes(snapshot(rest, false), value, kinds);
    }

    @GetMapping("/{eventId}")
    public JsonNode notice(@PathVariable("eventId") String eventId, @RequestParam MultiValueMap<String, String> parameters) {
        UUID event = uuid(eventId, "event_id"), selected = snapshot(parameters, true);
        Long before = number(parameters, "history_before_version");
        Long limit = number(parameters, "history_limit");
        int max = kr.ac.myai.backend.repository.PublicSnapshotRepository.MAX_CITIZEN_HISTORY;
        // 범위 검사는 서비스가 한다. int로 바꿀 때 넘쳐 범위 안 값이 되지 않도록 범위 밖 값은 범위 밖으로 둔다.
        int value = limit == null ? max : (int) Math.max(0, Math.min(limit, max + 1L));
        return notices.notice(event, selected, before, value);
    }

    private UUID snapshot(MultiValueMap<String, String> parameters, boolean required) {
        if (parameters.keySet().stream().anyMatch(key -> !key.equals("snapshot_id")
                && !(required && (key.equals("history_before_version") || key.equals("history_limit"))))) {
            throw ApiException.invalid("query", "지원하는 조회 조건을 확인해 주세요.");
        }
        var values = parameters.get("snapshot_id");
        if (values == null && !required) return null;
        if (values == null || values.size() != 1) throw ApiException.invalid("snapshot_id", "목록과 같은 공개본 ID를 하나 지정해 주세요.");
        return uuid(values.getFirst(), "snapshot_id");
    }

    /** kinds=changed,restored처럼 쉼표로 나눈 변경 종류. 없으면 모든 종류다. 빈 값·중복·모르는 종류는 거부한다. */
    private java.util.Set<String> kinds(java.util.List<String> values) {
        if (values == null) return CitizenNoticeService.CHANGE_KINDS;
        if (values.size() != 1 || values.getFirst() == null || values.getFirst().isEmpty())
            throw ApiException.invalid("kinds", "변경 종류를 쉼표로 나눠 한 번만 지정해 주세요.");
        var result = new java.util.LinkedHashSet<String>();
        for (var kind : values.getFirst().split(",", -1)) {
            if (!CitizenNoticeService.CHANGE_KINDS.contains(kind) || !result.add(kind))
                throw ApiException.invalid("kinds", "changed·withdrawn·restored 중에서 중복 없이 지정해 주세요.");
        }
        return java.util.Set.copyOf(result);
    }

    private Long number(MultiValueMap<String, String> parameters, String field) {
        var values = parameters.get(field);
        if (values == null) return null;
        if (values.size() != 1 || values.getFirst() == null || !values.getFirst().matches("[1-9][0-9]{0,18}"))
            throw ApiException.invalid(field, "양의 정수 하나를 지정해 주세요.");
        try { return Long.parseLong(values.getFirst()); }
        catch (NumberFormatException failure) { throw ApiException.invalid(field, "지원하는 정수 범위를 확인해 주세요."); }
    }

    private UUID uuid(String value, String field) {
        if (value == null || !value.matches("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")) {
            throw ApiException.invalid(field, "소문자 표준 UUID 형식을 사용해 주세요.");
        }
        return UUID.fromString(value);
    }
}
