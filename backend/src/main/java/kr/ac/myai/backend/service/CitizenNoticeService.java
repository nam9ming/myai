package kr.ac.myai.backend.service;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ArrayNode;
import com.fasterxml.jackson.databind.node.ObjectNode;
import kr.ac.myai.backend.exception.ApiException;
import kr.ac.myai.backend.importing.CitizenAttachmentRules;
import kr.ac.myai.backend.importing.ImportException;
import kr.ac.myai.backend.importing.ReviewedImportReader;
import kr.ac.myai.backend.logging.PublicRequestLogContext;
import kr.ac.myai.backend.publication.CitizenPublicationContent;
import kr.ac.myai.backend.publication.PublicationContent;
import kr.ac.myai.backend.publication.PublicationException;
import kr.ac.myai.backend.repository.CitizenGeocodeRepository;
import kr.ac.myai.backend.repository.PublicSnapshotRepository;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.context.annotation.Profile;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.time.DateTimeException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;

@Service
@Profile("!fixture")
@Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
public class CitizenNoticeService {
    private static final int HISTORY_BYTES = 8 * 1024 * 1024;
    private static final int UNAVAILABLE_METADATA_BYTES = 1024;
    // 변경 피드는 최근 공개본 여러 개를 읽으므로 상세 이력과 다른 읽기 예산을 쓴다. 결과는 공개본별로 캐시한다.
    private static final long CHANGES_BYTES = 192L * 1024 * 1024;
    public static final int CHANGES_WINDOW = 20;
    public static final int MAX_CHANGES = 100;
    // 변경 피드의 종류. 순서는 응답 정렬과 무관하다(정렬은 head 버전·event_id).
    public static final Set<String> CHANGE_KINDS = Set.of("changed", "withdrawn", "restored");
    // 안성시 읍면동(행정동). 설정 화면의 동네 선택지와 같다.
    // 안성시 행정동(H) 코드. 카카오 행정구역 조회 결과(2026-12-02)와 같다. 좌표 반입 때 이름과 코드를 짝으로 검사한다.
    public static final Map<String, String> DISTRICT_CODES = Map.ofEntries(
            Map.entry("공도읍", "4155025000"),Map.entry("보개면", "4155031000"),Map.entry("금광면", "4155032000"),Map.entry("서운면", "4155033000"),Map.entry("미양면", "4155034000"),Map.entry("대덕면", "4155035000"),Map.entry("양성면", "4155036000"),Map.entry("원곡면", "4155038000"),Map.entry("일죽면", "4155039000"),Map.entry("죽산면", "4155040000"),Map.entry("삼죽면", "4155041000"),Map.entry("고삼면", "4155042000"),Map.entry("안성1동", "4155051000"),Map.entry("안성2동", "4155052000"),Map.entry("안성3동", "4155053000"));
    public static final List<String> DISTRICTS = List.of("공도읍", "보개면", "금광면", "서운면", "미양면", "대덕면", "양성면",
            "원곡면", "일죽면", "죽산면", "삼죽면", "고삼면", "안성1동", "안성2동", "안성3동");
    // 적용 지역이 안성시 전역임이 분명한 표현만 '전체'로 본다(특정 읍면동이 함께 있으면 전체가 아니다).
    private static final Pattern CITYWIDE = Pattern.compile(
            "^(경기도\\s*)?안성시(\\s*(전체|전역|전 지역|전지역|관내|관내 전체|전 읍면동))?$|안성시\\s*(전체|전역|전\\s*지역|전\\s*읍면동)(?!\\s*(일부|중|내\\s*일부))");
    // 실제 시군 이름만 대조한다('신청시'처럼 '시'로 끝나는 낱말을 다른 시로 보지 않게). 안성과 맞닿거나 경기도인 시군.
    private static final Pattern OTHER_CITY = Pattern.compile("(수원|성남|의정부|안양|부천|광명|평택|동두천|안산|고양|과천|구리|남양주|오산|시흥|군포"
            + "|의왕|하남|용인|파주|이천|김포|화성|광주|양주|포천|여주|천안|아산|청주|세종|서울)시|(연천|가평|양평|진천|음성)군");
    // 변경 피드에서 대표로 먼저 보일 필드 순서. 나머지는 계약 순서.
    private static final List<String> CHANGE_PRIORITY = List.of("application_period", "occurrences", "other_periods", "locations", "cost");
    private final PublicSnapshotRepository repository;
    private final CitizenGeocodeRepository geocodes;
    private final CitizenPublicationContent citizens;
    private final PublicationContent shared;
    private final ObjectMapper mapper;
    // 검증을 마친 선택 공개본(현재본과 교체본). 공개본 행은 바뀌지 않으므로 checksum과 메타데이터가 같으면 다시
    // 검증·파싱하지 않는다. 원문과 checksum의 대조는 매번 한다. 이력 공개본은 넣지 않는다(밀어내지 않게).
    // shortcut: 8MiB 공개본은 파싱 후 약 30MiB라 2개까지만 둔다. 동시 선택 공개본이 늘면 크기 기준 상한으로 바꾼다.
    private final Map<List<Object>, JsonNode> verifiedSnapshots = java.util.Collections.synchronizedMap(
            new java.util.LinkedHashMap<>(8, 0.75f, true) {
                @Override protected boolean removeEldestEntry(Map.Entry<List<Object>, JsonNode> eldest) { return size() > 2; }
            });

