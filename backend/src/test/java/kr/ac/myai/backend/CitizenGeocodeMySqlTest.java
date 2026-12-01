package kr.ac.myai.backend;

import kr.ac.myai.backend.importing.ReviewedImportReader;
import kr.ac.myai.backend.repository.CitizenGeocodeRepository;
import kr.ac.myai.backend.repository.CitizenGeocodeRepository.Geocode;
import kr.ac.myai.backend.repository.CitizenGeocodeRepository.GeocodeImport;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermissions;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import static org.assertj.core.api.Assertions.*;

@EnabledIfEnvironmentVariable(named = "MYAI_MYSQL_TESTS", matches = "true")
class CitizenGeocodeMySqlTest {
    @TempDir Path root;

    static Geocode entry(String text, String status) {
        boolean matched = status.equals("matched");
        return new Geocode(ReviewedImportReader.sha256(text.getBytes(StandardCharsets.UTF_8)), text, status,
                matched ? new BigDecimal("37.0049000") : null, matched ? new BigDecimal("127.2632000") : null,
                matched ? "4155051000" : null, matched ? "안성1동" : null, matched ? "안성맞춤아트홀" : null, null,
                matched ? "keyword" : null, Instant.parse("2026-12-02T00:00:00Z"));
    }

    static GeocodeImport header(int entries, int matched) {
        return new GeocodeImport(UUID.randomUUID().toString(), "a".repeat(64), "kakao-local", "tester", entries, matched, Instant.now());
    }

    @Test
    void replacesTheWholeTableAndRejectsPointsForUnmatchedPlaces() throws Exception {
        Files.setPosixFilePermissions(root, PosixFilePermissions.fromString("rwx------"));
        try (var database = RecoveryDatabase.start(root.toRealPath())) {
            Flyway.configure().dataSource(database.url(), database.username(), database.password()).load().migrate();
            var jdbc = database.jdbc();
            var repository = new CitizenGeocodeRepository(jdbc);
            var first = header(2, 1);
            repository.replace(first, List.of(entry("안성맞춤아트홀", "matched"), entry("온라인", "unmatched")));
            var second = header(1, 1);
            repository.replace(second, List.of(entry("안성맞춤아트홀", "matched")));
            // 두 번째 가져오기가 표 전체를 바꾼다. 앞 가져오기의 행은 남지 않는다.
            assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM citizen_location_geocodes", Long.class)).isEqualTo(1);
            var keys = List.of(entry("안성맞춤아트홀", "matched").locationSha256(), entry("온라인", "x").locationSha256());
            // 이전 반입 ID로는 아무 행도 읽히지 않는다(반입 정보와 좌표가 섞이지 않는다).
            assertThat(repository.find(first.importId(), keys)).isEmpty();
            var found = repository.find(second.importId(), keys);
            assertThat(found).hasSize(1);
            assertThat(found.values().iterator().next().regionName()).isEqualTo("안성1동");
            assertThat(repository.currentImport().orElseThrow().importId()).isEqualTo(second.importId());
            assertThat(repository.currentImport().orElseThrow().importId()).isEqualTo(second.importId());
            // 채택하지 않은 장소에 좌표를 넣으면 DB 제약이 막고, 트랜잭션 안의 교체는 통째로 되돌아가 이전 좌표가 남는다.
            var bad = new Geocode("b".repeat(64), "가짜", "unmatched", new BigDecimal("37"), new BigDecimal("127.2"), null, null, null, null, null, Instant.now());
            var transactions = new org.springframework.transaction.support.TransactionTemplate(
                    new org.springframework.jdbc.datasource.DataSourceTransactionManager(jdbc.getDataSource()));
            assertThatThrownBy(() -> transactions.executeWithoutResult(status -> {
                repository.lockImports();
                repository.replace(header(1, 0), List.of(bad));
            })).hasMessageContaining("ck_geocode_matched");
            assertThat(jdbc.queryForObject("SELECT COUNT(*) FROM citizen_location_geocodes", Long.class)).isEqualTo(1);
            assertThat(repository.currentImport().orElseThrow().importId()).isEqualTo(second.importId());
            // 공개 조회(places)와 같은 읽기 트랜잭션(REPEATABLE READ) 도중 다른 트랜잭션이 표를 교체해 커밋해도,
            // 조회는 첫 읽기 시점의 반입 정보와 좌표를 그대로 본다(미해결로 바뀌거나 섞이지 않는다).
            var manager = new org.springframework.jdbc.datasource.DataSourceTransactionManager(jdbc.getDataSource());
            var reading = new org.springframework.transaction.support.TransactionTemplate(manager);
            reading.setReadOnly(true);
            reading.setIsolationLevel(org.springframework.transaction.TransactionDefinition.ISOLATION_REPEATABLE_READ);
            var replacing = new org.springframework.transaction.support.TransactionTemplate(manager);
            replacing.setPropagationBehavior(org.springframework.transaction.TransactionDefinition.PROPAGATION_REQUIRES_NEW);
            var third = header(1, 0);
            reading.executeWithoutResult(status -> {
                var current = repository.currentImport().orElseThrow();
                replacing.executeWithoutResult(inner -> {
                    repository.lockImports();
                    repository.replace(third, List.of(entry("온라인", "unmatched")));
                });
                assertThat(current.importId()).isEqualTo(second.importId());
                assertThat(repository.find(current.importId(), keys)).hasSize(1);
                assertThat(repository.currentImport().orElseThrow().importId()).isEqualTo(second.importId());
            });
            // 교체는 커밋됐으므로 새 읽기는 새 반입을 본다.
            assertThat(repository.currentImport().orElseThrow().importId()).isEqualTo(third.importId());
            assertThat(repository.find(second.importId(), keys)).isEmpty();
        }
    }
}
