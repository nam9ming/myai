# 시험 자료 출처

## 첨부 근거 계약 예시(`citizen-attachment-*.json`)

`contracts/examples/`의 같은 이름 파일을 **그대로 복사**한 것이다. 내용을 고치지 않는다. 계약 예시가 바뀌면 다시 복사하고 아래 표의 SHA-256을 맞춘다. `python3 tool/verify_sources.py`가 네 파일을 모두 이 표의 값과 대조하고(값이 다르거나 표와 파일이 어긋나면 실패), 계약 예시가 같은 저장소에 있으면 그 파일과도 견준다.

- 출처: 브랜치 `contracts/attachment-evidence`(커밋 `2d7c2fb`)의 `contracts/examples/`, 계약 문서 `contracts/citizen-attachment-evidence.md`
- 복사한 날: 2026-12-05

| 파일 | 경우 | SHA-256 |
| --- | --- | --- |
| `citizen-attachment-namphung.json` | 남풍저수지 정상(첨부 1개 전체 확인, 제출처, 그 밖의 기간) | `092f4a849fc09d01a1496aa048838913593e18b8044ca360066b2d36707eab22` |
| `citizen-attachment-partial.json` | 일부 확인·열지 못함·미수신·공개 제한, 표 칸 근거 | `87d394c4f64e56cf2d27bd5bd835dfd98cc9466b28260ecaed0620a1cf293886` |
| `citizen-attachment-forms.json` | 공고문과 빈 서식, 장소와 방문 접수처 | `8f46bafdd1861fc62cbd822850aa0a8666e9c6aad5cb9bd4d5c47e5a20961470` |
| `citizen-attachment-conflict.json` | 정정 공고와 첨부의 마감일 충돌 | `3ab8055f046ce686b5765cb191b8be9c7a6635fa9ad5662d85e6bd5fb10e93ca` |

남풍저수지 예시는 실제 공개 공고와 첨부의 글자로 만든 **예시 응답**이고(운영 응답이 아니다), 나머지 셋은 합성 자료다. 개인정보는 없다.

계약 예시에 없는 상태(첨부 7개, 255자 파일명, 공개하지 않는 첨부만, 첨부 0개)는 `test/attachment_evidence_test.dart`가 위 예시를 시험 안에서 고쳐 만든 합성 자료로 확인한다. 파일로 두지 않는다.