    // 공개본별 전체 변경 목록(limit 적용 전). limit이 키에 들어가면 값을 바꿔 가며 캐시를 우회할 수 있어 공개본만 키로 쓴다.
    private final Map<List<Object>, ObjectNode> changesCache = java.util.Collections.synchronizedMap(
            new java.util.LinkedHashMap<>(8, 0.75f, true) {
                @Override protected boolean removeEldestEntry(Map.Entry<List<Object>, ObjectNode> eldest) { return size() > 4; }
            });
    private final Object changesBuild = new Object();

    public CitizenNoticeService(PublicSnapshotRepository repository, CitizenPublicationContent citizens, PublicationContent shared, ObjectMapper mapper) {
        this(repository, null, citizens, shared, mapper);
    }

    @Autowired
    public CitizenNoticeService(PublicSnapshotRepository repository, CitizenGeocodeRepository geocodes, CitizenPublicationContent citizens,
                                PublicationContent shared, ObjectMapper mapper) {
        this.repository = repository; this.geocodes = geocodes; this.citizens = citizens; this.shared = shared; this.mapper = mapper;
    }

    /** 공지마다 장소 원문의 좌표(여러 개 가능)와 지역 범위. 좌표는 파생 자료라 공개본과 따로 저장된다. */
    public JsonNode places(UUID snapshotId) {
        JsonNode selected = select(snapshotId, new Reads(HISTORY_BYTES));
        var data = shared.select(selected, "created_at data_kind mode timezone");
        var texts = new LinkedHashMap<String, List<String>>();
        var keys = new LinkedHashSet<String>();
        for (var notice : selected.path("notices")) {
            var list = mapped(notice.path("locations"));
            texts.put(notice.path("event_id").textValue(), list);
            for (var text : list) if (text != null) keys.add(sha(text));
        }
        // 반입 정보를 먼저 읽고 그 반입의 행만 읽어, 응답의 좌표와 반입 정보가 항상 같은 반입이다.
        var latest = geocodes == null ? java.util.Optional.<CitizenGeocodeRepository.GeocodeImport>empty() : geocodes.currentImport();
        var found = latest.isEmpty() ? Map.<String, CitizenGeocodeRepository.Geocode>of() : geocodes.find(latest.get().importId(), keys);
        if (latest.isPresent()) data.putObject("geocoding").put("import_id", latest.get().importId()).put("provider", latest.get().provider())
                .put("imported_at", latest.get().importedAt().toString());
        else data.putNull("geocoding");
        int unresolved = 0;
        var notices = data.putArray("notices");
        for (var notice : selected.path("notices")) {
            String eventId = notice.path("event_id").textValue();
            var item = notices.addObject().put("event_id", eventId);
            var districts = new LinkedHashSet<String>();
            var regionDistricts = new LinkedHashSet<String>();
            boolean citywide = false;
            // 쉼표·가운뎃점·빗금·세미콜론으로 나눈 조각마다 본다. '제외'가 든 조각의 읍면동만 빼고 나머지 포함 지역은 쓴다.
            var segments = new ArrayList<String>();
            for (var region : known(notice.path("regions"))) segments.addAll(List.of(region.split("[,·/;，]")));
            // 제외 조각이 하나라도 있으면 '전체'에서 일부를 뺀 것이라 citywide로 두지 않는다(그 동네에 보이지 않게).
            boolean excluded = segments.stream().anyMatch(part -> part.contains("제외"));
            // 제외 조각에 나온 읍면동은 진행 장소 좌표로도 다시 넣지 않는다.
            var excludedDistricts = segments.stream().filter(part -> part.contains("제외"))
                    .flatMap(part -> DISTRICTS.stream().filter(part::contains)).toList();
            for (var region : segments) {
                region = region.strip();
                if (region.isEmpty() || region.contains("제외")) continue;
                // 부정·한정 표현('전체가 아닌', '일부')이 있으면 전체로 보지 않는다(읍면동 이름은 그대로 쓴다).
                boolean limited = region.contains("아닌") || region.contains("아니") || region.contains("일부");
                var named = DISTRICTS.stream().filter(region::contains).toList();
                regionDistricts.addAll(named);
                districts.addAll(named);
                // 다른 시군의 '전 읍면동'을 안성 전체로 보지 않도록, 안성을 명시하고 다른 시군 이름이 없는 문구만 받는다.
                if (named.isEmpty() && !limited && region.contains("안성") && !OTHER_CITY.matcher(region.replace("안성시", "")).find()
                        && CITYWIDE.matcher(region.strip()).find()) citywide = true;
            }
            var places = mapper.createArrayNode();
            int index = 0;
            for (var text : texts.get(eventId)) {
                index++;
                if (text == null) continue;
                var geocode = found.get(sha(text));
                if (geocode == null || !"matched".equals(geocode.status())) { unresolved++; continue; }
                places.addObject().put("place_id", UUID.nameUUIDFromBytes((eventId + "#" + index + "#" + text).getBytes(StandardCharsets.UTF_8)).toString())
                        .put("location_text", text).put("latitude", geocode.latitude()).put("longitude", geocode.longitude())
                        .put("region_code", geocode.regionCode()).put("region_name", geocode.regionName())
                        // 주소 검색 결과는 이름이 아니라 주소라 내보내지 않는다. 장소명(키워드 검색)만 준다.
                        .put("matched_name", "keyword".equals(geocode.queryKind()) ? geocode.matchedName() : null);
                if (DISTRICTS.contains(geocode.regionName())) districts.add(geocode.regionName());
            }
            districts.removeAll(excludedDistricts);
            // 적용 지역에 특정 읍면동이 함께 나오면 전체가 아니다(진행 장소의 읍면동은 적용 범위를 줄이지 않는다).
            // 지역도 장소도 모르면 unknown이며 '안성시 전체'에서만 보인다.
            String scope = citywide && !excluded && regionDistricts.isEmpty() ? "citywide" : districts.isEmpty() ? "unknown" : "places";
            item.put("scope", scope);
            var names = item.putArray("districts");
            districts.forEach(names::add);
            item.set("places", places);
        }
        data.put("unresolved_count", unresolved);
        return envelope(selected, data);
    }

