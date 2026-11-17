#!/usr/bin/env bash
#SBATCH --job-name=yeogi-scenarios-100
#SBATCH --cpus-per-task=2
#SBATCH --mem=3G
#SBATCH --time=00:20:00
#SBATCH --output=.runtime/scenarios-100-%j.log
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:?}"
source scripts/cehub-env.sh
umask 077
export MYAI_PLAYWRIGHT_MODULE="$MYAI_ROOT/.runtime/browser-tools/node_modules/playwright"
export PLAYWRIGHT_BROWSERS_PATH="$MYAI_ROOT/.runtime/browsers"
export PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64
mkdir -p evaluation/private/scenarios-100
# 커밋한 검증 도구·입력을 동결한다. 기존 작업 폴더나 공개 앱은 바꾸지 않는다.
MYAI_SCENARIO_SOURCE=$(mktemp -d "$MYAI_ROOT/.runtime/scenario-source-$SLURM_JOB_ID-XXXXXX")
export MYAI_SCENARIO_COMMIT=$(git rev-parse HEAD)
git archive "$MYAI_SCENARIO_COMMIT" evaluation/scenarios-100 | tar -x -C "$MYAI_SCENARIO_SOURCE"
MYAI_SCENARIO_OUTPUT="$MYAI_ROOT/evaluation/private/scenarios-100/run-$SLURM_JOB_ID"
# 결과 경로는 실제 저장소 아래에 두고, 도구는 동결된 복사본을 실행한다.
export MYAI_SCENARIO_REPO="$MYAI_ROOT"
set +e
node "$MYAI_SCENARIO_SOURCE/evaluation/scenarios-100/run.cjs" "$MYAI_SCENARIO_OUTPUT" "${MYAI_SCENARIO_IDS:-}"
MYAI_SCENARIO_EXIT=$?
set -e
python "$MYAI_SCENARIO_SOURCE/evaluation/scenarios-100/manage.py" --results "$MYAI_SCENARIO_OUTPUT/run.json"
exit "$MYAI_SCENARIO_EXIT"
