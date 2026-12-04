# 공지 첨부 판독기 (`processing.reading`)

공지 본문에 기간·장소·대상·비용·제출 방법이 없거나 "붙임 참조"일 때, 첨부 파일에서 **문단·표 칸을 위치와 함께** 꺼내는 앞 단계다. 값을 고르는 일(근거 연결·추출)은 이 결과를 받는 다음 단계가 맡는다. 첨부는 신뢰할 수 없는 파일로 다루며 원본 바이트는 읽기만 한다.

## 실행

저장소 루트에서 실행한다. Python 3.13 표준 라이브러리만 쓰며 설치할 패키지는 없다.

```sh
# 첨부 하나를 격리 하위 프로세스에서 판독해 JSON 출력 (종료 0: ok, 2: 그 밖의 상태, 1: 입력 오류)
TESSDATA_PREFIX=data/private/tessdata python3.13 -m processing.reading "data/private/…/붙임 1.pdf" > result.json
# 원래 첨부 이름을 따로 줄 때(확장자 대조용), 시간 상한을 바꿀 때
python3.13 -m processing.reading saved.bin --name "공고문.hwpx" --seconds 120

# 시험 (CI와 같은 명령). 대조 원본·수집 첨부 시험은 파일이 없으면 이유를 출력하고 건너뛴다.
python3.13 -m unittest discover -s processing/tests -p 'test_attachment_reading.py' -v
# 대조 원본 위치: MYAI_ATTACHMENT_REFERENCE_DIR > 저장소의 data/private > (worktree면) git 공용 디렉터리로 찾은
# 메인 체크아웃의 data/private/attachments-reference-20261204. 인수 확인 때는 경로를 명시하고 건너뛴 개수를 적는다.
MYAI_ATTACHMENT_REFERENCE_DIR=/절대경로/data/private/attachments-reference-20261204 \
TESSDATA_PREFIX=/절대경로/data/private/tessdata \
python3.13 -m unittest discover -s processing/tests -p 'test_attachment_reading.py' -v
```

코드에서는 `read_isolated(path, name=None, seconds=300)`(하위 프로세스)과 `read_attachment(path, name=None, seconds=300)`(현재 프로세스, 시험용)을 쓴다. 운영 경로는 `read_isolated`를 쓴다.

## 출력

```json
{
 "reader_version": "attachment-reader-v1",
 "file": {"name": "주민공고문(남풍저수지).hwpx", "bytes": 1313007, "sha256": "2578…6aaa"},
 "format": "hwpx", "status": "ok", "reason": null, "flags": [],
 "stats": {"sections": 1, "paragraph": 15, "table_cells": 11, "empty_table_cells": 2, "table_cell": 9},
 "form": {"likely_blank": false, "title": null, "empty_cell_ratio": 0.18, "blank_markers": 0},
 "blocks": [
  {"kind": "paragraph", "text": "4. 열람 및 의견서 제출 기간: 2026. 11. 28. ~ 2026. 12. 12. (14일간)",
   "location": {"section": 1, "paragraph": 18}, "numbering": "4.", "outline": ["4."]}
 ]
}
```

