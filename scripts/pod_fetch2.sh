#!/usr/bin/env bash
# 로컬 수거기(일반형) — 포드 결과 파일이 기대 줄 수에 닿으면 내려받고, 전부 받으면 포드를 정지한다.
#   bash scripts/pod_fetch2.sh user@host port "원격|로컬|최소줄" ...
cd "$(dirname "$0")/.."
H="$1"; P="$2"; shift 2
SSH=(ssh -o ConnectTimeout=20 -o ServerAliveInterval=15 "$H" -p "$P" -i "$HOME/.ssh/id_ed25519")
SCP=(scp -o ConnectTimeout=20 -P "$P" -i "$HOME/.ssh/id_ed25519")
declare -A GOT
while :; do
  for j in "$@"; do
    IFS='|' read -r rem loc n <<< "$j"
    [ -n "${GOT[$loc]}" ] && continue
    # 줄 수만 보면 안 된다 — 제출 CSV 는 중간에도 전체 행(미처리는 0)으로 미리 써 둔다(flush_csv).
    # 같은 폴더 run.log 에 최종 보고(자가검증) 줄이 찍힌 뒤에만 받는다.
    st=$("${SSH[@]}" "grep -a -c '자가검증' $(dirname $rem)/run.log 2>/dev/null; wc -l < $rem 2>/dev/null" 2>/dev/null | tr '
' ' ')
    read -r fin lines <<< "$st"
    if [ "${fin:-0}" -ge 1 ] && [ "${lines:-0}" -ge "$n" ] && "${SCP[@]}" "$H:$rem" "$loc" && [ "$(wc -l < "$loc")" -ge "$n" ]; then
      "${SCP[@]}" "$H:$(dirname $rem)/run.log" "${loc%.*}_run.log" 2>/dev/null
      GOT[$loc]=1; echo "$(date '+%F %T') 받음 $loc ($(wc -l < "$loc")줄)"
    fi
  done
  if [ "${#GOT[@]}" -eq "$#" ]; then
    echo "$(date '+%F %T') 전부 받음 — 포드 정지 요청"
    "${SSH[@]}" 'eval "$(tr "\0" "\n" < /proc/1/environ | grep -E "^RUNPOD_(POD_ID|API_KEY)=" | sed "s/^/export /")"; curl -s -X POST https://api.runpod.io/graphql -H "Content-Type: application/json" -H "Authorization: Bearer $RUNPOD_API_KEY" -d "{\"query\":\"mutation { podStop(input: {podId: \\\"$RUNPOD_POD_ID\\\"}) { id desiredStatus } }\"}"'
    echo; echo "$(date '+%F %T') 정지 요청 끝"; exit 0
  fi
  if ! "${SSH[@]}" true 2>/dev/null; then
    sleep 60; "${SSH[@]}" true 2>/dev/null || { echo "$(date '+%F %T') 포드 접속 불가(이미 정지?) — 받은 것: ${!GOT[*]}"; exit 1; }
  fi
  sleep 120
done
