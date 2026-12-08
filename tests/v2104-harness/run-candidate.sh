#!/usr/bin/env bash
set -euo pipefail
h=$(cd -- "$(dirname -- "$0")"; pwd); repo=$(cd "$h/../.."; pwd)
e="${V2104_EVIDENCE:-/home/ubuntu/tarot-v2104-evidence}"
report=/home/ubuntu/tarot-report-v2104.md
note(){ printf '\n- %s %s\n' "$(date -Is)" "$*" | tee -a "$e/progress.md" "$report" "/home/ubuntu/tarot-v2104-evidence/status.txt"; }
cd "$e"
exec 5>>/home/ubuntu/tarot-v2104-evidence/candidate-run.lock
flock -n 5 || exit 75
# Observe the existing lock without taking it while a holder or waiter is present.
lock_state(){ local inode; inode=$(stat -c %i /tmp/maxime-deploy.lock) || return; awk -v i="$inode" '$0 ~ ":" i " " && /FLOCK/ {print}' /proc/locks; }
for ((tick=0;tick<180;tick++)); do
 busy=$(lock_state)
 if [[ -z "$busy" ]] && bash "$h/gate.sh"; then
  exec 6<>/tmp/maxime-deploy.lock
  if flock -n 6; then
   if bash "$h/gate.sh"; then break; fi
   flock -u 6
  fi
 fi
 printf 'heartbeat %s deploy_lock=%s MemAvailable=%sKiB\n' "$(date -Is)" "${busy:+held}" "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)"
 note '等待部署锁和资源门；候选栈尚未启动。'
 sleep 20
done
if ((tick==180)); then note '本轮等待到限；未启动、未运行门禁，下一步继续轮询。'; exit 75; fi
note '取得构建锁，开始构建独立候选；候选 HTTP/PG/Redis 分别为 loopback 4214/4215/4216。'
if ! (cd "$repo/frontend" && npm run build) > frontend-build.log 2>&1; then note '候选构建失败，见 frontend-build.log。'; exit 1; fi
python3 "$h/freeze-build.py"
flock -u 6
exec 6>&-
for port in 4214 4215 4216; do
 [[ -z $(ss -H -ltn "sport = :$port") ]] || { note "候选端口 $port 已占用，未启动。"; exit 75; }
done
if ! bash "$h/gate.sh"; then note '构建后资源门关闭；未启动候选。'; exit 75; fi
pg=tarot-v2104-resume2-pg; redis=tarot-v2104-resume2-redis
pg_id= redis_id= app_pid=
cleanup(){
 if [[ -n $app_pid ]]; then kill "$app_pid" 2>/dev/null || true; wait "$app_pid" 2>/dev/null || true; fi
 for id in "$redis_id" "$pg_id"; do if [[ -n $id ]]; then docker rm -f "$id" >/dev/null; fi; done
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
pg_id=$(docker run --pull=never -d --name "$pg" --label work=tarot-v2104-resume2 -p 127.0.0.1:4215:5432 -e POSTGRES_USER=tarot_candidate -e POSTGRES_PASSWORD=local_fixture_only -e POSTGRES_DB=tarot_candidate postgres:16-alpine)
redis_id=$(docker run --pull=never -d --name "$redis" --label work=tarot-v2104-resume2 -p 127.0.0.1:4216:6379 redis:7-alpine)
for _ in {1..30}; do docker exec "$pg_id" pg_isready -h 127.0.0.1 -U tarot_candidate -d tarot_candidate >/dev/null 2>&1 && break; sleep 1; done
mkdir -p "$e/candidate-data" "$e/pilot"
cd "$repo"
env -i HOME="$HOME" PATH="$PATH" PYTHONDONTWRITEBYTECODE=1 DATA_DIR="$e/candidate-data" DATABASE_URL=postgresql+asyncpg://tarot_candidate:local_fixture_only@127.0.0.1:4215/tarot_candidate REDIS_URL=redis://127.0.0.1:4216/0 JWT_SECRET_KEY="$(openssl rand -hex 32)" python3 -m uvicorn app.main:app --host 127.0.0.1 --port 4214 > "$e/candidate.log" 2>&1 &
app_pid=$!
cd "$e"
for _ in {1..30}; do curl -fsS http://127.0.0.1:4214/health > candidate-health.json 2>/dev/null && break; kill -0 "$app_pid" || break; sleep 1; done
if ! jq -e '.status=="ok"' candidate-health.json >/dev/null; then note '候选启动失败，见 candidate.log。'; exit 1; fi
export R6_EXECUTE=1 PYTHONDONTWRITEBYTECODE=1
note '候选 /health 200，开始浏览器单格排队。'
pilot_rc=0
(cd pilot; V2104_PILOT=1 bash "$h/serial-chain.sh" node "$h/navigation-matrix.cjs") > pilot/run.log 2>&1 || pilot_rc=$?
if ((pilot_rc != 0)); then
 note "试点执行异常 rc=$pilot_rc；见 pilot/run.log。"; exit "$pilot_rc"
fi
if jq -e '.executed==1 and .passed==1' pilot/navigation-matrix-summary.json >/dev/null; then
 note '候选已启动，导航单格通过。'
elif jq -e 'length==1 and .[0].observed!=null' pilot/nav-evidence/matrix.json >/dev/null; then
 note '单格已完成量测，但产品断言 FAIL；修复后重跑试点，不启动全量。'; exit 1
else
 note '单格未完成量测，先修适配；见 pilot/。'; exit 1
fi
run_gate(){
 local label=$1 rc=0; shift
 bash "$h/serial-chain.sh" "$@" > "$label.run.log" 2>&1 || rc=$?
 note "$label 执行退出码 $rc；详见 $label.run.log 与对应 JSON；不得仅凭退出码判通过。"
}
run_gate navigation node "$h/navigation-matrix.cjs"
run_gate chrome-parity bash "$h/run-parity.sh"
run_gate geometry node "$h/navigation-final-geometry.cjs"
run_gate billing bash "$h/run-billing-ui.sh"
run_gate gap17 bash "$h/run-gap17-replay.sh"
compliance_rc=0
python3 "$h/compliance-live.py" > compliance.run.log 2>&1 || compliance_rc=$?
note "合规复验退出码 $compliance_rc；见 compliance-summary.json。"
if jq -e '.executed==280 and .passed==280' navigation-matrix-summary.json >/dev/null 2>&1; then
 python3 "$h/navigation-pairs.py" > navigation-pairs.run.log 2>&1
fi
note '候选首轮诊断结束，下一步按 JSON 核对逐项成绩、合规与截图；未提交、打 tag 或部署。'