- `status`: `ok` 완전 판독, `partial` 일부만 읽음(블록 유지, 사유는 `reason`), `unsupported` 형식·환경 미지원, `encrypted` 암호·보호 문서, `failed` 손상·상한 초과로 블록 없음, `timeout` 시간 상한까지 블록 없음.
- `reason`(영문 코드): 상한 `text_limit`·`expansion_limit`·`entry_size_limit`·`block_limit`·`record_limit`·`xml_element_limit`·`output_limit`·`page_limit`·`timeout`, 형식 `xml_declaration`·`xml_encoding`·`xml_depth`·`xml_malformed`·`zip_malformed`·`zip_compression`·`ole_malformed`·`hwp_malformed`, 보호 `hwp_protected`·`hwpx_password`·`pdf_password`·`office_password`, 미지원 `hwp_version`·`<형식>_unsupported`(`hwp3`·`html`·`doc`·`unknown` 등)·`no_text`(읽었지만 글자가 없음)·`error_page`(첨부 대신 받은 짧은 오류·안내 평문), HWPML `hwpml_malformed`·`hwpml_no_section`, 평문 `text_encoding`, OCR `ocr_model_missing`·`ocr_failed`·`page_size_unknown`, 도구 `tool_unavailable`·`tool_output_limit`(도구 출력이 상한에서 잘림), ZIP 묶음 `entry_incomplete`(일부 항목 미판독)·`zip_nested`·`zip_executable`·`zip_no_documents`(읽을 문서가 없는 묶음, `unsupported`), 그 밖 `error:<예외 이름>`.
- `flags`(판독은 계속하고 표시만): `picture_text_unread`(그림 속 글자를 읽지 못한 그림이 있음: 모델 없음·WMF/EMF 등 형식·문서당 20장 초과·축소 불가. 양변 20mm 미만 장식 그림은 세지 않음), `qr_mentioned`(본문에 QR 언급. QR 그림은 해독하지 않으므로 신청 주소가 QR에만 있을 수 있어 사람 확인), `active_script`(한글 기본 빈 스크립트가 아닌 스크립트), `macro`, `embedded_executable`, `pdf_javascript`, `encrypted_permissions`(열람 암호 없는 PDF 권한 제한), `extension_mismatch`(첨부 이름 확장자와 실제 형식이 다름, 형식이 확정됐을 때만. 수집 첨부 실례 5건: `[붙임2] 주민의견 제출서.hwpx`가 실제 HWP5, 복지로 `.hwp` 조례·법률 3개가 실제 HWPML, 1개가 UTF-8 평문), `multi_column`(PDF 2단 쪽을 나눠 읽음). 판독기는 어떤 스크립트도 실행하지 않는다.
- `entries`: ZIP 묶음일 때 안의 항목별 `name`·`index`(묶음 안 순번)·`format`·`status`·`reason`·`flags`·`blocks`(블록 수). 그 밖에는 `null`.
- `file.sha256`: 상한(50,000,000바이트) 안의 파일을 판독할 때 읽은 바이트로 한 번만 계산한다. 상한을 넘거나 작업자가 결과 없이 끝나면 `null`이다(부모가 상한 밖에서 다시 읽지 않는다).
- `quoted: true`: 공고 항 안에 인용한 법령 영역의 블록. `「공직선거법」제60조(…)`처럼 「법령명」 뒤 조문으로 시작하는 짧은 줄(공백 제거 60자 이하, `…다.` 문장 아님)부터, 같은 형식의 다음 공고 항(직전 값+1, 시작 때 그 형식이 없었으면 1)이 20자 이하 제목으로 나오거나 서식·구역 경계를 만날 때까지다. 이 블록의 `numbering`은 인용 법령의 번호이고 `outline`은 인용을 시작한 공고 항으로 고정한다(공고 "제2항" 안의 법령 "제4호"가 공고 제4항으로 연결되지 않게).
- 블록 `kind`: `paragraph`(HWPX·HWP·HWPML·DOCX 문단), `table_cell`(표 칸 하나, 칸 안 문단은 줄바꿈으로 이음. 칸 안에서 번호로 시작하는 줄은 `line_numbering: [[줄 순번, 번호], …]`), `sheet_cell`(XLSX 셀), `line`(PDF 글자층·평문 한 줄), `ocr_line`(OCR 한 줄, `confidence` 0~100 포함), `picture`(HWPX·HWP 문서 안 그림 표시. 글자 없음, `binary`(BinData 이름)·`size_mm`(알면)).
- 위치 미상 그림: HWP·HWPX에서 본문 어디에도 잇지 못한 BinData 그림(그림으로 채운 도형 등, OLE 개체 제외)은 문서 끝에 `location: {"unplaced": true, "picture": N}`으로 내고 OCR한다. 번호 맥락(outline)·서식 구간은 물려받지 않는다.
- 블록 덧붙임: `page_break: true`(원본 문단에 쪽 나누기 표시. 조판으로 넘어가는 쪽은 알 수 없다), `attachment_list: true`(`붙임  1. …`부터 `끝.`까지의 첨부 목록 줄. 그 번호는 본문 항이 아니라 outline에 쌓지 않는다), `form: "서식 제목"`(서식 이름으로 끝나는 40자 이하 줄. 괄호·따옴표 밖 쉼표가 있는 제출 서류 나열 줄은 아님. 그 블록부터 다음 공고·서식 경계까지의 서식 구간. 근거가 아니라 빈 서식일 수 있다). PDF 줄은 첫 단어의 `x`·`y`(pt, `pdftotext -bbox` 좌표)를 싣고, 넓은 공백(3칸 이상)으로 토막이 붙은 줄은 `table_like: true`와 `cells: [[x, 토막], …]`(행·열 구조는 복원하지 않음), `- 3 -`·`3/10` 같은 쪽 번호 줄은 `page_furniture: true`를 단다.
- 결과 덧붙임: `unread_pages`(PDF에서 못 읽은 쪽: OCR 실패·모델 없음·크기 미상·시간 초과·100쪽 밖), `ocr_quality`(OCR한 쪽·그림마다 `source`·`lines`·`median_confidence`·`usable_lines`(신뢰도 80 이상·한글 4자 이상)·`evidence_ready`(중앙 75 이상이고 쓸 만한 줄 5개 이상: 근거 후보)·`nothing_usable`(쓸 만한 줄 0개: OCR로 얻은 것 없음)), `tools`(쓴 외부 도구 판: `pdftotext`·`tesseract`. PDF 줄 번호는 poppler 판에 묶인다). `stats.empty_table_cells`는 표가 있으면 0도 적는다.
- `location`은 모두 1부터 센다.

