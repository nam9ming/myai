package kr.ac.myai.backend.repository;

import org.springframework.context.annotation.Profile;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.MapSqlParameterSource;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;

/** 장소 원문 → 좌표·읍면동(파생 자료). 공개 조회는 읽기만, local-geocode-import만 표 전체를 교체한다. */
@Repository
@Profile("!fixture")
public class CitizenGeocodeRepository {
    private final JdbcTemplate jdbc;

    public CitizenGeocodeRepository(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    public record Geocode(String locationSha256, String locationText, String status, BigDecimal latitude, BigDecimal longitude,
                          String regionCode, String regionName, String matchedName, String matchedAddress, String queryKind,
                          Instant geocodedAt) { }

    public record GeocodeImport(String importId, String inputSha256, String provider, String actor, int entryCount,
                                int matchedCount, Instant importedAt) { }

    /** 지금 좌표 표를 채운 가져오기(행이 가리키는 import_id). 표가 비었으면 가장 최근 가져오기. */
    public Optional<GeocodeImport> currentImport() {
        var current = jdbc.query("""
                SELECT i.import_id, i.input_sha256, i.provider, i.actor, i.entry_count, i.matched_count, i.imported_at
                FROM citizen_geocode_imports i
                WHERE i.import_id = (SELECT g.import_id FROM citizen_location_geocodes g LIMIT 1)
                """, (row, i) -> new GeocodeImport(row.getString(1), row.getString(2), row.getString(3), row.getString(4),
                row.getInt(5), row.getInt(6), row.getTimestamp(7).toInstant())).stream().findFirst();
        return current.isPresent() ? current : latestImport();
    }

    /** 가져오기 기록을 잠가 동시 가져오기를 한 줄로 세운다(트랜잭션 안에서 호출). */
    public void lockImports() {
        jdbc.query("SELECT import_id FROM citizen_geocode_imports FOR UPDATE", (row, i) -> row.getString(1));
    }

    public Optional<GeocodeImport> latestImport() {
        // 표 전체를 교체하므로 남아 있는 좌표가 가리키는 가져오기가 현재 것이다. 좌표가 0건이면 마지막 가져오기를 쓴다.
        return jdbc.query("""
                SELECT import_id, input_sha256, provider, actor, entry_count, matched_count, imported_at
                FROM citizen_geocode_imports ORDER BY imported_at DESC, import_id DESC LIMIT 1
                """, (row, i) -> new GeocodeImport(row.getString(1), row.getString(2), row.getString(3), row.getString(4),
                row.getInt(5), row.getInt(6), row.getTimestamp(7).toInstant())).stream().findFirst();
    }

    public Map<String, Geocode> find(Collection<String> locationSha256s) {
        var result = new HashMap<String, Geocode>();
        if (locationSha256s.isEmpty()) return result;
        var named = new NamedParameterJdbcTemplate(jdbc);
        // IN 목록이 너무 길어지지 않게 나눠 읽는다.
        var keys = List.copyOf(locationSha256s);
        for (int from = 0; from < keys.size(); from += 500) {
            var chunk = keys.subList(from, Math.min(keys.size(), from + 500));
            named.query("""
                    SELECT location_sha256, location_text, status, latitude, longitude, region_code, region_name,
                           matched_name, matched_address, query_kind, geocoded_at
                    FROM citizen_location_geocodes WHERE location_sha256 IN (:keys)
                    """, new MapSqlParameterSource("keys", chunk), (java.sql.ResultSet row) -> {
                var geocode = new Geocode(row.getString(1), row.getString(2), row.getString(3), row.getBigDecimal(4),
                        row.getBigDecimal(5), row.getString(6), row.getString(7), row.getString(8), row.getString(9),
                        row.getString(10), row.getTimestamp(11).toInstant());
                result.put(geocode.locationSha256(), geocode);
            });
        }
        return result;
    }

    /** 호출하는 쪽 트랜잭션 안에서 표 전체를 교체한다. */
    public void replace(GeocodeImport header, List<Geocode> entries) {
        jdbc.update("""
                INSERT INTO citizen_geocode_imports (import_id, input_sha256, provider, actor, entry_count, matched_count, imported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """, header.importId(), header.inputSha256(), header.provider(), header.actor(), header.entryCount(),
                header.matchedCount(), Timestamp.from(header.importedAt()));
        jdbc.update("DELETE FROM citizen_location_geocodes");
        jdbc.batchUpdate("""
                INSERT INTO citizen_location_geocodes (location_sha256, location_text, status, latitude, longitude, region_code,
                    region_name, matched_name, matched_address, query_kind, geocoded_at, import_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, entries, 500, (statement, entry) -> {
            statement.setString(1, entry.locationSha256());
            statement.setString(2, entry.locationText());
            statement.setString(3, entry.status());
            statement.setBigDecimal(4, entry.latitude());
            statement.setBigDecimal(5, entry.longitude());
            statement.setString(6, entry.regionCode());
            statement.setString(7, entry.regionName());
            statement.setString(8, entry.matchedName());
            statement.setString(9, entry.matchedAddress());
            statement.setString(10, entry.queryKind());
            statement.setTimestamp(11, Timestamp.from(entry.geocodedAt()));
            statement.setString(12, header.importId());
        });
    }
}
