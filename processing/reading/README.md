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

## 수집 폴더 일괄 판독·색인 (`processing.reading.batch`)

수집기(`processing.collection.attachments collect`)가 만든 폴더 하나를 통째로 판독하고 색인을 만든다. 수집 → 전체 판독 → 색인을 저장소만으로 다시 돌릴 때 쓴다.

```sh
# 판독(결과가 있는 파일은 건너뜀) + 색인 + 집계. 기본 출력은 <수집 폴더>/read
TESSDATA_PREFIX=data/private/tessdata python3.13 -m processing.reading.batch \
  --collected data/private/attachments-20261205 [--out data/private/attachments-20261205/read] \
  [--workers 2] [--seconds 300]
# 판독 없이 있는 결과로 색인만 다시 만든다
python3.13 -m processing.reading.batch --collected data/private/attachments-20261205 --index-only
```

- 입력: 수집 폴더의 `manifest.jsonl`. 저장된 줄(`saved`·`saved_unverified`)을 SHA-256으로 묶어 고유 파일 목록을 만든다(manifest 순서, 해시가 결과 파일 이름이 되므로 64자리 16진수가 아닌 줄은 뺀다). 같은 파일이 여러 공지에 붙었으면 이름·공지 ID·문서 버전 ID를 겹치지 않게 모으고 개인정보 의심은 하나라도 참이면 참이다. 스냅숏 형식과 옛 형식(병합 수집 시절의 `stale`·`absent_since`·`attempts`가 있는 줄)은 쓰는 필드가 같아 둘 다 읽는다. 수집 폴더의 파일은 읽기만 한다.
- 판독: 파일마다 `read_isolated`로 읽어 결과를 고치지 않고 `<out>/<sha256>.json`에 저장한다(단일 파일 명령과 바이트까지 같은 JSON). 결과가 이미 있으면 건너뛰므로, OCR 모델·poppler·tesseract 없이 만든 결과도 다음 실행에서 그대로 쓰인다(도구가 없으면 표준 오류로 경고한다. 도구를 갖춘 뒤에는 다른 `--out`으로 다시 판독한다). 판독기 이름 대조에는 그 파일의 첫 이름(서버 파일 이름 > 첨부 표시 이름 > 저장 파일 이름)을 넘긴다. 정렬은 문서 먼저, 그림(OCR) 나중, 각각 작은 파일부터다.
- 판독하지 않는 파일: 저장 파일의 실제 SHA-256이 manifest와 다르면(`sha_mismatch`), manifest의 `file`이 없거나 수집 폴더 밖을 가리키면(`file_missing`) 판독하지 않고 결과 파일도 만들지 않는다. 색인에는 `status`가 `not_read`(판독기 상태가 아님)인 줄로 남고, 결과가 없으므로 다음 실행에서 다시 확인한다. 판독기 밖 오류(작업자를 띄우지 못함 등)는 `failed`·`runner:<오류 종류>`로 기록만 하고 다음 실행에서 다시 읽는다.
- 출력 폴더: 판독 작업 폴더와 같은 판정(`base.private_folder`)으로, 실제 경로가 이 저장소의 `data/private` 아래(그 자체는 아님)일 때만 받고 아니면 만들기 전에 멈춘다. worktree에서 실행하면 수집기가 쓰는 본 작업 트리의 `data/private`도 받는다. 같은 출력 폴더를 쓰는 다른 실행이 있으면(폴더 `flock`) 멈춘다.
- 표준 출력에는 집계만 낸다: 판독기 커밋, 고유 파일·이번에 판독·건너뜀·판독하지 않음 건수, 걸린 시간, 상태×판독 형식·상태×수집 형식·사유×상태 표, `sha_match=false` 줄 수. 파일 이름·경로·주소·해시는 표준 오류(10개마다 진행 건수)에도 내지 않는다.
- `<out>/runs.jsonl`(실행 기록, 실행마다 덧붙임): `sha256`, `started_at`, `seconds`(해시 확인과 판독에 걸린 시간), `status`, `reason`, `reader_version`, `reader_commit`(판독기 코드의 `git rev-parse HEAD`), `seconds_limit`. 쓰다 끊겨 JSON으로 읽히지 않는 줄(과 그 줄에 이어 붙은 기록)은 건너뛴다. 결과 파일이 있으면 색인에는 그대로 남고(`seconds`·`reader_commit`만 비고), 없으면 다음 실행에서 다시 읽는다.
- `<out>/index.jsonl`(색인, 실행마다 다시 씀): 파일마다 한 줄. 같은 파일의 실행 기록이 여럿이면 마지막 것을 쓴다.

| 필드 | 뜻 |
| --- | --- |
| `sha256`, `name`, `other_names` | 파일 해시, 첫 이름과 나머지 이름 |
| `collected_format`, `extension_format`, `read_format` | 수집기가 머리로 정한 형식(`format_by_header`), 이름 확장자 형식(`format_by_extension`), 판독기가 정한 형식(`format`) |
| `status`, `reason` | 판독 상태·사유(판독하지 않은 파일은 `not_read`·`sha_mismatch`/`file_missing`) |
| `blocks`, `chars`, `chars_nospace` | 블록 수, 블록 글자 수, 공백을 뺀 글자 수 |
| `ocr`, `ocr_lines`, `ocr_pages`, `ocr_confidence_median` | OCR 여부(OCR 줄이나 OCR 실행이 있음), OCR 줄 수, OCR 실행 수(PDF 쪽·그림, `stats.ocr_pages`), OCR 줄 신뢰도 중앙값 |
| `pages`, `likely_blank_form`, `flags` | 쪽 수(PDF), 빈 서식 추정(`form.likely_blank`), 판독 표시 |
| `seconds`, `bytes`, `sha_match` | 마지막 실행의 걸린 시간, 파일 크기, 결과의 파일 해시가 manifest와 같은지(판독하지 않았거나 시간 초과 등으로 판독기가 해시를 내지 못했으면 false) |
| `personal_data_suspected`, `kinds`, `event_ids`, `document_version_ids` | 수집기의 개인정보 의심 표시, 첨부 종류, 공지 ID, 문서 버전 ID |
| `reader_version`, `reader_commit` | 결과의 판독기 판, 마지막 실행의 판독기 커밋 |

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