| 형식 | 위치 키 |
| --- | --- |
| HWPX·HWP·HWPML | `section`, `paragraph`(구역의 최상위 문단 순번, 빈 문단 포함). 표 칸은 거기에 `table`(문서 전체 표 순번)·`row`·`col`·`row_span`·`col_span`을 더한다. 머리말·꼬리말·각주·글상자는 `container`(`header`·`footer`·`footnote`·`endnote`·`shape`)·`container_index`(그 문단·칸 안 같은 종류 몇 번째)·`container_paragraph`를, 표 캡션은 `table`·`container: "caption"`·`container_paragraph`를 더한다. |
| PDF | `page`, `line`(그 쪽(단)의 빈 줄을 뺀 줄 순번). 2단 쪽은 `column`(1 왼쪽, 2 오른쪽)을 더한다 |
| OCR(스캔 쪽·그림) | `page`, `line`. 그림 파일은 `page: 1` |
| 평문 | `line`(빈 줄을 뺀 줄 순번) |
| DOCX | 문단 `paragraph`(본문 문단 순번), 표 칸 `after_paragraph`·`table`·`row`·`col`·`col_span` |
| XLSX | `sheet`(시트 이름), `cell`(예: `B3`). 숨은 시트는 `hidden: true` |
| ZIP 묶음 | 위 위치 앞에 `entry`(ZIP 안 항목 이름)·`entry_index`(묶음 안 순번, CP949로 다시 읽은 이름이 겹쳐도 위치가 겹치지 않게)를 붙인다 |

- `numbering`: 문단 앞머리의 원문 번호 그대로(`4.`, `가.`, `1)`, `가)`, `(1)`, `(가)`, `①`, `Ⅰ.`, 가지 번호 `1-1.`·`3-2`(두 자리까지, 뒤에 공백. 전화번호 `031-…`는 아님), 조례·법률 조문 제목 `제3조`·`제3조의2`). 조문은 `제3조(지원대상) …`처럼 괄호 제목 뒤가 공백·줄 끝일 때만 번호다(인용 `제3조에 따른`·`제33조(…)에 따른`은 아님). 날짜(`2026. 11. 28.`, `12. 17.(목)`, `9. 15. (화)`, `25. 08. 11`)는 번호가 아니다(`4. 1.5배`는 번호). PDF 글자층에서는 머리글 상자의 `5   채용일정`처럼 점 없는 번호도 받되, 넓은 공백으로 나눈 조각이 숫자와 제목 둘뿐일 때만 받는다(표 행 `22  17  5  밤, 잣` 제외). 오탐이 실제로 나온 `(가)` 형식(약칭 `(사)`)은 1이거나 같은 형식 직전 값의 1~3 뒤이거나 처음 나온 형식이면 3 이하일 때만, PDF 점 없는 번호(표의 연번과 섞임)는 처음은 1, 이후 정확히 1씩일 때만 번호다. 이어지지 않아 기각한 번호의 블록은 번호가 불확실한 독립 항목으로 보고 앞 항을 물려받지 않는다(`outline` 비움). OCR 줄은 신뢰도 60 미만이면 번호를 쓰지 않는다. 다른 형식까지 이어짐을 보면 앞 항이 표 상자·자동 번호에 있는 공고에서 뒤 항 번호가 줄줄이 빠져(받아 둔 문서에서 정상 항목 제목 25개 손실을 확인) 적용하지 않는다.
- `outline`: 그 블록을 감싼 번호들(예: `["5", "가."]`). 같은 형식의 번호가 다시 나오면 그 아래 단계를 닫는다. 표 칸·머리말·글상자는 자기 번호로 바꾸지 않고 표가 놓인 문단의 `outline`을 따른다. 공고문의 "제4항"은 `outline[0] == "4."` 또는 `numbering == "4."`로 찾는다.
- `outline` 초기화(근거 위치 오연결 방지): 파일마다 새로 시작하고, HWP·HWPX는 구역이 바뀔 때, 모든 형식에서 서식·별지가 새로 시작하는 블록에서 비운다. 서식 시작은 번호·글머리(`·`·`□`·`※` 등)가 없는 본문 블록(또는 표의 1행 1열 칸)의 첫 줄이 서식 이름(`신청서·원서·이력서·동의서·서약서·확인서·계획서·소개서·서식·양식`, 공백 제거 40자 이하)으로 끝나거나, `[별지…]`·`<서식…>`·`【붙임…】`·`[별표 1]`·`[첨부서류 3]`·`별첨 4`·`붙임1`처럼 시작하거나, `안성시 공고 제2026-3166호` 같은 새 공고문 머리(40자 이하, `…호`로 끝남)인 경우다. 본문 속 `붙임 참조`나 다른 공고 번호를 인용한 문장은 경계가 아니다. PDF 줄은 넓은 공백으로 여러 칸이 섞인 표 행(`운영 전문성   15   사업계획서`)을 제외한다. 받아 둔 문서 102개에서 이 규칙으로 초기화된 블록은 모두 서식·별지·붙임 제목, 공고문 머리, 공고 끝의 붙임 목록이었다.
- `auto_number: true`: 한글 문단 머리(번호·개요)나 Word 목록이 번호를 자동으로 매겨 본문 글자에 번호가 없다는 표시. 자동 번호 값은 다시 만들지 않으며, 그 문단에서 `outline`을 비워 뒤 블록이 앞 글자 번호를 물려받지 않게 한다.
- `raw`: XLSX 날짜·시각 서식 셀을 바꿨을 때의 원래 일련번호. 서식 종류를 지켜 날짜 서식은 `2026-12-17`, 시각 서식(내장 18~21·45·47, h·s만 든 사용자 서식)은 `19:00`, 일시 서식(내장 22, 날짜와 시각이 함께 든 사용자 서식)은 `2026-12-17T19:00`으로 낸다. 일련번호 1 미만은 시각만 낸다. 날짜는 내장 14~17·27~36·50~58(한국어 로캘 포함)이고, `[h]`·`[m]`·`[s]` 경과 시간(내장 46)은 바꾸지 않는다.
- 텍스트는 앞뒤 공백만 자른다. 칸 안 띄어쓰기(`응  시  원  서`)는 원문대로 두므로 근거 대조는 공백을 정규화해서 한다.

