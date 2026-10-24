#!/usr/bin/env bash
# 로컬에서 돈다 — 포드 덤프가 하나씩 끝날 때마다 내려받고, 전부 받아 개수가 맞으면 포드를 정지한다.
# 포드가 정지하면 /workspace 볼륨에 접근할 수 없으므로 **정지 전에 받는 것**이 이 스크립트의 목적이다.
# 포드 쪽 pod_autostop.sh 가 작업 종료 30분 뒤(늦어도 MAX) 스스로 정지하는 것은 안전망으로 남는다.
#   nohup bash scripts/pod_fetch_and_stop.sh root@<pod-ip> <ssh-port> > data/interim/dumps/_fetch.log 2>&1 &
cd "$(dirname "$0")/.."
H="${1:?user@host}"; P="${2:?port}"
SSH=(ssh -o ConnectTimeout=20 -o ServerAliveInterval=15 "$H" -p "$P" -i "$HOME/.ssh/id_ed25519")
SCP=(scp -o ConnectTimeout=20 -P "$P" -i "$HOME/.ssh/id_ed25519")
# 태그 · 셋 · 기대 건수
JOBS=("ec249|enrich|480" "ec249|twins|1026" "ec249_16k|nat650|650" "ec249_16k|enrich|480")
declare -A GOT
while :; do
  for j in "${JOBS[@]}"; do
    IFS='|' read -r tag set n <<< "$j"
    [ -n "${GOT[$tag$set]}" ] && continue
    remote="/workspace/orca/out/valset_${tag}_${set}"
    # 끝났다는 표지: run.log 에 자가검증 줄이 있고 raw.jsonl 이 기대 건수
    st=$("${SSH[@]}" "grep -a -c '자가검증' $remote/run.log 2>/dev/null; wc -l < $remote/raw.jsonl 2>/dev/null" 2>/dev/null | tr '\n' ' ')
    read -r ok lines <<< "$st"
    if [ "${ok:-0}" -ge 1 ] && [ "${lines:-0}" -ge "$n" ]; then
      dst="data/interim/dumps/${tag}_${set}_raw.jsonl"
      if "${SCP[@]}" "$H:$remote/raw.jsonl" "$dst" && [ "$(wc -l < "$dst")" -ge "$n" ]; then
        "${SCP[@]}" "$H:$remote/run.log" "data/interim/dumps/${tag}_${set}_run.log" 2>/dev/null
        GOT[$tag$set]=1; echo "$(date '+%F %T') 받음 $dst ($(wc -l < "$dst")건)"
      fi
    fi
  done
  if [ "${#GOT[@]}" -eq "${#JOBS[@]}" ]; then
    echo "$(date '+%F %T') 전부 받음 — 포드 정지 요청"
    "${SSH[@]}" 'eval "$(tr "\0" "\n" < /proc/1/environ | grep -E "^RUNPOD_(POD_ID|API_KEY)=" | sed "s/^/export /")"; curl -s -X POST https://api.runpod.io/graphql -H "Content-Type: application/json" -H "Authorization: Bearer $RUNPOD_API_KEY" -d "{\"query\":\"mutation { podStop(input: {podId: \\\"$RUNPOD_POD_ID\\\"}) { id desiredStatus } }\"}"'
    echo; echo "$(date '+%F %T') 정지 요청 끝"; exit 0
  fi
  # 포드가 이미 멈췄으면(자체 정지) 더 할 수 있는 일이 없다
  if ! "${SSH[@]}" true 2>/dev/null; then
    sleep 60
    "${SSH[@]}" true 2>/dev/null || { echo "$(date '+%F %T') 포드 접속 불가(이미 정지?) — 받은 것: ${!GOT[*]}"; exit 1; }
  fi
  sleep 120
done