    /** 최근 공개본끼리 비교한 공지 변경(바뀜·공개 목록에서 제외·다시 공개). 처음 공개는 넣지 않는다. */
    public JsonNode changes(UUID snapshotId, int limit) {
        return changes(snapshotId, limit, CHANGE_KINDS);
    }

    /** 고른 종류의 변경만 최신 공개본부터 limit건. 종류를 먼저 거른 뒤 한도를 적용한다. */
    public JsonNode changes(UUID snapshotId, int limit, Set<String> kinds) {
        if (limit < 1 || limit > MAX_CHANGES) throw ApiException.invalid("limit", "변경 개수는1~100을 사용해 주세요.");
        if (kinds.isEmpty() || !CHANGE_KINDS.containsAll(kinds)) throw ApiException.invalid("kinds", "변경 종류를 확인해 주세요.");
        JsonNode selected = select(snapshotId, new Reads(HISTORY_BYTES));
        String selectedId = selected.path("snapshot_id").textValue();
        // 롤백으로 같은 공개본이 다시 head가 되면 버전이 바뀌므로 head 버전까지 키에 넣는다.
        var window = repository.citizenAudits(selectedId, CHANGES_WINDOW);
        var audits = window.audits();
        if (window.headVersion() < 0 || audits.isEmpty()) throw invalid();
        // 캐시를 보기 전에 감사 범위·행 수·연결을 확인한다(캐시가 있어도 손상된 이력으로 응답하지 않게).
        checkWindow(selectedId, window.headVersion(), audits);
        var key = List.<Object>of(selectedId, selected.path("created_at").asText(), window.headVersion());
        ObjectNode full = changesCache.get(key);
        if (full == null) {
            // 동시에 캐시가 비어 있어도 한 번만 계산한다(공개본 여러 개 읽기는 무겁다).
            synchronized (changesBuild) {
                full = changesCache.get(key);
                if (full == null) {
                    full = buildChanges(selected, window.headVersion(), audits);
                    changesCache.put(key, full);
                }
            }
        }
        // 고른 종류의 목록(종류마다 최신 100건)을 합쳐 최신 공개본·event_id 순으로 limit건만 복사한다.
        var data = shared.select(full, "created_at data_kind mode timezone window");
        var picked = new ArrayList<JsonNode>();
        for (var kind : CHANGE_KINDS) if (kinds.contains(kind)) full.path("by_kind").path(kind).forEach(picked::add);
        picked.sort(Comparator.comparingLong((JsonNode n) -> n.path("head_version").longValue()).reversed()
                .thenComparing(n -> n.path("event_id").asText()));
        var changes = data.putArray("changes");
        picked.stream().limit(limit).forEach(change -> changes.add(change.deepCopy()));
        return envelope(selected, data);
    }

