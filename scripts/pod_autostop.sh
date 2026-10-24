#!/usr/bin/env bash
# 포드(RunPod) 안에서 돌린다 — 작업이 끝나면 GRACE 분 뒤 포드를 **정지(stop)** 한다. 작업이 MAX 분을 넘기면 도중이어도 정지한다.
# 정지는 GPU 과금을 멈추고 /workspace 볼륨(모델·venv·결과)은 남긴다. 삭제(terminate)는 하지 않는다.
# GRACE 동안 로컬 세션이 결과를 내려받고 먼저 정지시킨다. 로컬 세션이 죽어도 GRACE 뒤에는 스스로 멈춘다.
#
#   setsid nohup bash scripts/pod_autostop.sh 30 240 bash scripts/pod_valset.sh ec249 all > /workspace/logs/valset.log 2>&1 &
#
# 포드 ID·키가 없으면(자동 정지 불가) 작업을 시작하지 않는다. 그래도 돌리려면 FORCE=1.
GRACE="${1:?GRACE 분}"; MAX="${2:?MAX 분}"; shift 2
DONE=/workspace/JOB_DONE
rm -f "$DONE"
stop_pod() {
  # runpodctl 은 포드 키를 못 쓴다(Unauthorized) — GraphQL podStop 을 Bearer 헤더로 직접 부른다(9/24 권한 확인: POD_NOT_FOUND 응답).
  echo "$(date '+%F %T') 포드 정지: $1"
  curl -s -X POST "https://api.runpod.io/graphql" -H "Content-Type: application/json" \
       -H "Authorization: Bearer $RUNPOD_API_KEY" \
       -d "{\"query\":\"mutation { podStop(input: {podId: \\\"$RUNPOD_POD_ID\\\"}) { id desiredStatus } }\"}"
  echo
}
# ssh 세션에는 RUNPOD_* 가 없고 컨테이너 시작 프로세스(PID 1) 환경에만 있다 — 거기서 읽어 온다.
if [ -z "$RUNPOD_POD_ID" ] && [ -r /proc/1/environ ]; then
  eval "$(tr '\0' '\n' < /proc/1/environ | grep -E '^RUNPOD_(POD_ID|API_KEY)=' | sed 's/^/export /')"
fi
if ! command -v curl >/dev/null || [ -z "$RUNPOD_POD_ID" ] || [ -z "$RUNPOD_API_KEY" ]; then
  echo "curl · RUNPOD_POD_ID · RUNPOD_API_KEY 중 없는 것이 있음 — 자동 정지 불가"
  [ "$FORCE" = 1 ] || exit 2
fi
( sleep $((MAX * 60)); stop_pod "MAX ${MAX}분 도달" ) &
echo "$(date '+%F %T') 작업 시작: $*"
"$@"; rc=$?
echo "$(date '+%F %T') 작업 종료 rc=$rc — ${GRACE}분 뒤 정지(그 사이 로컬이 결과를 내려받는다)"
echo "$rc" > "$DONE"
sleep $((GRACE * 60))
stop_pod "작업 종료 후 ${GRACE}분"