- `status`: `ok`는 모든 내용을 근거로 쓸 수 있는 글자로 읽었을 때만이다. 쓰는 쪽은 `status`만 보고 `ok`가 아니면 "이 첨부의 글자만으로는 확인을 끝낼 수 없다"로 다루면 된다. 문서(ZIP) 안 항목을 검사하지 못했으면 `partial`·`zip_entry_unverified`, 그림 속 글자를 하나라도 읽지 못했으면 `partial`·`picture_text_unread`, OCR한 쪽·그림 중 쓸 만한 줄(신뢰도 80 이상·한글 4자 이상)이 없는 곳이 있으면 `partial`·`ocr_unusable`이다(영문뿐인 그림도 여기에 든다). 글자 있는 블록이 하나도 없으면 `unsupported`(그림만 든 문서에 모델이 없으면 `ocr_model_missing`, 그림을 못 읽었으면 `picture_text_unread`, 그 밖은 `no_text`). `ok` 완전 판독, `partial` 일부만 읽었거나 읽은 글자 일부를 근거로 쓸 수 없음(블록 유지, 사유는 `reason`), `unsupported` 형식·환경 미지원, `encrypted` 암호·보호 문서, `failed` 손상·상한 초과로 블록 없음, `timeout` 시간 상한까지 블록 없음.
- `reason`(영문 코드): 상한 `text_limit`·`expansion_limit`·`entry_size_limit`·`block_limit`·`record_limit`·`xml_element_limit`·`output_limit`·`page_limit`·`timeout`, 형식 `xml_declaration`·`xml_encoding`·`xml_depth`·`xml_malformed`·`zip_malformed`·`zip_compression`·`ole_malformed`·`hwp_malformed`, 보호 `hwp_protected`·`hwpx_password`·`pdf_password`·`office_password`, 미지원 `hwp_version`·`<형식>_unsupported`(`hwp3`·`html`·`doc`·`unknown` 등)·`no_text`(읽었지만 글자가 없음)·`error_page`(첨부 대신 받은 짧은 오류·안내 평문), HWPML `hwpml_malformed`·`hwpml_no_section`, 평문 `text_encoding`, OCR `ocr_model_missing`·`ocr_failed`·`page_size_unknown`, 도구 `tool_unavailable`·`tool_output_limit`(도구 출력이 상한에서 잘림), ZIP 묶음 `entry_incomplete`(일부 항목 미판독)·`zip_nested`·`zip_executable`·`zip_no_documents`(읽을 문서가 없는 묶음, `unsupported`), 그 밖 `error:<예외 이름>`.
- `flags`(판독은 계속하고 표시만): `picture_text_unread`(그림 속 글자를 읽지 못한 그림이 있음, 상태는 `partial`: 모델 없음·OCR 도구 실패(그 그림만 미판독, 본문은 끝까지 읽음)·WMF/EMF 등 형식·문서당 20장 초과·축소 불가·잘라 낸 그림·위치 미상·칸 일부만 채우는 배경·DOCX/HWPML 그림. 사유별 수는 `stats.pictures_unread_*`. 양변 20mm 미만 장식 그림은 세지 않음), `ocr_unusable`(OCR한 쪽·그림 모두 `nothing_usable`. 하나라도 그렇으면 상태가 `partial`·`ocr_unusable`), `zip_entry_unverified`(HWPX·DOCX·XLSX 안 항목 중 zipfile이 지역 머리를 거부해 내용을 검사하지 못한 항목이 있음. 이름 검사와, 지역 머리의 이름·부가 길이로 잡은 자료 앞 4바이트의 실행 파일 머리 검사(무압축은 그대로, deflate는 앞부분만 풀어)는 한다. 상태는 `partial`·`zip_entry_unverified`), `qr_mentioned`(본문에 QR 언급. QR 그림은 해독하지 않으므로 신청 주소가 QR에만 있을 수 있어 사람 확인), `active_script`(한글 기본 빈 스크립트가 아닌 스크립트), `macro`, `embedded_executable`, `pdf_javascript`, `encrypted_permissions`(열람 암호 없는 PDF 권한 제한), `extension_mismatch`(첨부 이름 확장자와 실제 형식이 다름, 형식이 확정됐을 때만. 수집 첨부 실례 5건: `[붙임2] 주민의견 제출서.hwpx`가 실제 HWP5, 복지로 `.hwp` 조례·법률 3개가 실제 HWPML, 1개가 UTF-8 평문), `multi_column`(PDF 2단 쪽을 나눠 읽음). 판독기는 어떤 스크립트도 실행하지 않는다. 단독 문서(HWP·HWPX·DOCX·XLSX)의 매크로·스크립트·실행 파일은 실행하지 않으므로 글자를 읽고 `flags`(`macro`·`active_script`·`embedded_executable`)로만 남긴다(쓰는 쪽이 판단). ZIP 묶음은 다르다: 실행 파일이나 매크로가 든 문서가 하나라도 있으면 묶음 전체를 `failed`·`zip_executable`로 거부하고 블록을 하나도 내지 않으며, `entries`에는 아직 읽지 않은 항목까지 중앙 디렉터리의 모든 파일 항목(디렉터리 항목은 빼고)을 같은 상태·블록 0개로 적는다(묶음은 배포용 꾸러미일 수 있어 ACAREER 규칙을 따른다). 이름이 실행 파일 확장자(`.js` 등)여도 한글이 저장할 때 넣는 빈 기본 스크립트(`Scripts/sourceScripts.js` 등, HWPX 빈 스크립트 판정과 같음)는 실행 파일로 보지 않는다. 그 밖의 `.js` 스크립트는 `active_script`와 함께 `embedded_executable`이라 그런 HWPX가 든 묶음은 거부된다. 확장자가 없는 스크립트(`Scripts/sourceScripts`)는 이름 검사에 걸리지 않아, 빈 기본이 아니어도 `active_script`만 달고 묶음도 거부하지 않는다(스크립트 본문은 블록으로 내지 않는다).
- `entries`: ZIP 묶음일 때 안의 항목별 `name`·`index`(묶음 안 순번)·`format`·`status`·`reason`·`flags`·`blocks`(블록 수). 그 밖에는 `null`.
- `file.sha256`: 상한(50,000,000바이트) 안의 파일을 판독할 때 읽은 바이트로 한 번만 계산한다. 상한을 넘거나 작업자가 결과 없이 끝나면 `null`이다(부모가 상한 밖에서 다시 읽지 않는다).
- `quoted: true`: 공고 항 안에 인용한 법령 영역의 블록. `「공직선거법」제60조(결격사유)`처럼 「법령명」 뒤 조문이 조문 제목 괄호로 끝나는 짧은 줄(공백 제거 60자 이하)에서 시작한다. 이 블록의 `numbering`은 인용 법령의 번호이고 `outline`은 인용을 시작한 공고 항으로 고정한다(공고 "제2항" 안의 법령 "제4호"가 공고 제4항으로 연결되지 않게). 인용 안 법령 번호도 공고 `outline`과 같은 규칙으로 쌓고(`③`이 나오면 ② 아래 호 목록은 닫힘), 인용을 여는 줄의 번호(`① 「예시법」제8조(대상)`의 ①)도 첫 법령 번호로 적는다. 번호 줄과 인용 중의 머리글 상자(한 칸짜리 표 제목 `3. 접수기간` 등)마다 다음 셋 중 하나로 정한다.
  - 공고의 다음 항으로 확정(인용을 닫고 그 번호를 공고 항으로 쌓음): 인용을 시작한 공고 항과 같은 형식의 직전+1이고, 인용 법령 번호의 다음 값으로는 설명되지 않으며, 20자 이하 제목이다(441b7770의 `3. 채용절차`: 바로 앞 법령 `1.`·`2.`는 `③`에서 닫혀 법령 번호로 설명되지 않음).
  - 귀속을 확정할 수 없음(그 줄부터 `quoted` 없이 `outline`을 비우고 번호도 쌓지 않음): 공고 항과 같은 형식의 직전+1인데 법령 번호의 다음 값이기도 하거나(`1. 학생 → 2. 교사 → 3. 연구원`) 제목이 길 때, 인용 안의 신뢰도 60 미만 OCR 번호, 40블록(표 칸·그림 블록 포함)이 지나도 닫히지 않을 때. 이 상태는 공고의 다음 항으로 확정되는 줄이나 서식·구역 경계까지 이어지고, 표 칸·그림 블록도 같은 상태를 따른다. 법령 번호를 공고 항으로 올리지는 않는다.
  - 그 밖(법령 번호): 인용 구간 안에 둔다. 줄이 바뀐 근거 문장(`「…」제13조, 같은 법 시행령 …`)은 인용 머리가 아니고, 시작 때 없던 형식의 첫 값(`① …`)으로는 닫지 않는다.
  - 한계: 머리글 상자 판정은 HWPX·HWP·HWPML 표에만 있어, DOCX에서는 인용 뒤 한 칸짜리 표 제목(`3. 접수기간`)이 인용을 끝내지 못하고 그 표와 뒤 문장이 인용 시작 항(`quoted: true`)으로 남는다(사람 검토 전제). HWPX 그림·표 캡션 안의 표는 머리글 상자로 보지 않는다(캡션 안 `3. 도면 범례`가 본문 번호를 바꾸지 않게).