    private void checkWindow(String selectedId, long head, List<PublicSnapshotRepository.CitizenHistoric> audits) {
        // DB의 실제 head 버전에서 기대 범위를 계산해, 감사가 빠지거나 끝이 다른 공개본이거나 연결이 끊기면 쓰지 않는다.
        long start = Math.max(0, head - CHANGES_WINDOW + 1);
        if (audits.getLast().version() != head || !selectedId.equals(audits.getLast().snapshotId())
                || audits.getFirst().version() != start || audits.size() != head - start + 1) throw invalid();
        for (int i = 1; i < audits.size(); i++)
            if (audits.get(i).version() != audits.get(i - 1).version() + 1
                    || !Objects.equals(audits.get(i).beforeId(), audits.get(i - 1).snapshotId())) throw invalid();
    }

    private ObjectNode buildChanges(JsonNode selected, long head, List<PublicSnapshotRepository.CitizenHistoric> audits) {
        String selectedId = selected.path("snapshot_id").textValue();
        var reads = new Reads(CHANGES_BYTES);
        var current = new HashSet<String>();
        selected.path("notices").forEach(n -> current.add(n.path("event_id").textValue()));
        record Entry(long version, String eventId, ObjectNode node) { }
        var entries = new ArrayList<Entry>();
        var seen = new HashSet<String>();
        Map<String, JsonNode> previous = null;
        String previousId = null;
        long expected = audits.getFirst().version();
        for (var audit : audits) {
            if (audit.version() != expected++ || previousId != null && !previousId.equals(audit.beforeId())
                    || audit.snapshotId() == null || audit.publishedAt() == null) throw invalid();
            previousId = audit.snapshotId();
            JsonNode snapshot = audit.snapshotId().equals(selectedId) ? selected : reads.historic(audit.snapshotId());
            if (!snapshot.path("data_kind").equals(selected.path("data_kind"))) continue;
            var notices = new LinkedHashMap<String, JsonNode>();
            snapshot.path("notices").forEach(n -> notices.put(n.path("event_id").textValue(), n));
            if (previous != null) {
                for (var id : notices.keySet()) {
                    if (!previous.containsKey(id) && seen.contains(id))
                        entries.add(new Entry(audit.version(), id, change("restored", id, notices.get(id), audit, current)));
                }
                for (var item : previous.entrySet()) {
                    String id = item.getKey();
                    JsonNode after = notices.get(id);
                    if (after == null) {
                        entries.add(new Entry(audit.version(), id, change("withdrawn", id, item.getValue(), audit, current)));
                    } else if (!Objects.equals(item.getValue().path("revision_id"), after.path("revision_id"))) {
                        var fields = fields(item.getValue(), after);
                        if (!fields.isEmpty()) {
                            var node = change("changed", id, after, audit, current);
                            // 지금 공개본에 없는 공지는 철회와 같이 제목만 남기고 값은 다시 내보내지 않는다.
                            if (current.contains(id)) node.set("fields", fields);
                            entries.add(new Entry(audit.version(), id, node));
                        }
                    }
                }
                seen.addAll(previous.keySet());
            }
            previous = notices;
        }
        entries.sort(Comparator.comparingLong(Entry::version).reversed().thenComparing(Entry::eventId));
        var data = shared.select(selected, "created_at data_kind mode timezone");
        data.putObject("window").put("from_version", audits.getFirst().version()).put("to_version", audits.getLast().version())
                .put("publications", audits.size());
        // 요청 한도(최대 100)보다 많이 둘 필요가 없어 캐시에는 종류마다 최신 100건까지만 담는다.
        // 종류별로 따로 자르므로 철회가 많아도 바뀐·다시 공개된 공지가 밀려나지 않는다.
        var byKind = data.putObject("by_kind");
        for (var kind : CHANGE_KINDS) {
            var list = byKind.putArray(kind);
            entries.stream().filter(entry -> entry.node().path("kind").asText().equals(kind)).limit(MAX_CHANGES)
                    .forEach(entry -> list.add(entry.node()));
        }
        return data;
    }

