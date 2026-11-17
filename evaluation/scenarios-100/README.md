# 여기:it 100개 시나리오 검증

대상은 업무지시서에 적힌 [여기:it 웹 시제품](https://yeogi-it-neighborhood.kmnam001.chatgpt.site/)이다. 로컬 CEHUB 지도 앱의 기존 Flutter 시험 81개와 별도 집계한다. 앱 코드·계약·운영 배포를 변경하지 않는다.

## 구성과 한계

- 총 100개: AI 핵심 초안 S001·S011·S021과 AI 확장 97개. 가상 이용 목적·상황 100개이며 실제 100명·100에이전트의 독립 평가가 아니다.
- 자동 실행 대상 94개, 시제품 미지원 4개, 준비 데이터 부족 1개, 수동 스크린리더 확인 1개다.
- 사람 작성 핵심 원본·팀장 검토·정답 검토는 제공되지 않았다. 모든 항목의 사람 검토 상태는 pending이다. AI가 사람 작성분을 대신 작성했다고 표시하지 않는다.
- 모든 공지는 합성 예시이며 시제품의 기준일은 2026-11-16으로 고정돼 있다. 실제 신청·지원금·행사·교통 안내의 사실성을 입증하지 않는다.
- 기대 ID·날짜·금액은 원시 합성 입력을 읽어 명시했다. 시제품의 계산 함수를 정답 생성에 재사용하지 않는다. 정책 해석과 의미적 중복은 사람 검토가 필요하다.

## 파일

| 파일 | 내용 |
| --- | --- |
| [scenarios.md](scenarios.md) | 100개 관점·목적·조건·조작·기대 결과 열람 |
| [scenarios.csv](scenarios.csv) | Excel용 UTF-8 BOM CSV, 100행 |
| [scenarios.json](scenarios.json) | 추적 가능한 원본 입력과 실행 단언 |
| [reference.json](reference.json) | 관측한 원격 자산 SHA-256·원시 입력 근거 |
| [generation-record.md](generation-record.md) | 사용자 요청·생성 조건·모델 표기·사람 검토 한계 |
| [run.cjs](run.cjs) | 기존 Playwright/Chromium을 사용하는 실행기 |
| [manage.py](manage.py) | 표준 라이브러리 기반 무결성 검사·내보내기·보고서 |

## 검증·실행

저장소 루트에서 구조 검사를 실행한다. 이 명령은 브라우저 검증 결과를 만들지 않는다.

```bash
python3 evaluation/scenarios-100/manage.py --self-test --export
node --check evaluation/scenarios-100/run.cjs
bash -n scripts/cehub-scenarios-100.sbatch
```

CEHUB에는 `.runtime/browser-tools/node_modules/playwright`와 `.runtime/browsers`가 이미 설치되어 있어야 한다. 새 의존성·AI API·sudo·Docker는 사용하지 않는다. 외부 사이트 접속은 작업 노드에서 확인됐다. 먼저 일부 항목으로 실행 방식을 확인하고 전체 실행한다.

```bash
# 커밋한 현재 검증 도구·입력을 사용한다. 새 작업 번호마다 결과가 분리된다.
MYAI_SCENARIO_IDS=S001,S011,S021,S033,S086 \
  /usr/local/bin/cehub-slurm sbatch --export=ALL scripts/cehub-scenarios-100.sbatch

/usr/local/bin/cehub-slurm sbatch scripts/cehub-scenarios-100.sbatch
/usr/local/bin/cehub-slurm squeue -u "$USER"
/usr/local/bin/cehub-slurm sacct -j JOB_ID --format=JobID,State,ExitCode
```

결과는 Git 제외 `evaluation/private/scenarios-100/run-JOB_ID/`에 저장한다. `run.json`은 항목별 실제 관찰값·시각·검증 코드 커밋·원격 자산 hash·실행 여부·오류를 기록한다. `report.md`와 `results.csv`는 동일 기록을 집계하고 `screenshots/Sxxx.png`에 항목별 화면을 둔다. 시작·종료 자산 hash가 다르면 통과 판정을 보류한다. 미실행 원인을 통과로 바꾸지 않는다. 실패 또는 인프라 오류가 있으면 작업 종료 코드는 1이다.

매 항목은 독립 Chromium context와 로컬 저장소로 실행한다. 위치 허용은 가상 좌표, 시간 초과·API 미지원·저장 차단은 명시한 브라우저 API 스텁이다. 위치 거부는 미승인 headless Chromium 권한이다. 실제 기기 GPS·브라우저 권한창 사용성은 확인하지 않는다. 원격 코드·서버 데이터는 수정하지 않는다. 항목 간 자동 재시도는 하지 않아 최초 실패를 보존한다.

실패를 다시 확인할 때 해당 ID만 선택해 새 작업을 제출한다. 원래 결과를 덮어쓰지 말고 최초 실행 작업 번호와 재검증 번호를 함께 기록한다. 정답 자체가 잘못된 경우 입력 수정 이유를 커밋하고 재실행하며 제품 수정 후 재검증과 구분한다. 원격 자산이 변경되면 해당 입력·명세를 다시 읽어 기대 결과를 검토한 뒤 reference를 갱신한다. hash만 바꿔 통과시키지 않는다.

## 완료를 위해 남은 일

사람이 직접 쓴 핵심 1~3개와 선정 이유·팀장 검토 기록을 받아 총수 100개를 유지해 초안을 교체해야 한다. 전체 기대 결과를 사람 검토하고 수동·차단 항목을 해소해야 한다. 결함 담당자 배정, 수정, 수정 후 재검증 결과도 별도로 남겨야 한다. 실제 실행 결과가 일부 통과해도 이 업무 전체가 완료된 것으로 표시하지 않는다.