### 빈 서식 표시 (`form`)

참가신청서·응시원서 같은 빈 서식은 근거로 쓸 값이 거의 없지만 작성요령·동의 문구는 쓸 수 있어 판독은 그대로 하고 표시만 붙인다. `likely_blank`는 앞쪽 15블록의 앞 3줄 중 번호·글머리로 시작하지 않는 줄(공백 제거, 40자 이하)이 `신청서·원서·이력서·동의서·서약서·확인서·계획서·소개서·서식·양식`으로 끝나고, 빈 표 칸 비율이 0.2 이상이거나 기입 표시(`서명`·`(인)`·`년  월  일`·`2026.  .  .`·`귀하`)가 2개 이상일 때 참이다. 대조 원본에서 참가신청서(0.22, 7개)·응시원서 HWP(0.41, 70개)는 참, 공고문 3개는 거짓이었다. 서식 이름으로 끝나는 제목이 없는 서식은 놓친다.

## 형식별 지원

| 형식 | 지원 | 범위·한계 |
| --- | --- | --- |
| HWPX | 지원 | 구역 XML 문단·표 칸(중첩 표 포함)·머리말/꼬리말·각주·글상자. 숨은 설명 제외. 그림 개체(`hp:pic`)와 표 칸 배경 그림(`borderFill`의 `hc:img`)은 `picture` 블록으로 표시하고 PNG·JPEG면 OCR해 같은 위치의 `ocr_line`으로 낸다(문서당 20장, 작은 아이콘 제외, 같은 BinData는 처음 한 번만(`stats.pictures_repeated`), outline은 그림이 놓인 문단을 따름) |
| HWP 5.x | 지원 | 같은 범위. 압축 본문 해제. 그림 개체(`SHAPE_COMPONENT_PICTURE`의 BinData 순번 → DocInfo `BIN_DATA` → `BinData/BINxxxx.ext`, 압축 속성대로 풀기)와 표 칸 배경 그림(칸의 테두리/배경 번호 → DocInfo `BORDER_FILL`의 그림 채우기)은 HWPX와 같이 표시·OCR. 암호·배포용·DRM·인증서 보호는 `encrypted` |
| HWP 3.x | 미지원 | `unsupported` |
| HWPML(.hml, 한글 XML) | 지원 | 머리로 판정(`<HWPML`). `BODY/SECTION/P/TEXT/CHAR` 문단, `TABLE/ROW/CELL`(`ColAddr`·`RowAddr`·병합) 표 칸, 머리말·꼬리말·각주·글상자(`PARALIST`), 캡션, 자동 번호(`HeadingType` Outline·Number) 표시. XML 안전 규칙은 그대로 쓰고, XML 선언 바로 뒤의 표준 DOCTYPE(내부 엔터티 `nbsp` 하나)만 떼어 `&nbsp;`를 `&#160;`으로 바꾼다. 다른 DOCTYPE·엔터티가 있으면 `xml_declaration`으로 거부한다 |
| 평문(UTF-8) | 지원 | 널·제어 문자가 없고 UTF-8로 읽히면 `text`, 빈 줄을 뺀 줄 단위 `line` 블록. 300자 미만에 오류 문구(`찾을 수 없`·`오류`·`not found` 등)면 `unsupported/error_page`. HTML 화면은 `html`(미지원). CP949 평문은 `unknown` |
| PDF(글자층) | 부분 | 쪽·줄 단위(`pdftotext -layout`). 표 칸 구조는 복원하지 않아 표 머리글이 이웃한 줄로 나뉜다. 가로 쪽의 2단·모아찍기는 `pdftotext -bbox` 단어 상자에서 가운데(35~65%) 8pt 세로띠에 걸치는 단어가 없고(글 영역 위쪽 25% 안의 걸친 제목은 단어 10%까지 허용) 양쪽 단어가 각각 25% 이상이면, `-x/-y/-W/-H` 잘라내기로 걸친 제목(위치에 `column` 없음) → 왼쪽 단 → 오른쪽 단 순서로 읽는다. 좌우 행이 80% 이상 같은 높이로 맞물리고 왼쪽 행이 대부분 3단어 이하면 2열 표(항목|값)로 보고 나누지 않는다. 3단 이상은 한 번만 나누고 세로 2단은 나누지 않는다 |
| 스캔 PDF·PNG·JPEG | 부분 | 글자가 없는 쪽만 300dpi OCR(`kor+eng`, psm 6), 줄·신뢰도. 4천만 화소를 넘는 쪽은 해상도를 낮추고, CropBox 크기를 모르는 쪽은 OCR하지 않음(`page_size_unknown`). 앞 쪽과 그림이 똑같은 쪽은 다시 읽지 않는다(`stats.ocr_duplicate_pages`). 4천만 화소를 넘는 JPEG 그림은 PDF로 감싸 `pdftoppm`으로 상한에 맞춰 줄인 뒤 읽는다(`stats.images_shrunk`, 새 도구 없이). 큰 PNG는 줄이지 못해 `image_pixel_limit` |
| DOCX | 지원 | 본문 문단·표 칸·내용 컨트롤. 숨김 글자(`w:vanish`)·머리말·각주·주석 제외, 행 앞 생략 열(`gridBefore`)만큼 열 번호를 민다. 스타일로 매긴 목록 번호는 표시 못 함 |
| XLSX | 지원 | 셀 값(공유·인라인 문자열, 캐시된 수식 결과, 날짜·시각 서식). 셀의 명시 주소(`r="B7"`)를 우선한다. 병합 범위·수식 재계산 안 함 |
| ZIP 묶음(1단계) | 지원 | 안의 HWP·HWPX·HWPML·PDF·DOCX·XLSX를 하나씩 판독(평문·그림은 읽지 않음)(`entries`, 위치에 `entry`). 이름에 UTF-8 표시가 없으면 CP949로 읽는다. 중첩 ZIP(`zip_nested`)·실행 파일·매크로(`zip_executable`)·경로 탈출·암호·bzip2/lzma는 거부하고, 해제 총량·텍스트·블록 수 상한은 묶음 전체가 함께 쓴다. 묶음 안 그림은 OCR하지 않는다 |
| DOC·XLS·PPT(이진), PPTX | 미지원 | `unsupported`. 암호 걸린 DOCX·XLSX는 `encrypted` |

