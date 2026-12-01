package kr.ac.myai.backend;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;
import kr.ac.myai.backend.geocode.GeocodeImportException;
import kr.ac.myai.backend.geocode.GeocodeImportService;
import kr.ac.myai.backend.repository.CitizenGeocodeRepository;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.function.Consumer;

import static org.assertj.core.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class GeocodeImportServiceTest {
    @TempDir Path root;
    final ObjectMapper mapper = new ObjectMapper();
    final CitizenGeocodeRepository repository = mock(CitizenGeocodeRepository.class);
    final GeocodeImportService service = new GeocodeImportService(repository);

    ObjectNode file() {
        var root = mapper.createObjectNode().put("schema_version", "citizen-geocode-v1").put("provider", "kakao-local");
        var entries = root.putArray("entries");
        entries.addObject().put("location_text", "안성맞춤아트홀").put("status", "matched").put("latitude", 37.0049).put("longitude", 127.2632)
                .put("region_code", "4155051000").put("region_name", "안성1동").put("matched_name", "안성맞춤아트홀")
                .put("matched_address", "경기 안성시 당왕동 1").put("query_kind", "keyword").put("geocoded_at", "2026-12-02T00:00:00Z");
        entries.addObject().put("location_text", "각 읍면동 행정복지센터").put("status", "ambiguous").putNull("latitude").putNull("longitude")
                .putNull("region_code").putNull("region_name").putNull("matched_name").putNull("matched_address").putNull("query_kind")
                .put("geocoded_at", "2026-12-02T00:00:00Z");
        return root;
    }

    Path write(ObjectNode value) throws Exception { return Files.writeString(root.resolve(System.nanoTime() + ".json"), value.toString()); }

    @Test
    @SuppressWarnings("unchecked")
    void replacesTheWholeTableOnceAndReturnsTheSameImportForTheSameFile() throws Exception {
        when(repository.currentImport()).thenReturn(Optional.empty());
        Path path = write(file());
        var result = service.importFile(path, "tester");
        assertThat(result.entries()).isEqualTo(2);
        assertThat(result.matched()).isEqualTo(1);
        assertThat(result.alreadyImported()).isFalse();
        var captor = org.mockito.ArgumentCaptor.forClass(List.class);
        verify(repository).replace(any(), captor.capture());
        var stored = (List<CitizenGeocodeRepository.Geocode>) captor.getValue();
        assertThat(stored.get(0).regionName()).isEqualTo("안성1동");
        assertThat(stored.get(1).latitude()).isNull();
        // 같은 파일 내용이면 표를 다시 바꾸지 않는다.
        var sha = kr.ac.myai.backend.importing.ReviewedImportReader.sha256(Files.readAllBytes(path));
        when(repository.currentImport()).thenReturn(Optional.of(new CitizenGeocodeRepository.GeocodeImport(result.importId(), sha,
                "kakao-local", "tester", 2, 1, Instant.now())));
        assertThat(service.importFile(path, "tester").alreadyImported()).isTrue();
        verify(repository, times(1)).replace(any(), any());
    }

    @Test
    void rejectsUnsafeOrInventedCoordinates() throws Exception {
        when(repository.currentImport()).thenReturn(Optional.empty());
        List<Consumer<ObjectNode>> broken = List.of(
                f -> f.put("extra", 1),
                f -> f.put("schema_version", "other"),
                f -> ((ObjectNode) f.path("entries").get(0)).put("latitude", 35.1),            // 안성시 밖
                f -> ((ObjectNode) f.path("entries").get(0)).put("region_code", "1111010100"),  // 다른 시군구
                f -> ((ObjectNode) f.path("entries").get(0)).put("region_name", "평택시"),         // 안성 읍면동이 아님
                f -> ((ObjectNode) f.path("entries").get(0)).put("region_code", "4155025000"),  // 안성1동에 공도읍 코드
                f -> ((ObjectNode) f.path("entries").get(0)).put("region_code", "4155099000"),  // 없는 안성 코드
                f -> ((ObjectNode) f.path("entries").get(0)).putNull("region_name"),
                f -> ((ObjectNode) f.path("entries").get(1)).put("latitude", 37.0),            // 못 찾은 장소에 좌표
                f -> ((ObjectNode) f.path("entries").get(1)).put("location_text", "안성맞춤아트홀"), // 중복 원문
                f -> ((ObjectNode) f.path("entries").get(0)).put("status", "guessed"),
                f -> ((ObjectNode) f.path("entries").get(0)).put("geocoded_at", "어제"));
        for (var edit : broken) {
            var value = file();
            edit.accept(value);
            Path path = write(value);
            assertThatThrownBy(() -> service.importFile(path, "tester")).isInstanceOf(GeocodeImportException.class);
        }
        assertThatThrownBy(() -> service.importFile(write(file()), " ")).isInstanceOf(GeocodeImportException.class);
        verify(repository, never()).replace(any(), any());
    }
}
