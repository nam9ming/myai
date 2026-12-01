package kr.ac.myai.backend.geocode;

public class GeocodeImportException extends RuntimeException {
    private final String code;
    private final String field;

    public GeocodeImportException(String code, String field) {
        super("좌표 파일을 확인해 주세요: " + field);
        this.code = code; this.field = field;
    }

    public String code() { return code; }
    public String field() { return field; }
}