## 안전 상한

파일 50,000,000바이트, ZIP 항목 10,000개, 압축 해제 실제 읽기 총 200MiB(선언 크기는 믿지 않음), 항목·OLE 스트림 하나 64MiB, HWP 레코드 레벨 128·레코드 수 50만(실제 최대 약 1만), XML 부분 하나의 요소 수 50만(실제 최대 약 3만), 블록 20만 개·텍스트 2MiB, 부모가 받는 출력 64MiB, PDF 100쪽, OCR 쪽당 4천만 화소. 블록을 낼 때마다 시간 상한을 확인한다.

- XML: UTF-8만 받는다. (UTF-8 BOM·공백 뒤) ASCII `<`로 시작하지 않거나, 널 바이트가 있거나, 선언한 인코딩이 UTF-8이 아니면 파싱 전에 `xml_encoding`으로 거부한다(BOM 없는 UTF-16·UTF-7로 선언 검사를 피하는 경우). expat 처리기가 DOCTYPE·엔터티·외부 엔터티 선언에서 바로 멈추고(`xml_declaration`) 깊이 256을 넘으면 멈춘 뒤에야 나무를 만든다.
- OLE(CFB): FAT 섹터 수·DIFAT 섹터 수가 파일의 섹터 수보다 크거나, FAT·DIFAT 섹터 번호가 겹치거나, 사슬이 파일 밖을 가리키거나 순환하면 `ole_malformed`. DIFAT는 필요한 FAT 위치를 채우면 더 읽지 않는다. FAT·디렉터리·미니 FAT는 사슬 길이×섹터 크기를, 미니 스트림·일반 스트림은 선언 크기(파일·미니 스트림보다 크면 거부)를 **섹터를 모으기 전에** 압축 해제 총량에서 뺀다. 스트림은 선언 크기에 필요한 섹터까지만 따라간다. 저장소 깊이 32.
- 형식 판별은 시작 위치의 확정 서명(ZIP·OLE·PNG·JPEG·HWP3)을 먼저 보고, 앞에 잡음이 올 수 있는 `%PDF-`는 그다음 1KiB 안에서 찾는다(첫 항목이 PDF인 무압축 ZIP을 PDF로 오인하지 않게). 크기는 연 파일에서 먼저 확인하고 상한 안일 때만 읽는다.
- ZIP: `ZipFile`을 만들기 전에 EOCD(필요하면 zip64 EOCD)에서 항목 수와 중앙 디렉터리 크기(8MiB)를 먼저 검사한다. 항목 수 1만은 묶음 안 문서까지 함께 센다. 실행 파일 머리·`mimetype` 사전 검사로 푼 바이트(항목마다 4KiB)도 판독과 같은 해제 총량에서 뺀다. 묶음 안 문서의 매크로·실행 파일도 `zip_executable`로 묶음을 거부한다.
- ZIP 항목은 STORED·DEFLATED만 받는다(`zip_compression`). zipfile은 bzip2·lzma의 출력 크기를 제한하지 못해 4바이트 읽기에도 항목 전체가 풀리기 때문이다(수집 첨부 49개는 두 방식만 씀). 항목은 64KiB씩 풀면서 항목 상한·총량을 먼저 센 뒤 모으고, 깨진 deflate(`zlib.error`)는 `zip_malformed`다. pdftotext·tesseract 출력 파일도 상한(8MiB, 단어 상자 32MiB)까지만 읽고, 한 바이트 더 읽어 잘렸으면 `partial`·`tool_output_limit`으로 남긴다. 외부 도구의 표준 출력·오류는 메모리가 아니라 임시 파일로 받아 1MiB(오류는 64KiB)까지만 읽는다.
- HWP: 압축 본문은 전체 해제 총량과 스트림 하나 64MiB를 함께 지키고, DEFLATE가 끝까지 닫혔는지(`eof`)와 마지막 레코드가 스트림 끝에 정확히 맞는지 본다. OLE 사슬은 선언 크기에 필요한 섹터 다음 값이 사슬 끝(ENDOFCHAIN)이어야 한다.
- PDF OCR: `pdfinfo -box`의 CropBox로 쪽 크기를 재고(지수 표기 허용) `pdftoppm -cropbox`로 같은 상자를 그린다. 출력 픽셀은 `-scale-to-x`·`-scale-to-y`로 직접 정해, 두 도구가 상자를 다르게 해석해도 4천만 화소를 넘지 않는다. tesseract에는 계산한 dpi를 `--dpi`로 넘긴다. 
- 격리: `read_isolated`는 작업별 임시 폴더를 만들어 `TMPDIR`로 넘기고(작업자·도구의 임시 파일이 모두 여기에 생긴다), 프로세스 묶음을 끈 뒤 `finally`에서 지운다. `python -I` 하위 프로세스를 새 세션으로 띄우고 파일 크기 256MiB·CPU 시간(상한+10초)·(Linux) 주소 공간 4GiB를 제한한다. 외부 도구는 새 세션을 만들지 않고 작업자와 같은 프로세스 묶음에서 돈다. 판독기는 시간 상한(기본 300초)에 스스로 멈춰 `partial`을 내고, 부모는 5초를 더 기다린 뒤 프로세스 묶음(pdftoppm·tesseract 포함)을 끈다. 부모는 출력을 줄 단위로 읽으며 64MiB·블록 수 상한을 넘으면 묶음을 끄고 `output_limit`으로 남긴다. 블록은 JSON 줄로 흘려보내므로 강제 종료돼도 받은 블록은 남는다. OCR 도구가 없으면 그 쪽만 `ocr_failed`로 두고 다음 쪽을 읽는다.