- 블록 `kind`: `paragraph`(HWPX·HWP·HWPML·DOCX 문단), `table_cell`(표 칸 하나, 칸 안 문단은 줄바꿈으로 이음. 칸 안에서 번호로 시작하는 줄은 `line_numbering: [[줄 순번, 번호], …]`), `sheet_cell`(XLSX 셀), `line`(PDF 글자층·평문 한 줄), `ocr_line`(OCR 한 줄, `confidence` 0~100 포함), `picture`(HWPX·HWP 문서 안 그림 표시. 글자 없음, `binary`(BinData 이름)·`size_mm`(알면)).
- 그림을 OCR하는 조건(가려진 영역을 되살리지 않기): 그림 전체가 화면에 보인다고 확정할 수 있을 때만 읽는다. HWPX 그림은 `imgClip`과 `imgDim`이 모두 있고 자르기 사각형이 원본 전체(0, 0, 너비, 높이)와 같을 때(둘 중 하나라도 없으면 확인할 수 없어 `cropped`), 그림 참조는 `hp:pic` 바로 아래 `hc:img`만 본다, HWP 5 그림은 자르기 사각형(레코드 44바이트)이 원본 크기(82바이트) 전체와 같을 때(그림 개체는 그리기 개체의 모양 레코드 아래에서만 찾고 글상자 등 글 내용 아래로는 내려가지 않는다: 숨은 설명 안 그림을 바깥 그림으로 잡지 않고, 글상자 안 그림은 그 문단 위치로 한 번만 낸다), 표 칸 배경은 채우기 방식이 "크기에 맞추어"(HWPX `TOTAL`, HWP 5 값 5)일 때다. 그 밖에는 `picture` 블록만 내고 `pictures_unread_cropped`·`pictures_unread_fill_mode`로 센다. 숨은 설명(HWPX `hiddenComment`, HWP 5 `tcmt`) 안의 그림은 블록도 내지 않는다.
- 위치 미상 그림: HWP·HWPX에서 본문 어디에도 잇지 못한 BinData 그림(그림으로 채운 도형 등, OLE 개체·숨은 설명 안 그림 제외)은 문서 끝에 `location: {"unplaced": true, "picture": N}`으로 표시만 하고 읽지 않는다(`pictures_unread_unplaced`, 보이는 영역을 모름). 번호 맥락(outline)·서식 구간은 물려받지 않는다.
- 그림 캡션(HWPX `hp:pic/hp:caption`)은 그림 위치에 `container: "caption"`을 더한 블록으로 낸다. 그림·표 캡션은 캡션 목록의 직속 문단만 읽고 그 안 개체는 본문과 같이 다뤄, 캡션 안 숨은 설명은 내지 않는다.
- 블록 덧붙임: `page_break: true`(원본 문단에 쪽 나누기 표시. 조판으로 넘어가는 쪽은 알 수 없다), `attachment_list: true`(`붙임  1. 일정표 1부.`처럼 괄호 없는 `붙임 1.` 뒤에 항목이 이어지는 줄부터의 첨부 목록. `끝.`이 있는 줄이나 번호가 직전+1로 이어지지 않는 첫 줄에서 닫는다. 그 번호는 본문 항이 아니라 outline에 쌓지 않는다. `[붙임 1] 모집 공고문` 같은 괄호 머리는 목록이 아니라 별지 경계), `form: "서식 제목"`(서식 이름으로 끝나는 40자 이하 줄. 괄호·따옴표 밖 쉼표가 있는 제출 서류 나열 줄은 아님. 그 블록부터 다음 공고·서식 경계까지의 서식 구간. 근거가 아니라 빈 서식일 수 있다). PDF 줄은 첫 단어의 `x`·`y`(pt, `pdftotext -bbox` 좌표)를 싣는다. 2단으로 나눠 읽은 쪽, 토막들의 좌표가 한 줄(세로 4pt 안)·왼→오른 순서로 맞지 않는 줄은 좌표를 비운다(틀린 좌표보다 빈 좌표). 넓은 공백(3칸 이상)으로 토막이 붙은 줄은 `table_like: true`와 `cells: [[x, 토막], …]`(행·열 구조는 복원하지 않음), `- 3 -`·`3/10`·`3쪽`·`3 페이지`·`Page 3`·`Page 3 of 10`·`Page 3/10` 같은 쪽 번호 줄은 `page_furniture: true`를 단다.
- 결과 덧붙임: `unread_pages`(PDF에서 못 읽은 쪽: OCR 실패·모델 없음·크기 미상·시간 초과·100쪽 밖. 글자층에 쪽 번호만 있는 쪽은 OCR 대상), `duplicate_pages`(앞 쪽과 그림이 같아 다시 읽지 않은 쪽 `[{"page": 3, "same_as": 1}]`. 읽기에 성공한 쪽만 다시 쓴다), `ocr_quality`(OCR한 쪽·그림마다 `source`·`lines`·`median_confidence`·`usable_lines`(신뢰도 80 이상·한글 4자 이상)·`evidence_ready`(중앙 75 이상이고 쓸 만한 줄 5개 이상: 근거 후보)·`nothing_usable`(쓸 만한 줄 0개: OCR로 얻은 것 없음)), `tools`(쓴 외부 도구 판: `pdftotext`·`tesseract`. PDF 줄 번호는 poppler 판에 묶인다). `stats.empty_table_cells`는 표가 있으면 0도 적는다.
- `location`은 모두 1부터 센다.