    private ObjectNode change(String kind, String eventId, JsonNode notice, PublicSnapshotRepository.CitizenHistoric audit, Set<String> current) {
        // 철회된 공지는 제목만 남기고 이전 내용은 다시 내보내지 않는다.
        var node = mapper.createObjectNode().put("kind", kind).put("event_id", eventId).put("title", notice.path("title").asText(null))
                .put("snapshot_id", audit.snapshotId()).put("published_at", audit.publishedAt().toString())
                .put("head_version", audit.version()).put("in_current_snapshot", current.contains(eventId));
        node.putArray("fields");
        return node;
    }

    private ArrayNode fields(JsonNode before, JsonNode after) {
        var names = new ArrayList<>(ReviewedImportReader.CITIZEN_FIELDS.subList(0, 14));
        // 첨부의 판독·공개 상태는 비교하지 않는다(상세 이력에만 남는다). 그 밖의 기간은 어느 기간의 값이 바뀔 때만 변경으로 본다.
        names.add("other_periods");
        names.sort(Comparator.comparingInt(name -> { int at = CHANGE_PRIORITY.indexOf(name); return at < 0 ? CHANGE_PRIORITY.size() : at; }));
        var result = mapper.createArrayNode();
        for (var name : names) {
            JsonNode was = value(before.path(name), name), now = value(after.path(name), name);
            // 그 밖의 기간은 값 목록으로 견준다. 표시 줄은 쉼표가 든 값 하나와 값 둘을 구분하지 못한다.
            boolean same = name.equals("other_periods") ? periods(before.path(name)).equals(periods(after.path(name))) : Objects.equals(was, now);
            if (same) continue;
            var item = result.addObject().put("field", name);
            item.set("before", was);
            item.set("after", now);
        }
        return result;
    }

    private JsonNode value(JsonNode field, String name) {
        if (name.equals("other_periods")) {
            // 기간마다 '용도: 값' 한 줄로 둔다. 값을 모두 이어 붙이면 날짜가 다른 기간으로 옮겨 가도 전후가 같아 보인다.
            // 키 생략·null·빈 목록·값 없는 기간은 모두 null이라 확인 상태만 바뀐 경우는 변경이 아니다.
            var values = mapper.createArrayNode();
            for (var period : periods(field)) values.add(period.getKey() + ": " + String.join(", ", period.getValue()));
            return values.isEmpty() ? mapper.nullNode() : values;
        }
        // title·categories는 값 자체, 12사실은 FieldValue의 value만 비교·표시한다.
        JsonNode value = name.equals("title") || name.equals("categories") ? field : field.path("value");
        return value.isMissingNode() ? mapper.nullNode() : value.deepCopy();
    }

    /** 그 밖의 기간에서 확정한 값이 있는 기간만, (용도, 값 목록)으로. */
    private List<Map.Entry<String, List<String>>> periods(JsonNode field) {
        var result = new ArrayList<Map.Entry<String, List<String>>>();
        for (var period : field) {
            var texts = known(period);
            if (!texts.isEmpty()) result.add(Map.entry(period.path("purpose").asText(), texts));
        }
        return result;
    }

