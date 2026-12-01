-- 시민 공지의 장소 원문을 좌표·읍면동으로 바꾼 결과(파생 자료). 공개본·revision은 바꾸지 않는다.
-- local-geocode-import 한 번이 표 전체를 한 트랜잭션으로 교체하므로, 공개 조회는 한 가져오기의 결과만 본다.
CREATE TABLE citizen_geocode_imports (
    import_id CHAR(36) NOT NULL PRIMARY KEY,
    input_sha256 CHAR(64) NOT NULL,
    provider VARCHAR(64) NOT NULL,
    actor VARCHAR(128) NOT NULL,
    entry_count INT NOT NULL,
    matched_count INT NOT NULL,
    imported_at DATETIME(6) NOT NULL,
    CONSTRAINT ck_geocode_import_counts CHECK (entry_count >= 0 AND matched_count >= 0 AND matched_count <= entry_count)
);

CREATE TABLE citizen_location_geocodes (
    location_sha256 CHAR(64) NOT NULL PRIMARY KEY,
    location_text TEXT NOT NULL,
    status VARCHAR(16) NOT NULL,
    latitude DECIMAL(10, 7) NULL,
    longitude DECIMAL(10, 7) NULL,
    region_code CHAR(10) NULL,
    region_name VARCHAR(64) NULL,
    matched_name VARCHAR(255) NULL,
    matched_address VARCHAR(255) NULL,
    query_kind VARCHAR(16) NULL,
    geocoded_at DATETIME(6) NOT NULL,
    import_id CHAR(36) NOT NULL,
    CONSTRAINT fk_geocode_import FOREIGN KEY (import_id) REFERENCES citizen_geocode_imports (import_id),
    CONSTRAINT ck_geocode_status CHECK (status IN ('matched', 'unmatched', 'outside', 'ambiguous', 'error')),
    -- 채택한 좌표만 위치·읍면동을 가진다. 못 찾은 장소에 임의 중심점을 넣지 않는다.
    CONSTRAINT ck_geocode_matched CHECK (
        (status = 'matched' AND latitude IS NOT NULL AND longitude IS NOT NULL AND region_code IS NOT NULL
            AND region_name IS NOT NULL AND query_kind IS NOT NULL)
        OR (status <> 'matched' AND latitude IS NULL AND longitude IS NULL AND region_code IS NULL
            AND region_name IS NULL AND query_kind IS NULL)),
    CONSTRAINT ck_geocode_query CHECK (query_kind IS NULL OR query_kind IN ('address', 'keyword'))
);

-- 반입을 한 줄로 세우는 고정 행. 빈 표의 간격 잠금 대신 이 행을 잠그고, 지금 좌표를 만든 반입 ID를 기록한다.
CREATE TABLE citizen_geocode_state (
    state_key TINYINT NOT NULL PRIMARY KEY,
    current_import_id CHAR(36) NULL,
    CONSTRAINT ck_geocode_state_key CHECK (state_key = 1),
    CONSTRAINT fk_geocode_state_import FOREIGN KEY (current_import_id) REFERENCES citizen_geocode_imports (import_id)
);
INSERT INTO citizen_geocode_state (state_key, current_import_id) VALUES (1, NULL);

