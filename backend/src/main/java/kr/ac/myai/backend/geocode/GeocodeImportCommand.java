package kr.ac.myai.backend.geocode;

import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.ExitCodeGenerator;
import org.springframework.context.annotation.Profile;
import org.springframework.core.env.Environment;
import org.springframework.dao.DataAccessException;
import org.springframework.stereotype.Component;

import java.nio.file.Path;
import java.util.UUID;

/** 좌표 파일을 한 번 들여오고 종료한다. stdout은 결과 JSON 한 건(성공0, 입력 오류2, DB 미준비4, 내부 오류1). */
@Component
@Profile("local-geocode-import")
public class GeocodeImportCommand implements ApplicationRunner, ExitCodeGenerator {
    private final GeocodeImportService service;
    private final Environment environment;
    private final ObjectMapper mapper;
    private int exitCode;

    public GeocodeImportCommand(GeocodeImportService service, Environment environment, ObjectMapper mapper) {
        this.service = service; this.environment = environment; this.mapper = mapper;
    }

    @Override
    public void run(ApplicationArguments args) {
        try {
            String file = environment.getProperty("myai.geocode.file");
            if (file == null || file.isBlank()) throw new GeocodeImportException("GEOCODE_VALIDATION_ERROR", "myai.geocode.file");
            var result = service.importFile(Path.of(file), environment.getProperty("myai.geocode.actor"));
            var output = mapper.createObjectNode().put("status", "succeeded");
            output.putObject("result").put("import_id", result.importId()).put("entries", result.entries())
                    .put("matched", result.matched()).put("already_imported", result.alreadyImported());
            System.out.println(output);
        } catch (GeocodeImportException ex) {
            exitCode = 2;
            error(ex.code(), "좌표 파일·담당자 설정을 확인해 주세요.", ex.field(), false);
        } catch (DataAccessException ex) {
            exitCode = 4;
            error("GEOCODE_DATABASE_UNAVAILABLE", "좌표를 저장하지 못했습니다. DB 연결을 확인해 주세요.", null, true);
        } catch (Exception ex) {
            exitCode = 1;
            error("GEOCODE_INTERNAL_ERROR", "좌표를 저장하지 못했습니다. 실행 환경을 확인해 주세요.", null, false);
        }
    }

    private void error(String code, String message, String field, boolean retryable) {
        var output = mapper.createObjectNode().put("request_id", UUID.randomUUID().toString());
        var error = output.putObject("error").put("code", code).put("message", message).put("retryable", retryable);
        var fields = error.putArray("field_errors");
        if (field != null) fields.addObject().put("field", field).put("message", message);
        System.out.println(output);
    }

    @Override public int getExitCode() { return exitCode; }
}