| 형식 | 위치 키 |
| --- | --- |
| HWPX·HWP·HWPML | `section`, `paragraph`(구역의 최상위 문단 순번, 빈 문단 포함). 표 칸은 거기에 `table`(문서 전체 표 순번)·`row`·`col`·`row_span`·`col_span`을 더한다. 머리말·꼬리말·각주·글상자는 `container`(`header`·`footer`·`footnote`·`endnote`·`shape`)·`container_index`(그 문단·칸 안 같은 종류 몇 번째)·`container_paragraph`를, 표 캡션은 `table`·`container: "caption"`·`container_paragraph`를 더한다. |
| PDF | `page`, `line`(그 쪽(단)의 빈 줄을 뺀 줄 순번). 2단 쪽은 `column`(1 왼쪽, 2 오른쪽)을 더한다 |
| OCR(스캔 쪽·그림) | `page`, `line`. 그림 파일은 `page: 1` |
| 평문 | `line`(빈 줄을 뺀 줄 순번) |
| DOCX | 문단 `paragraph`(본문 문단 순번), 표 칸 `after_paragraph`·`table`·`row`·`col`·`col_span` |
| XLSX | `sheet`(시트 이름), `cell`(예: `B3`, 추정할 수 없으면 `null`). 숨은 시트·숨긴 행·숨긴 열은 블록을 만들기 전에 뺀다(`stats.hidden_sheets_skipped`·`hidden_cells_skipped`) |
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
| HWPML(.hml, 한글 XML) | 지원 | 머리로 판정(BOM을 뗀 뒤 `<HWPML`). 그림(`PICTURE`)은 읽지 않고 `picture_text_unread`. `BODY/SECTION/P/TEXT/CHAR` 문단, `TABLE/ROW/CELL`(`ColAddr`·`RowAddr`·병합) 표 칸, 머리말·꼬리말·각주·글상자(`PARALIST`), 캡션, 자동 번호(`HeadingType` Outline·Number) 표시. XML 안전 규칙은 그대로 쓰고, XML 선언 바로 뒤의 표준 DOCTYPE(내부 엔터티 `nbsp` 하나)만 떼어 `&nbsp;`를 `&#160;`으로 바꾼다. 다른 DOCTYPE·엔터티가 있으면 `xml_declaration`으로 거부한다 |
| 평문(UTF-8) | 지원 | 입력 전체에 널·제어 문자가 없고 UTF-8로 읽히면 `text`, 빈 줄을 뺀 줄 단위 `line` 블록. 닫는 태그로 시작하는 마크업(`</body></html>`)도 `markup`이고, `[안성시 공고] … [끝]`처럼 대괄호 제목·끝 표시가 있는 평문은 JSON으로 보지 않는다. 300자 미만에 오류 문구(`찾을 수 없`·`오류`·`not found` 등)면 `unsupported/error_page`. BOM을 뗀 머리가 HTML(앞 공백·주석은 반복문으로 건너뜀, 닫히지 않은 주석에서 멈춤)이면 `html`, 그 밖의 마크업(`<` 뒤 영문자·`?`·`!`: XML·SVG·스크립트)은 `markup`, `{\rtf`는 `rtf`, JSON 모양(첫 글자 `{`·`[`이고 다음 글자가 `{`·`[`·`"`·`}`·`]`이거나, 배열 첫 값이 숫자·불리언·`null`이고 뒤에 쉼표가 오거나(`[1, 2]`) 그 값 하나로 끝나는(`[1]`) 경우. 파서는 돌리지 않음. `[1] 신청 방법`·`[안성시 공고] … [끝]`은 평문)은 `json`으로 모두 미지원(`<안내> …`처럼 `<` 뒤가 한글인 평문은 `text`). CP949 평문은 `unknown` |
| PDF(글자층) | 부분 | 쪽·줄 단위(`pdftotext -layout`). 표 칸 구조는 복원하지 않아 표 머리글이 이웃한 줄로 나뉜다. 가로 쪽의 2단·모아찍기는 `pdftotext -bbox` 단어 상자에서 가운데(35~65%) 8pt 세로띠에 걸치는 단어가 없고(글 영역 위쪽 25% 안의 걸친 제목은 단어 10%까지 허용) 양쪽 단어가 각각 25% 이상이면, `-x/-y/-W/-H` 잘라내기로 걸친 제목(위치에 `column` 없음) → 왼쪽 단 → 오른쪽 단 순서로 읽는다. 좌우 행이 80% 이상 같은 높이로 맞물리고 왼쪽 행이 대부분 3단어 이하면 2열 표(항목|값)로 보고 나누지 않는다. 3단 이상은 한 번만 나누고 세로 2단은 나누지 않는다 |
| 스캔 PDF·PNG·JPEG | 부분 | 쪽 번호 줄(`- 3 -`·`3/10`·`3쪽`·`3 페이지`·`Page 3`·`Page 3 of 10`, 블록에는 `page_furniture`)을 뺀 글자층에 한글·영문이 하나도 없는(`1`·`1쪽`만 있는 경우 포함) 쪽만 300dpi OCR(`kor+eng`, psm 6), 줄·신뢰도. 4천만 화소를 넘는 쪽은 해상도를 낮추고, CropBox 크기를 모르는 쪽은 OCR하지 않음(`page_size_unknown`). 앞 쪽과 그림이 똑같은 쪽은 다시 읽지 않는다(`stats.ocr_duplicate_pages`). 4천만 화소를 넘는 JPEG 그림은 PDF로 감싸 `pdftoppm`으로 상한에 맞춰 줄인 뒤 읽는다(`stats.images_shrunk`, 새 도구 없이). 선언 2억 화소를 넘는 JPEG, 점진(progressive) JPEG, 큰 PNG는 줄이지 않고 `image_pixel_limit` |
| DOCX | 지원 | 본문 문단·표 칸·내용 컨트롤. 숨김 글자·머리말·각주·주석 제외. 숨김(`w:vanish`)은 run에 직접 지정한 값이 있으면 그대로(절대값), 없으면 문서 기본값·단락 스타일(없으면 기본 단락 스타일)·문자 스타일(`w:rStyle`)의 `basedOn` 계층 중 하나라도 켜져 있으면 숨김이다. 스타일 안의 `false`는 물려받은 숨김을 풀지 않는다. Word는 스타일 안의 vanish를 켜고 끄는 전환으로 다뤄 두 번 켜면 다시 보이지만, 그 전환까지 따라 숨김을 풀면 숨긴 글자를 낼 수 있어 따르지 않는다(보이는 글자를 잃을 수는 있음). 표 스타일(`w:tblStyle`)이 숨김이면 그 표(안쪽 표 포함)의 글자도 숨김이다(run에 직접 지정한 `false`만 보임). 표 스타일의 조건부 서식(`tblStylePr`, 첫 행 등) 안 숨김은 보지 않는다(한계: 사람 검토 전제). 그림(`w:drawing`·`w:pict`·`w:object`)은 읽지 않고 `picture_text_unread`. 행 앞 생략 열(`gridBefore`)만큼 열 번호를 민다. 스타일로 매긴 목록 번호는 표시 못 함 |
| XLSX | 지원 | 셀 값(공유·인라인 문자열, 캐시된 수식 결과, 날짜·시각 서식). 셀의 명시 주소(`r="B7"`)를 우선한다. 행 번호는 셀을 내기 전에 그 행 전체의 명시 주소(행의 `r`, 칸의 `r`)로 정하고(주소 없음 → `B7` → 주소 없음이면 `A7`·`B7`·`C7`), 서로 충돌하면 그 행과 뒤따르는 주소 없는 행의 추정 위치를 `cell: null`로 비운다. 추정 주소가 같은 행의 명시 주소와 겹치면(주소 없는 값 → 명시 `A7`) 추정 칸만 `null`이다. 숨은 시트(`state` hidden·veryHidden), 숨긴 행(`row hidden`), 숨긴 열(`cols/col hidden`)의 값은 내지 않는다(숨긴 내용을 내지 않는다). 높이가 0인 행, 너비가 0인 열, `;;;` 표시 형식으로 숨긴 값은 판정하지 않아 그대로 나온다(한계: 사람 검토 전제). 시각은 초 단위로 반올림하고 서식대로 `HH:MM`·`HH:MM:SS`·분초(`mm:ss`, 내장 45·47)로 낸다. 병합 범위·수식 재계산 안 함 |
| ZIP 묶음(1단계) | 지원 | 안의 HWP·HWPX·HWPML·PDF·DOCX·XLSX를 하나씩 판독(평문·그림은 읽지 않음)(`entries`, 위치에 `entry`). 이름에 UTF-8 표시가 없으면 CP949로 읽는다. 중첩 ZIP(`zip_nested`)·실행 파일·매크로(`zip_executable`)·경로 탈출·암호·bzip2/lzma는 거부하고, 해제 총량·텍스트·블록 수 상한은 묶음 전체가 함께 쓴다. 묶음 안 그림은 OCR하지 않는다 |
| DOC·XLS·PPT(이진), PPTX | 미지원 | `unsupported`. 암호 걸린 DOCX·XLSX는 `encrypted` |

