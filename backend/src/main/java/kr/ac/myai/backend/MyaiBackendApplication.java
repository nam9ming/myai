package kr.ac.myai.backend;

import com.fasterxml.jackson.databind.ObjectMapper;
import kr.ac.myai.backend.config.LocalApiStartupGuard;
import kr.ac.myai.backend.config.LocalExportStartupGuard;
import kr.ac.myai.backend.config.LocalExtractionStartupGuard;
import kr.ac.myai.backend.config.LocalImportStartupGuard;
import kr.ac.myai.backend.config.LocalSourceReviewStartupGuard;
import kr.ac.myai.backend.config.LocalGeocodeImportStartupGuard;
import kr.ac.myai.backend.config.LocalReviewReportStartupGuard;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.event.ApplicationEnvironmentPreparedEvent;
import org.springframework.context.ApplicationListener;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.core.env.ConfigurableEnvironment;

import java.sql.SQLException;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicReference;

@SpringBootApplication
public class MyaiBackendApplication {
    public static void main(String[] args) {
        ConfigurableApplicationContext context;
        var environment = new AtomicReference<ConfigurableEnvironment>();
        var application = new SpringApplication(MyaiBackendApplication.class);
        var localApi = new LocalApiStartupGuard();
        application.addInitializers(localApi);
        application.addListeners((ApplicationListener<ApplicationEnvironmentPreparedEvent>) event -> {
            environment.set(event.getEnvironment());
            try { localApi.validateEnvironment(event.getEnvironment()); }
            catch (LocalApiStartupGuard.ModeException ex) {
                fail("LOCAL_API_VALIDATION_ERROR", ex.getMessage(), ex.field(), false, 2);
            }
        });
        try { context = application.run(args); }
        catch (LocalApiStartupGuard.ModeException ex) {
            fail("LOCAL_API_VALIDATION_ERROR", ex.getMessage(), ex.field(), false, 2); return;
        }
        catch (LocalReviewReportStartupGuard.ModeException ex) {
            fail("REPORT_VALIDATION_ERROR", ex.getMessage(), ex.field(), false, 2); return;
        }
        catch (LocalGeocodeImportStartupGuard.ModeException ex) {
            fail("GEOCODE_VALIDATION_ERROR", ex.getMessage(), ex.field(), false, 2); return;
        }
        catch (LocalSourceReviewStartupGuard.ModeException ex) {
            fail("SOURCE_REVIEW_VALIDATION_ERROR", ex.getMessage(), ex.field(), false, 2); return;
        }
        catch (LocalImportStartupGuard.ModeException ex) {
            fail("IMPORT_VALIDATION_ERROR", ex.getMessage(), ex.field(), false, 2); return;
        }
        catch (LocalExportStartupGuard.WebModeException ex) {
            fail("EXPORT_VALIDATION_ERROR", ex.getMessage(), "spring.main.web-application-type", false, 2); return;
        }
        catch (LocalExtractionStartupGuard.ModeException ex) {
            fail("EXTRACTION_VALIDATION_ERROR", ex.getMessage(), ex.field(), false, 2); return;
        }
        catch (RuntimeException ex) {
            if (environment.get() == null || !environment.get().matchesProfiles("local-import", "local-extraction", "local-source-review", "local-review-report", "local-api", "local-geocode-import")) throw ex;
            boolean importing = environment.get().matchesProfiles("local-import");
            boolean sourceReview = environment.get().matchesProfiles("local-source-review");
            boolean report = environment.get().matchesProfiles("local-review-report");
            boolean local = environment.get().matchesProfiles("local-api");
            boolean geocode = environment.get().matchesProfiles("local-geocode-import");
            boolean database = false, retryable = false;
            for (Throwable cause = ex; cause != null; cause = cause.getCause()) {
                if (cause instanceof SQLException sql) {
                    boolean connection = sql.getSQLState() != null && sql.getSQLState().startsWith("08");
                    database |= connection || sql.getErrorCode() == 1044 || sql.getErrorCode() == 1045 || sql.getErrorCode() == 1049;
                    retryable |= connection;
                }
            }
            String prefix = local ? "LOCAL_API_" : geocode ? "GEOCODE_" : report ? "REPORT_" : sourceReview ? "SOURCE_REVIEW_" : importing ? "IMPORT_" : "EXTRACTION_";
            fail(prefix + (database ? "DATABASE_UNAVAILABLE" : "INTERNAL_ERROR"),
                    local ? "로컬 관리 API를 시작하지 못했습니다. DB·실행 설정을 확인해 주세요."
                            : geocode ? "좌표 가져오기 명령을 시작하지 못했습니다. DB·실행 설정을 확인해 주세요."
                            : report ? "검토 보고서를 시작하지 못했습니다. DB·실행 설정을 확인해 주세요."
                            : sourceReview ? "원문 검토 명령을 시작하지 못했습니다. DB·실행 설정을 확인해 주세요."
                            : importing ? "import 명령을 시작하지 못했습니다. DB·실행 설정을 확인해 주세요."
                            : "AI 실행 기록 명령을 시작하지 못했습니다. DB·실행 설정을 확인해 주세요.", null, retryable, database ? 4 : 1);
            return;
        }
        if (context.getEnvironment().matchesProfiles("local-import", "local-publication", "local-export", "local-extraction", "local-source-review", "local-review-report", "local-geocode-import")) {
            System.exit(SpringApplication.exit(context));
        }
    }

    private static void fail(String code, String message, String field, boolean retryable, int exitCode) {
        var output = new ObjectMapper().createObjectNode().put("request_id", UUID.randomUUID().toString());
        var error = output.putObject("error").put("code", code).put("message", message).put("retryable", retryable);
        var fields = error.putArray("field_errors");
        if (field != null) fields.addObject().put("field", field).put("message", message);
        System.out.println(output); System.exit(exitCode);
    }
}