## ACAREER에서 가져온 것과 바꾼 것

출처: `ACAREER/개발/backend/processing/DocumentWorker.java`·`README.md`, `preview-processing/worker.py`.

- 그대로 옮김: HWPX 섹션 XML `hp:t`만 읽고 미리보기(`Preview/PrvText.txt`)는 쓰지 않음, 구역 숫자 순서, DTD·외부 엔터티 금지와 XML 깊이 256, ZIP 경로(`..`·절대경로·역슬래시)·중복 이름 거부, 항목 수 10,000·실제 해제량 200MiB, 매크로 이름(`vbaProject`·`Macros`·`_VBA_PROJECT_CUR`)·실행 파일 머리(`MZ`·`ELF`)·확장자 검사, HWPX 기본 빈 스크립트(`headerScripts` 별칭·빈 함수 `sourceScripts`) 판정과 `content.hpf` 스크립트 항목 검사, HWP FileHeader 보호 비트(0x516)와 스크립트 비트(0x8)·`DefaultJScript` 4필드 판정, PDF는 글자층 먼저·빈 쪽만 300dpi `tesseract -l kor+eng --psm 6`·100쪽·4천만 화소, 상한에 걸리면 읽은 데까지 `PARTIAL`, 하위 프로세스 묶음 강제 종료(`worker.py`의 `start_new_session`·`killpg`).
- 바꿈: 업로드 거부기가 아니라 판독기라 스크립트·매크로·실행 파일은 거부하지 않고 `flags`로 남긴다. 평문 대신 위치·원문 번호·`outline`이 있는 블록을 낸다. Tika/POI/PDFBox 대신 표준 라이브러리 ZIP·XML, 직접 만든 CFB 리더, poppler `pdftotext`·`pdftoppm`을 쓴다. Docker 대신 `python -I` 하위 프로세스와 rlimit로 격리한다. OCR은 띄어쓰기 보존(`preserve_interword_spaces=1`)과 줄별 신뢰도를 더했다. ClamAV 검사·HTML 렌더링·미리보기 PNG는 가져오지 않았다.