    /** 지도 핀과 동네 산정에 쓸 장소. 용도 쌍이 있으면 행사장·사업 대상지만 남기고 접수처·제출처 자리는 null로 둔다(place_id 순번 유지). */
    private List<String> mapped(JsonNode locations) {
        var result = known(locations);
        JsonNode pairs = locations.path("place_purposes");
        // 쌍이 없는 기존 공개본은 지금처럼 모든 장소를 쓴다. 용도를 추정하지 않는다.
        for (int i = 0; i < result.size() && i < pairs.size(); i++) {
            if (!CitizenAttachmentRules.MAP_CODES.contains(pairs.get(i).path("code").asText())) result.set(i, null);
        }
        return result;
    }

    private List<String> known(JsonNode field) {
        var result = new ArrayList<String>();
        if (!"known".equals(field.path("knowledge").textValue())) return result;
        JsonNode value = field.path("value");
        if (value.isTextual() && !value.textValue().isBlank()) result.add(value.textValue());
        else if (value.isArray()) value.forEach(v -> { if (v.isTextual() && !v.textValue().isBlank()) result.add(v.textValue()); });
        return result;
    }

    private static String sha(String text) { return ReviewedImportReader.sha256(text.getBytes(StandardCharsets.UTF_8)); }

    public JsonNode list(UUID snapshotId) {
        JsonNode selected = select(snapshotId, new Reads(HISTORY_BYTES));
        var data = shared.select(selected, "created_at data_kind mode timezone notice_count notices sources");
        // 첨부 목록은 상세에만 싣는다.
        for (var notice : data.path("notices")) ((ObjectNode) notice).remove("attachments");
        return envelope(selected, data);
    }

    public JsonNode notice(UUID eventId, UUID snapshotId, Long beforeVersion, int limit) {
        if (limit < 1 || limit > PublicSnapshotRepository.MAX_CITIZEN_HISTORY) throw ApiException.invalid("history_limit", "이력 개수는1~1000을 사용해 주세요.");
        if (beforeVersion != null && beforeVersion <= 0) throw ApiException.invalid("history_before_version", "양의 정수 버전을 지정해 주세요.");
        if (eventId == null) throw ApiException.invalid("event_id", "시민 공지 ID를 지정해 주세요.");
        if (snapshotId == null) throw ApiException.invalid("snapshot_id", "목록과 같은 공개본을 지정해 주세요.");
        var reads = new Reads(HISTORY_BYTES);
        JsonNode selected = select(snapshotId, reads);
        JsonNode notice = find(selected, eventId.toString());
        if (notice == null) throw new ApiException(HttpStatus.NOT_FOUND, "NOTICE_NOT_FOUND", "공개 시민 공지를 찾을 수 없습니다.", "event_id");
        var data = shared.select(selected, "created_at data_kind mode timezone");
        data.set("notice", notice.deepCopy());
        data.set("sources", sources(selected, notice));
        try {
            data.set("history", history(selected, eventId.toString(), reads, beforeVersion, limit));
            return envelope(selected, data);
        } catch (ApiException failure) {
            if (!failure.code().equals("CITIZEN_HISTORY_TOO_LARGE")) throw failure;
            var unavailable = mapper.createObjectNode().put("scope", "same_data_kind_published_snapshots").put("completeness", "unknown")
                    .put("status", "unavailable").putNull("window").putNull("entries");
            unavailable.putObject("error").put("code", failure.code()).put("retryable", false);
            data.set("history", unavailable);
            return envelope(selected, data, HISTORY_BYTES + UNAVAILABLE_METADATA_BYTES);
        }
    }

