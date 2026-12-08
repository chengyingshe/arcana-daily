#!/usr/bin/env bash
set -euo pipefail
h=$(cd -- "$(dirname -- "$0")"; pwd)
cd "${V2104_EVIDENCE:-/home/ubuntu/tarot-v2104-evidence}"
export R6_EXECUTE=1 PYTHONDONTWRITEBYTECODE=1
bash "$h/gate.sh"
if [[ ! -e reveal-ruler-calibration.json ]]; then
 node "$h/mixed-sample-runner.cjs" "$h/reveal-calibration-cases.json" "$PWD/reveal-calibration" > reveal-calibration.run.log 2>&1
 python3 "$h/calibration.py" calibration
 node "$h/mixed-sample-runner.cjs" "$h/reveal-holdout-cases.json" "$PWD/reveal-holdout" > reveal-holdout.run.log 2>&1
 python3 "$h/calibration.py" holdout
fi
jq -e --arg fp "$(jq -r .fingerprint candidate-build.json)" '.ok and .complete and (.rows|length)==15 and .fingerprint==$fp' reveal-ruler-calibration.json >/dev/null
result=0
node "$h/mixed-gap.cjs" gap gap-17-mixed "$h/gap-17-mixed-cases.json" > gap-17-mixed.run.log 2>&1 || result=$?
if [[ -s gap-17-mixed.json ]]; then python3 "$h/summarize-gap.py" gap-17-mixed || result=$?; fi
exit "$result"