### 방식 비교

- Docker+Java Tika: colima는 실행 중이라 가능하지만 이미지 빌드(JRE·Tika 3.3.3·tesseract-kor, 수백 MB)와 파일마다 컨테이너·JVM 기동(초 단위)이 든다. Tika `BodyContentHandler`는 위치 없는 평문을 내므로 표 행·열·문단 번호를 다시 만들려면 XHTML 처리기를 따로 짜야 한다. 직접 판독은 대조 원본 HWPX·HWP를 0.01~0.07초에 읽었다. 대신 Docker의 네트워크 차단·읽기 전용 루트·메모리 상한은 없다(남은 문제 참고).
- HWP 5 OLE: ① pyhwp(AGPL-3.0, 유지보수 멈춤, 무거운 의존성) ② olefile 0.47(BSD, 순수 Python) + 레코드 해석 ③ 최소 CFB 리더 + zlib 레코드 해석. processing은 외부 의존성이 없고 CI가 아무것도 설치하지 않으므로 ③을 골랐다. 확인: 받아 둔 비공개 HWP 19개의 스트림 목록과 내용이 olefile 0.47(기존 python3.9 사용자 설치본, 대조에만 씀)과 바이트 단위로 같았다.

## 외부 도구·모델

새 Python 의존성은 없다. 시스템 도구는 바꾸지 않는다.