    private JsonNode select(UUID snapshotId, Reads reads) {
        boolean explicit = snapshotId != null;
        String id = explicit ? snapshotId.toString() : repository.head(CitizenPublicationContent.CHANNEL).orElseThrow(() ->
                new ApiException(HttpStatus.SERVICE_UNAVAILABLE, "PUBLIC_DATA_NOT_READY", "검토된 시민 공개본이 아직 없습니다.", null));
        var published = repository.citizenPublished(id).orElseThrow(() -> explicit
                ? new ApiException(HttpStatus.NOT_FOUND, "SNAPSHOT_NOT_FOUND", "시민 공개본을 찾을 수 없습니다.", "snapshot_id") : invalid());
        JsonNode selected = reads.verify(id, published, true);
        if (!id.equals(published.currentId())) {
            if (!explicit) throw invalid();
            if (published.currentId() != null) {
                var replacement = repository.citizenPublished(published.currentId()).orElseThrow(this::invalid);
                if (!published.currentId().equals(replacement.currentId())) throw invalid();
                // 교체본 검증을 이전 선택의 이력 누적 예산과 분리한다.
                new Reads(HISTORY_BYTES).verify(published.currentId(), replacement, true);
            }
            throw new ApiException(HttpStatus.CONFLICT, "SNAPSHOT_RETIRED", "공개본이 교체되었습니다. 새 버전을 선택해 주세요.", "snapshot_id", published.currentId());
        }
        PublicRequestLogContext.selected(id, null);
        return selected;
    }

    private ObjectNode history(JsonNode selected, String eventId, Reads reads, Long beforeVersion, int limit) {
        String selectedId = selected.path("snapshot_id").textValue();
        var recorded = repository.citizenHistory(eventId, selectedId, beforeVersion, limit);
        if (recorded.headVersion() < 0) throw invalid();
        if (recorded.endVersion() < 0 || recorded.endVersion() > recorded.headVersion())
            throw ApiException.invalid("history_before_version", "선택한 공개본까지의 이력 버전을 지정해 주세요.");
        long start = recorded.startVersion(), end = recorded.endVersion(), base = Math.max(0, start - 1);
        var audits = recorded.audits();
        if (start != Math.max(0, end - limit + 1) || audits.size() != end - base + 1
                || audits.getLast().version() != end
                || end == recorded.headVersion() && !selectedId.equals(audits.getLast().snapshotId())) throw invalid();
        var history = mapper.createObjectNode().put("scope", "same_data_kind_published_snapshots").put("completeness", "unknown").put("status", "available");
        var window = history.putObject("window").put("from_version", start).put("to_version", end)
                .put("has_more", start > 0).put("limit", limit);
        if (start > 0) window.put("next_before_version", start); else window.putNull("next_before_version");
        var entries = history.putArray("entries");
        history.putNull("error");
        ObjectNode previous = null;
        boolean observed = false, stateKnown = false;
        long expectedVersion = base, outputBytes = 0;
        String previousId = null;
        for (var item : audits) {
            if (item.version() != expectedVersion++ || (item.version() != base || base == 0) && !Objects.equals(previousId, item.beforeId())
                    || base > 0 && item.version() == base && item.beforeId() == null) throw invalid();
            previousId = item.snapshotId();
            if (item.snapshotId() == null || item.publishedAt() == null || !("publish".equals(item.action()) || "rollback".equals(item.action()))
                    || item.version() == 0 && !"publish".equals(item.action())) throw invalid();
            JsonNode snapshot = reads.historic(item.snapshotId());
            if (item.publishedAt().isBefore(Instant.parse(snapshot.path("created_at").textValue()))) throw invalid();
            JsonNode notice = find(snapshot, eventId);
            String revisionId = notice == null ? null : notice.path("revision_id").textValue();
            if (!Objects.equals(revisionId, item.revisionId())) throw invalid();
            if (!snapshot.path("data_kind").equals(selected.path("data_kind"))) continue;
            ObjectNode current = notice == null ? null : state(snapshot, notice);
            if (item.version() < start) {
                previous = current; observed = current != null; stateKnown = true;
                continue;
            }
            if (!stateKnown && current == null && start == 0) continue;
            if (!stateKnown || !Objects.equals(previous, current)) {
                String kind = !observed ? (start == 0 && current != null ? "first_observed" : "observed") : current == null ? "withdrawn" : previous == null ? "restored" : "changed";
                var entry = mapper.createObjectNode().put("kind", kind).put("snapshot_id", item.snapshotId())
                        .put("published_at", item.publishedAt().toString()).put("action", item.action());
                entry.set("before", previous);
                entry.set("after", current);
                outputBytes += size(entry) + 1;
                if (outputBytes > HISTORY_BYTES) throw tooLarge();
                entries.add(entry);
            }
            previous = current;
            stateKnown = true;
            observed |= current != null;
        }
        return history;
    }