## 안전 상한

파일 50,000,000바이트, ZIP 항목 10,000개, 압축 해제 실제 읽기 총 200MiB(선언 크기는 믿지 않음), 항목·OLE 스트림 하나 64MiB, HWP 레코드 레벨 128·레코드 수 50만(실제 최대 약 1만), XML 부분 하나의 요소 수 50만(실제 최대 약 3만), 블록 20만 개·텍스트 2MiB, 부모가 받는 출력 64MiB, PDF 100쪽, OCR 쪽당 4천만 화소. 블록을 낼 때마다 시간 상한을 확인한다.

- XML: UTF-8만 받는다. (UTF-8 BOM·공백 뒤) ASCII `<`로 시작하지 않거나, 널 바이트가 있거나, 선언한 인코딩이 UTF-8이 아니면 파싱 전에 `xml_encoding`으로 거부한다(BOM 없는 UTF-16·UTF-7로 선언 검사를 피하는 경우). expat 처리기가 DOCTYPE·엔터티·외부 엔터티 선언에서 바로 멈추고(`xml_declaration`) 깊이 256을 넘으면 멈춘 뒤에야 나무를 만든다.
- OLE(CFB): FAT 섹터 수·DIFAT 섹터 수가 파일의 섹터 수보다 크거나, FAT·DIFAT 섹터 번호가 겹치거나, 사슬이 파일 밖을 가리키거나 순환하면 `ole_malformed`. DIFAT는 필요한 FAT 위치를 채우면 더 읽지 않는다. FAT·디렉터리·미니 FAT는 사슬 길이×섹터 크기를, 미니 스트림·일반 스트림은 선언 크기(파일·미니 스트림보다 크면 거부)를 **섹터를 모으기 전에** 압축 해제 총량에서 뺀다. 스트림은 선언 크기에 필요한 섹터까지만 따라간다. 저장소 깊이 32.
- 형식 판별(`sniff`)은 부모 프로세스의 대체 경로에서도 시간 상한 없이 돌므로 정규식 역추적이 없는 선형 검사만 쓴다(HTML 주석 건너뛰기는 반복문, JSON은 모양만). 판독기 정규식은 이웃한 수량자(`\s*\.?\s*`, `\d+\.?\d*` 등)를 두지 않는다. 시작 위치의 확정 서명(ZIP·OLE·PNG·JPEG·HWP3)을 먼저 보고, 앞에 잡음이 올 수 있는 `%PDF-`는 그다음 1KiB 안에서 찾는다(첫 항목이 PDF인 무압축 ZIP을 PDF로 오인하지 않게). 크기는 연 파일에서 먼저 확인하고 상한 안일 때만 읽는다.
- ZIP: 중앙 디렉터리가 깨지면(`ZipFile`이 열리지 않음) 문서 전체가 `zip_malformed`다. 항목 하나의 지역 머리·압축 데이터만 깨졌으면 사전 검사에서 그 항목만 기록하고(`stats.zip_unreadable_entries`, `zip_entry_unverified`, 상태 `partial`) 문서는 계속 읽는다. 그 항목은 검사 통과로 치지 않고, 다른 압축 프로그램이 풀 자리(지역 머리 길이로 잡은 자료 시작)의 앞 4바이트로 실행 파일 머리를 따로 본다. 그 항목이 그림이면 그 그림만 `pictures_unread_missing`, 본문 구역이면 그때 `zip_malformed`다. 앞 4KiB 검사를 통과한 뒤 끝까지 읽다가 드러난 손상(CRC·deflate)도 그림 항목이면 같은 집계·표시를 쓴다. 본문 XML(구역 등)이 끝까지 읽다가 깨지면 그 자리에서 `zip_malformed`로 멈추고(앞 본문은 남아 `partial`) `zip_unreadable_entries`·`zip_entry_unverified`는 붙지 않는다. ZIP 묶음은 읽지 못한 항목을 실행 파일인지 검사할 수 없으므로, 앞 검사에서든 항목을 끝까지 읽다가든 손상이 드러나면 묶음 전체를 `zip_malformed`로 거부하고 모든 항목을 블록 0개로 적는다. `ZipFile`을 만들기 전에 EOCD에서 항목 수와 중앙 디렉터리 크기(8MiB)를 검사하고, 중앙 디렉터리 레코드를 남은 항목 예산까지만 실제로 세어 선언과 맞는지 본다. zipfile과 같게 EOCD 바로 앞에 zip64 로케이터가 있으면 옛 EOCD 값과 상관없이 zip64 기록(EOCD−76)의 값을 쓴다. 항목 수 1만은 묶음 안 문서까지 함께 센다. 실행 파일 머리·`mimetype` 사전 검사로 푼 바이트(항목마다 4KiB)도 판독과 같은 해제 총량에서 뺀다. 묶음 안 문서의 매크로·실행 파일도 `zip_executable`로 묶음을 거부하고, 이때는 어느 항목의 블록도 반환·전송하지 않는다(항목 블록은 판정이 끝난 뒤 채택한다). 묶음 안에서 크기·예산 상한 때문에 끝까지 읽지 못한 항목은 그 항목만 `failed`(블록 0개)로 적고 `zip_entry_unverified`를 단다. 그 항목은 형식·매크로·중첩 ZIP 검사를 받지 못한 것이므로 묶음은 `partial`·`entry_incomplete`이고, 검사를 마친 다른 항목의 블록만 채택한다.
- ZIP 항목은 STORED·DEFLATED만 받는다(`zip_compression`). zipfile은 bzip2·lzma의 출력 크기를 제한하지 못해 4바이트 읽기에도 항목 전체가 풀리기 때문이다(수집 첨부 49개는 두 방식만 씀). 항목은 64KiB씩 풀면서 항목 상한·총량을 먼저 센 뒤 모으고, 깨진 deflate(`zlib.error`)는 `zip_malformed`다. pdftotext·tesseract 출력 파일도 상한(8MiB, 단어 상자 32MiB)까지만 읽고, 한 바이트 더 읽어 잘렸으면 마지막으로 다 읽은 줄까지만 쓰고 `partial`·`tool_output_limit`으로 남긴다. 외부 도구의 표준 출력·오류는 메모리가 아니라 임시 파일로 받는다. 실행 중에도, 그리고 도구가 끝난 직후에도 그 크기(각 1MiB)와 pdftotext 출력 파일 크기를 살펴 상한을 넘으면 도구를 끄고(디스크에 끝없이 쓰지 않게), 표준 출력·오류는 `tool_output_limit`으로 멈추며 출력 파일은 상한까지(다 읽은 줄까지) 읽는다. 다 읽은 줄을 쓰더라도 `tool_output_limit` 사유는 남는다(출력 파일이 짧아도). 출력 상한이 한 번이라도 걸리면(`stats.tool_output_truncated`) 뒤에 OCR 누락 등 다른 사유가 생겨도 최종 사유는 `tool_output_limit`이고, 못 읽은 쪽은 `unread_pages`에 남는다. 오류 출력은 앞 64KiB만 쓴다.
- HWP: 압축 본문은 전체 해제 총량과 스트림 하나 64MiB를 함께 지키고, DEFLATE가 끝까지 닫혔는지(`eof`)와 마지막 레코드가 스트림 끝에 정확히 맞는지 본다. OLE 사슬은 선언 크기에 필요한 섹터 다음 값이 사슬 끝(ENDOFCHAIN)이어야 한다.
- PDF OCR: `pdfinfo -box`의 CropBox로 쪽 크기를 재고(지수 표기 허용) `pdftoppm -cropbox`로 같은 상자를 그린다. 출력 픽셀은 `-scale-to-x`·`-scale-to-y`로 직접 정해, 두 도구가 상자를 다르게 해석해도 4천만 화소를 넘지 않는다. tesseract에는 계산한 dpi를 `--dpi`로 넘긴다. 
- 작업 파일: 묶음 속 PDF 사본, 문서에서 꺼낸 그림, 도구 출력은 원문 사본이므로 `data/private/reading-work/`(Git 제외) 아래 판독별 폴더에만 만든다. `MYAI_READING_WORK`로 바꿀 수 있지만 실제 경로(링크를 푼 경로)가 이 저장소의 `data/private`(worktree면 본 작업 트리의 것도) 아래가 아니면 폴더를 만들기 전에 `ValueError`로 거부한다. 일괄 판독의 출력 폴더도 같은 판정이다. `data` 또는 `data/private` 자체를 링크로 두면(자료를 다른 디스크에 두는 구성) 그 실제 위치가 기준이 된다(로컬 폴더 구성은 신뢰하는 입력으로 본다). 판독 동안 `tempfile` 기본 폴더를 그 폴더로 고정하고 도구에도 `TMPDIR`로 넘겨 시스템 임시 폴더로 대체되지 않으며, 끝나면 지운다.
- 그림 예산: 문서 안 그림은 본문 해제 총량과 따로 100MiB를 함께 쓴다. 반복(같은 BinData를 앞에서 OCR해 쓸 줄을 얻었을 때만. 실패했거나 쓸 줄이 없으면 다른 자리에서 다시 읽는다)·모델 없음·장수(20장)는 그림을 풀기 전에 판정하고, 그림 하나가 깨지거나 크거나 예산을 넘으면 그 그림만 `pictures_unread_missing`으로 두고 본문은 계속 읽는다.
- 격리: `read_isolated`는 `data/private/reading-work/` 아래 작업별 폴더를 만들어 `TMPDIR`·`MYAI_READING_WORK`로 넘기고, 프로세스 묶음을 먼저 끈 뒤 기다리고(macOS가 좀비 묶음에 내는 `PermissionError`도 받아 넘김) 별도 `finally`에서 지운다. 작업자가 결과 없이 끝나도 부모는 해시·서식 신호를 다시 계산하지 않는다. `python -I` 하위 프로세스를 새 세션으로 띄우고 파일 크기 256MiB·CPU 시간(상한+10초)·(Linux) 주소 공간 4GiB를 제한한다. 외부 도구는 새 세션을 만들지 않고 작업자와 같은 프로세스 묶음에서 돈다. 판독기는 시간 상한(기본 300초)에 스스로 멈춰 `partial`을 내고, 부모는 5초를 더 기다린 뒤 프로세스 묶음(pdftoppm·tesseract 포함)을 끈다. 부모는 출력을 줄 단위로 읽으며 64MiB·블록 수 상한을 넘으면 묶음을 끄고 `output_limit`으로 남긴다. 블록은 JSON 줄로 흘려보내므로 강제 종료돼도 받은 블록은 남는다. OCR 도구가 없으면 그 쪽만 `ocr_failed`로 두고 다음 쪽을 읽는다.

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
- 머리글 상자: 한 행짜리 표가 빈 칸을 빼고 `번호 | 제목` 두 칸뿐이면(`1 | 채용개요`, 간격용 빈 칸이 낀 `Ⅰ | | 사업개요`. `1 | 일반 | 5만 원` 같은 표 행은 아님), 또는 한 칸짜리 표가 짧은 `1. 제목`이면 그 번호를 본문 번호로 쓴다(점 없는 번호와 같은 이어짐 규칙). 번호가 건너뛰어 기각하면 `outline`을 비운다(앞 항을 물려받지 않음). PDF의 점 없는 번호(`1   중앙도서관`)는 다른 번호 항(`4.`) 아래에서는 표 연번으로 보고 본문 번호로 쓰지 않는다.
- 위치 추정 원칙: 인용 영역·붙임 목록·머리글 상자·표 연번·2단 좌표처럼 확정할 수 없는 곳은 `outline`·`x`·`y`를 비우고 표시(`quoted`·`attachment_list`·`table_like` 등)를 남긴다. 틀린 위치보다 빈 위치를 낸다. 비울 때는 그 줄만이 아니라 번호 맥락 자체를 끊어, 뒤 줄들도 다음 확실한 번호가 나올 때까지 앞 항을 물려받지 않는다: 신뢰도 60 미만 OCR 줄의 번호, 이어지지 않아 기각한 번호·머리글 상자, 다른 항 아래의 PDF 표 연번, 인용 구간에서 귀속을 확정할 수 없게 된 줄(공고 항인지 법령 호인지 모름·인용 안 저신뢰 OCR 번호·40블록 초과, 그동안 법령 번호를 공고 항으로 쌓지 않음), 닫히지 않은 붙임 목록. 표 칸·그림 블록도 같은 상태를 따른다. `Doc.reset()`(구역·문서·서식 경계)은 서식 구간(`form`)도 비우고, 서명란·자동 번호에서는 번호 맥락만 비운다(서식 안 서명란 뒤도 서식 구간).
- 숨김 판정이 다루는 유형: XLSX의 명시적 숨은 시트·숨긴 행·숨긴 열, DOCX의 `w:vanish`(run·문자·단락·표 스타일·문서 기본값), HWPX·HWP의 숨은 설명(`hiddenComment`·`tcmt`). 그 밖의 숨김(DOCX 조건부 표 스타일, XLSX 높이 0 행·너비 0 열·`;;;` 표시 형식, PDF에서 도형으로 덮은 글자 등)은 판정하지 않으므로 사람 검토를 전제로 한다.
- 이번에 하지 않은 것: ZIP `mimetype` 해제량 계상, 같은 그림을 여러 곳에서 쓸 때 매번 다시 푸는 것(OCR은 쓸 줄을 얻은 그림만 한 번), `unread_pages`의 긴 문서 범위 표기(앞 1,000쪽까지만), 짧은 공지를 오류 화면으로 보는 경우(`오류` 한 단어), HWPML CDATA 안 `&nbsp;` 치환, macOS에서 작업자 메모리 상한(`RLIMIT_AS`가 걸리지 않음: 운영 Linux·컨테이너에서 정할 일), PDF에서 불투명 도형으로 덮은 글자(`pdftotext`는 그린 순서를 보지 않아 덮인 글자도 낸다: 보이는 내용만 고르려면 렌더링 대조가 필요), CI에 poppler·tesseract 설치(없으면 해당 시험은 이유를 적고 건너뜀), 그림으로 채운 도형의 위치·채우기 방식 해석(지금은 위치 미상으로 표시만).
- 번호 체계 쌓기는 문서에 처음 나온 순서로 단계를 정한다. 법령처럼 `제N조 > ①항 > 1.호`인데 `①`이 조문 제목 줄 가운데에 있어 줄머리에 오지 않으면, 뒤 `②`가 `1.` 아래로 들어간다(`제N조`까지는 맞다).
- 표 칸(`table_cell`)의 번호는 날짜·`(사)`만 걸러 내고 이어짐은 보지 않는다(표 칸은 `outline`을 바꾸지 않는다).
- OCR 품질은 원본 해상도·배치에 따라 다르며 psm 6(한 덩어리)은 여러 단 배치에 약하다. 장식 상자를 `폐`·`El` 같은 글자로 읽기도 한다.