- poppler `pdfinfo`·`pdftotext`·`pdftoppm` 25.04.0, `tesseract` 5.5.1(leptonica 1.86.0): Homebrew `/opt/homebrew/bin`. 없으면 PDF는 `failed`, 그 시험은 건너뛴다.
- 한국어 OCR 모델: 시스템 `/opt/homebrew/share/tessdata`에는 eng만 있어, 공식 [tessdata](https://github.com/tesseract-ocr/tessdata) 태그 4.1.0의 모델을 Git 제외 폴더 `data/private/tessdata/`에 받았다(`SOURCE.txt`에 기록). 판독기는 `TESSDATA_PREFIX`, 없으면 저장소의 `data/private/tessdata`를 본다. kor·eng가 둘 다 없으면 OCR이 필요한 쪽은 `ocr_model_missing`이다.

```sh
mkdir -p data/private/tessdata && cd data/private/tessdata
curl -fL -O https://github.com/tesseract-ocr/tessdata/raw/4.1.0/kor.traineddata
curl -fL -O https://github.com/tesseract-ocr/tessdata/raw/4.1.0/eng.traineddata
shasum -a 256 kor.traineddata eng.traineddata
# 9520bfe9e3cfc38d4a808e036b0287c88a1d37fb80b9a0a23928ddccdd20595b  kor.traineddata (15,317,715 bytes)
# daa0c97d651c19fba3b25e81317cd697e9908c8208090c94c3905381c23fc047  eng.traineddata (23,466,654 bytes)
```

kor 모델 설정(`tessedit_load_sublangs chi_tra`) 때문에 tesseract가 `chi_tra.traineddata`를 찾는 경고를 내지만 레거시 엔진용 보조 언어라 기본 LSTM 결과와 종료 코드에는 영향이 없다. 별도 폴더에는 `configs/`가 없으므로 txt·tsv 출력은 `-c tessedit_create_txt=1 -c tessedit_create_tsv=1`로 켠다.

## 대조 원본

`data/private/attachments-reference-20261204/`(Git 제외)에 2026-12-05 공식 게시글에서 직접 받은 원본 5개를 두고 SHA-256을 시험에서 다시 확인한다. 고시·공고 첨부는 `eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp`(페이지의 `goDownload` encodeURI 규칙), 시청 게시판 첨부는 `/cmm/fms/FileDown.do?atchFileId=…&fileSn=…`로 받았다.

| 파일 | 확인한 발췌와 위치 |
| --- | --- |
| 주민공고문(남풍저수지).hwpx | 제3항 `○ 사용개시일로부터 2031년 12월 31일까지`(구역1 문단15, outline `3.`; 원문 표기는 "2031. 12. 31."이 아님), 제4항 문단18 `4.`, 제5항 문단19 `5.`, 제2항 `남풍리 580번지 일원` outline `2.` |
| 붙임 1. 팀원 채용 공고(제2026-12호).pdf | 3쪽 `10:00 까지 도착분에 한함` outline `5`, 4쪽 `가. 응시원서 1부 (소정양식)` outline `5`·`가.`, 1쪽 표 머리글 `교차 지원`(8줄)·`가능 여부`(10줄) |
| 붙임 2. 응시원서 및 이력서.hwp | 작성요령 `4. ※ 표시가 되어 있는 응시번호란을 기재하지 않습니다.`(문단9, `4.`), `응시분야 관련 경험 및 경력소개서`, `개인정보 수집 및 이용에 동의함`(둘 다 서식 경계에서 outline을 비워 `[]`). 빈 서식 참 |
| 2026 안성청년 네트워킹 데이 참가자 모집 공고.hwpx | 제1항 `나. 운영일시: 2026. 12. 17.(목) 19:00 ~ 21:00` outline `1.`·`나.`, `다. 운영장소`, 제3항 `※ 모집 결과에 따라 추가모집…` outline `3.`·`가.`, 제4항 표1 2행2열 `혼인관계증명서(상세) 1부` outline `4.` |
| 2026 안성청년 네트워킹 데이 참가신청서.hwpx | 빈 서식 참(빈 칸 0.22, 기입 표시 7) |

PDF 3쪽을 300dpi 그림으로 바꿔 OCR한 시험에서도 `10:00 까지 도착분에 한함` 줄을 신뢰도 80 이상으로 읽는다. 합성 고정 파일 시험이 실제 공지 전반의 정확도를 보증하지는 않는다.

## 남은 문제

- Docker 격리가 아니라 네트워크 차단·읽기 전용 파일 시스템이 없고, macOS에서는 메모리 상한(RLIMIT_AS)이 걸리지 않는다. 운영 서버(Linux)에서 컨테이너·전용 계정으로 돌릴지는 따로 정한다.
- XML은 표준 라이브러리 expat으로 읽는다. 보안 점검 도구는 `defusedxml`을 권하지만, expat 사전 파싱에서 DOCTYPE·엔터티 선언을 만나면 바로 멈추고 그 뒤에야 나무를 만들므로 XXE·엔터티 확장은 막혀 있고, 외부 의존성 0개 원칙을 지킨다.
- 서식 이름으로 끝나는 제목·별지 표시가 없는 서식은 앞 번호를 물려받을 수 있다. 반대로 공고문 중간의 같은 모양 제목에서는 맥락 번호가 끊긴다(블록 위치는 그대로 남는다). 안내문 안의 `<작 성 요 령>` 같은 소제목은 경계로 보지 않아, 그 아래 `①~⑤`가 앞 항목 `5.` 아래로 묶인다.
- PDF 표 구조(줄 좌표·토막 위치까지만), 3단 이상·세로 2단 배치(3단 안내지 1건 확인), 자동 번호 값, 그림 속 글자 중 DOCX·HWPML·ZIP 안 그림·WMF/EMF 벡터 그림, QR 해독(표준 라이브러리로 어려워 언급 표시만), XLSX 병합 범위는 복원·판독하지 않는다.
- 그림 OCR은 그림 전체를 한 덩어리(psm 6)로 읽어, 괘선 표만 잘라 넣은 그림·여러 단 포스터·세로·회전 글·50만 화소 미만 그림은 품질이 낮다(평가 P5·P12·P23). `ocr_quality`의 `evidence_ready`·`nothing_usable`로 걸러 사람 확인으로 넘긴다.
- PDF 한 쪽에서 글꼴이 다른 숫자·괄호가 옆 줄로 떨어지는 경우(평가 P20), 한글 전용 기호(PUA)를 글머리로 바꾸는 일(P21의 앞부분)은 하지 않는다. 블록 순서는 "그릇(문단·칸)의 글 먼저, 그 안의 표·글상자·그림은 뒤"다(P18).
- 머리글 상자: 한 행짜리 표의 첫 칸이 번호뿐이고 다음 글자 있는 칸이 제목이면(`1 | 채용개요`, 간격용 빈 칸이 낀 `Ⅰ | | 사업개요`), 또는 한 칸짜리 표가 짧은 `1. 제목`이면 그 번호를 본문 번호로 쓴다(점 없는 번호와 같은 이어짐 규칙).
- 번호 체계 쌓기는 문서에 처음 나온 순서로 단계를 정한다. 법령처럼 `제N조 > ①항 > 1.호`인데 `①`이 조문 제목 줄 가운데에 있어 줄머리에 오지 않으면, 뒤 `②`가 `1.` 아래로 들어간다(`제N조`까지는 맞다).
- 표 칸(`table_cell`)의 번호는 날짜·`(사)`만 걸러 내고 이어짐은 보지 않는다(표 칸은 `outline`을 바꾸지 않는다).
- OCR 품질은 원본 해상도·배치에 따라 다르며 psm 6(한 덩어리)은 여러 단 배치에 약하다. 장식 상자를 `폐`·`El` 같은 글자로 읽기도 한다.