    private ObjectNode state(JsonNode snapshot, JsonNode notice) {
        var result = mapper.createObjectNode();
        result.set("notice", notice.deepCopy());
        result.set("sources", sources(snapshot, notice));
        return result;
    }

    private ArrayNode sources(JsonNode snapshot, JsonNode notice) {
        var ids = new HashSet<String>();
        notice.path("source_version_ids").forEach(id -> ids.add(id.textValue()));
        var result = mapper.createArrayNode();
        for (var source : snapshot.path("sources")) if (ids.contains(source.path("document_version_id").textValue())) result.add(source.deepCopy());
        return result;
    }

    private JsonNode find(JsonNode snapshot, String eventId) {
        for (var notice : snapshot.path("notices")) if (eventId.equals(notice.path("event_id").textValue())) return notice;
        return null;
    }

    private ObjectNode envelope(JsonNode selected, ObjectNode data) {
        return envelope(selected, data, HISTORY_BYTES);
    }

    private ObjectNode envelope(JsonNode selected, ObjectNode data, int limit) {
        var result = mapper.createObjectNode().put("schema_version", "citizen-api-v1").put("snapshot_id", selected.path("snapshot_id").textValue())
                .put("generated_at", Instant.now().toString());
        result.set("data", data);
        if (size(result) > limit) throw tooLarge();
        return result;
    }

    private long size(JsonNode value) {
        class Count extends OutputStream {
            long bytes;
            @Override public void write(int value) { bytes++; }
            @Override public void write(byte[] values, int offset, int length) { bytes += length; }
        }
        var count = new Count();
        try { mapper.writeValue(count, value); }
        catch (IOException failure) { throw invalid(); }
        return count.bytes;
    }

    private final class Reads {
        private final Map<String, JsonNode> verified = new HashMap<>();
        private final long budget;
        private long bytes;

        private Reads(long budget) { this.budget = budget; }

        private JsonNode historic(String id) {
            JsonNode cached = verified.get(id);
            if (cached != null) return cached;
            return verify(id, repository.citizenPublished(id).orElseThrow(CitizenNoticeService.this::invalid), false);
        }

        private JsonNode verify(String id, PublicSnapshotRepository.Published published, boolean remember) {
            try {
                var row = published.snapshot();
                shared.check(row != null && id.equals(row.id()), "snapshot_id");
                // 첫 선택도 여기서8MiB 이하로 검증하며, 아래 예산은 이력 누적 읽기를 제한한다.
                var key = java.util.Arrays.<Object>asList(row.id(), row.mode(), row.caseId(), row.checksum(), row.kind(),
                        row.rulesVersion(), row.dictionaryVersion(), published.schemaVersion(), published.createdAt());
                JsonNode snapshot = verifiedSnapshots.get(key);
                byte[] canonical = row.canonical() == null ? null : row.canonical().getBytes(StandardCharsets.UTF_8);
                if (snapshot == null) {
                    citizens.verifySnapshot(row, published.schemaVersion(), published.createdAt());
                    snapshot = shared.parse(row.canonical());
                    if (remember) verifiedSnapshots.put(key, snapshot);
                } else {
                    // 파싱 결과만 재사용한다. 지금 읽은 원문이 검증 때와 같은지는 매번 checksum으로 확인한다.
                    shared.check(canonical != null && ReviewedImportReader.sha256(canonical).equals(row.checksum()), "snapshot.checksum");
                }
                bytes += canonical.length;
                if (bytes > budget) throw tooLarge();
                verified.put(id, snapshot);
                return snapshot;
            } catch (PublicationException | ImportException | DateTimeException failure) { throw invalid(); }
        }
    }

    private ApiException invalid() {
        return new ApiException(HttpStatus.INTERNAL_SERVER_ERROR, "SNAPSHOT_INVALID", "시민 공개본의 무결성·공개 이력을 확인할 수 없습니다.", null);
    }
    private ApiException tooLarge() {
        return new ApiException(HttpStatus.SERVICE_UNAVAILABLE, "CITIZEN_HISTORY_TOO_LARGE", "확보된 공개 이력이 조회 한도를 초과했습니다.", null, false);
    }
}
