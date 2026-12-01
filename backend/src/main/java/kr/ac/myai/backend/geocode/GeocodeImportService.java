package kr.ac.myai.backend.geocode;

import com.fasterxml.jackson.core.StreamReadFeature;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.json.JsonMapper;
import kr.ac.myai.backend.importing.ReviewedImportReader;
import kr.ac.myai.backend.repository.CitizenGeocodeRepository;
import kr.ac.myai.backend.service.CitizenNoticeService;
import kr.ac.myai.backend.repository.CitizenGeocodeRepository.Geocode;
import kr.ac.myai.backend.repository.CitizenGeocodeRepository.GeocodeImport;
import org.springframework.context.annotation.Profile;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.io.IOException;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.DateTimeException;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;

/** citizen-geocode-v1 파일을 검증해 좌표 표 전체를 한 트랜잭션으로 교체한다. */
@Service
@Profile("local-geocode-import")
public class GeocodeImportService {
    static final int MAX_BYTES = 8 * 1024 * 1024;
    static final int MAX_ENTRIES = 20_000;
    private static final Set<String> ROOT = Set.of("schema_version", "provider", "entries");
    private static final Set<String> ENTRY = Set.of("location_text", "status", "latitude", "longitude", "region_code", "region_name",
            "matched_name", "matched_address", "query_kind", "geocoded_at");
    private static final Set<String> STATUSES = Set.of("matched", "unmatched", "outside", "ambiguous", "error");
    // 안성시 행정구역을 넉넉히 감싸는 범위. 이 밖의 좌표는 안성시 장소로 채택하지 않는다.
    private static final BigDecimal LAT_MIN = new BigDecimal("36.85"), LAT_MAX = new BigDecimal("37.25");
    private static final BigDecimal LNG_MIN = new BigDecimal("127.05"), LNG_MAX = new BigDecimal("127.65");
    private final CitizenGeocodeRepository repository;
    private final ObjectMapper strict = JsonMapper.builder().enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS).enable(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).build();

    public GeocodeImportService(CitizenGeocodeRepository repository) { this.repository = repository; }

    public record Result(String importId, int entries, int matched, boolean alreadyImported) { }

    @Transactional
    public Result importFile(Path file, String actor) {
        if (actor == null || actor.isBlank() || actor.length() > 128 || actor.chars().anyMatch(Character::isISOControl))
            throw new GeocodeImportException("GEOCODE_VALIDATION_ERROR", "myai.geocode.actor");
        byte[] bytes;
        try {
            if (Files.size(file) > MAX_BYTES) throw new GeocodeImportException("GEOCODE_VALIDATION_ERROR", "myai.geocode.file");
            bytes = Files.readAllBytes(file);
        } catch (IOException failure) { throw new GeocodeImportException("GEOCODE_VALIDATION_ERROR", "myai.geocode.file"); }
        var parsed = parse(bytes);
        String sha = ReviewedImportReader.sha256(bytes);
        // 동시에 들여오면 한쪽이 끝날 때까지 기다리게 하고, 지금 좌표가 어느 가져오기 것인지는 표의 행으로 판단한다.
        repository.lockImports();
        var latest = repository.currentImport();
        // 같은 파일을 다시 넣으면 표를 바꾸지 않고 기존 결과를 돌려준다.
        if (latest.isPresent() && latest.get().inputSha256().equals(sha))
            return new Result(latest.get().importId(), latest.get().entryCount(), latest.get().matchedCount(), true);
        int matched = (int) parsed.entries().stream().filter(e -> e.status().equals("matched")).count();
        var header = new GeocodeImport(UUID.randomUUID().toString(), sha, parsed.provider(), actor, parsed.entries().size(), matched, Instant.now());
        repository.replace(header, parsed.entries());
        return new Result(header.importId(), header.entryCount(), matched, false);
    }

    record Parsed(String provider, List<Geocode> entries) { }

    Parsed parse(byte[] bytes) {
        JsonNode root;
        try { root = strict.readTree(new String(bytes, StandardCharsets.UTF_8)); }
        catch (IOException failure) { throw invalid("$"); }
        keys(root, ROOT, "$");
        if (!"citizen-geocode-v1".equals(root.path("schema_version").textValue())) throw invalid("$.schema_version");
        String provider = text(root.get("provider"), 64, "$.provider", false);
        JsonNode entries = root.get("entries");
        if (!entries.isArray() || entries.size() > MAX_ENTRIES) throw invalid("$.entries");
        var seen = new HashSet<String>();
        var result = new ArrayList<Geocode>();
        for (int i = 0; i < entries.size(); i++) {
            String path = "$.entries[" + i + "]";
            JsonNode entry = entries.get(i);
            keys(entry, ENTRY, path);
            String location = text(entry.get("location_text"), 2000, path + ".location_text", false);
            String status = text(entry.get("status"), 16, path + ".status", false);
            if (!STATUSES.contains(status)) throw invalid(path + ".status");
            String sha = ReviewedImportReader.sha256(location.getBytes(StandardCharsets.UTF_8));
            if (!seen.add(sha)) throw invalid(path + ".location_text");
            boolean matched = status.equals("matched");
            BigDecimal latitude = coordinate(entry.get("latitude"), LAT_MIN, LAT_MAX, matched, path + ".latitude");
            BigDecimal longitude = coordinate(entry.get("longitude"), LNG_MIN, LNG_MAX, matched, path + ".longitude");
            String code = text(entry.get("region_code"), 10, path + ".region_code", !matched);
            if (!matched && code != null) throw invalid(path + ".region_code");
            String region = text(entry.get("region_name"), 64, path + ".region_name", !matched);
            // 안성시 15개 읍면동(행정동)만 받는다. 다른 시군 좌표에 안성 코드를 붙인 항목을 막는다.
            if (!matched && region != null) throw invalid(path + ".region_name");
            // 이름과 코드는 안성시 행정동 대응표의 짝이어야 한다(없는 코드·다른 동 코드를 막는다).
            if (matched && !code.equals(CitizenNoticeService.DISTRICT_CODES.get(region))) throw invalid(path + ".region_code");
            String query = text(entry.get("query_kind"), 16, path + ".query_kind", !matched);
            if (matched && !(query.equals("address") || query.equals("keyword")) || !matched && query != null) throw invalid(path + ".query_kind");
            Instant at;
            try { at = Instant.parse(text(entry.get("geocoded_at"), 40, path + ".geocoded_at", false)); }
            catch (DateTimeException failure) { throw invalid(path + ".geocoded_at"); }
            result.add(new Geocode(sha, location, status, latitude, longitude, code, region,
                    text(entry.get("matched_name"), 255, path + ".matched_name", true),
                    text(entry.get("matched_address"), 255, path + ".matched_address", true), query, at));
        }
        return new Parsed(provider, result);
    }

    private static void keys(JsonNode node, Set<String> expected, String path) {
        if (node == null || !node.isObject() || node.size() != expected.size()) throw invalid(path);
        for (var entry : node.properties()) if (!expected.contains(entry.getKey())) throw invalid(path);
    }

    private static String text(JsonNode node, int max, String path, boolean nullable) {
        if (node == null || node.isNull()) { if (nullable) return null; throw invalid(path); }
        if (!node.isTextual() || node.textValue().isBlank() || node.textValue().length() > max
                || node.textValue().chars().anyMatch(c -> Character.isISOControl(c) && c != '\n')) throw invalid(path);
        return node.textValue();
    }

    private static BigDecimal coordinate(JsonNode node, BigDecimal min, BigDecimal max, boolean required, String path) {
        if (!required) { if (node != null && node.isNull()) return null; throw invalid(path); }
        if (node == null || !node.isNumber()) throw invalid(path);
        BigDecimal value = node.decimalValue();
        if (value.compareTo(min) < 0 || value.compareTo(max) > 0 || value.scale() > 7) throw invalid(path);
        return value;
    }

    private static GeocodeImportException invalid(String field) { return new GeocodeImportException("GEOCODE_VALIDATION_ERROR", field); }
}
