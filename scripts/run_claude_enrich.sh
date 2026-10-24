#!/usr/bin/env bash
# 보강 480 에 Claude 라벨을 붙인다(Gemini 단독이던 셋에 두 번째·세 번째 의견) — Claude 전용 폴더(full_label_claude_enrich).
#   bash scripts/run_claude_enrich.sh max  [상한]      주 계정(Max, 이 대화와 한도 공유) — G18 → G29, 상한에서 멈춤
#   bash scripts/run_claude_enrich.sh sswind [대기 PID] 보조 계정 — 그 PID(자연 650 실행기)가 끝나면 G29 → G18, 한도 시 60분 재시도
cd "$(dirname "$0")/.."
export PYTHONIOENCODING=utf-8
BASE=data/interim/full_label_claude_enrich
gs() { ls -d $BASE/G* | xargs -n1 basename | sort -V $1 | tr '\n' ',' | sed 's/,$//'; }
if [ "$1" = max ]; then
  python scripts/label_llm_full.py --backend claude --claude-config "$HOME/.claude" --base $BASE --groups "$(gs)" --workers 3 --max-calls "${2:-150}" 2>&1 | grep -v "^  PPS" | tail -5
  exit 0
fi
[ -n "$2" ] && while kill -0 "$2" 2>/dev/null; do sleep 60; done
while :; do
  out=$(python scripts/label_llm_full.py --backend claude --base $BASE --groups "$(gs -r)" --workers 2 2>&1)
  echo "$out" | grep -v "^  PPS" | tail -5
  echo "$out" | grep -q "사용 한도 도달" || break
  echo "$(date '+%F %T') 한도 — 60분 뒤 재시도"; sleep 3600
done
