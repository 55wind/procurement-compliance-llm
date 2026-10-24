#!/usr/bin/env bash
# 검증셋 라벨링 실행기 — 라벨러 하나를 맡는다. 입력은 대회 배포 자료뿐(무라벨 풀·dev 문서·항목표·법령패키지), 웹 검색 없음.
#   bash scripts/run_valset_labels.sh codex      [시작 HH:MM]  GPT-6-SOL: dev 교정 200 → 자연 650 → 보강(여유분)
#   bash scripts/run_valset_labels.sh claude     [시작 HH:MM]  Claude Opus 5.5 보조(Pro) 계정: dev 교정 120 → 자연 650(G17 → G1)
#   bash scripts/run_valset_labels.sh claude-max [시작 HH:MM]  Claude Opus 5.5 주 계정(Max): 같은 일을 G1 → G17, 250건에서 멈춤
# Gemini(vertex)는 한도 창이 없어 실행기 없이 한 번에 돈다(full_label_dev_gemini · full_label_gemini).
# 라벨러마다 폴더가 따로다(dev 교정도 따로). 두 Claude 계정은 같은 폴더를 양 끝에서 채우고 서로 끝낸 공고를 건너뛴다.
# 사용 한도에 걸리면 60분 뒤 다시 시도한다(claude-max 는 이 대화와 한도를 공유하므로 재시도하지 않는다).
cd "$(dirname "$0")/.."
B="${1:?codex|claude|claude-max}"; START="${2:-}"
if [ -n "$START" ]; then
  now=$(date +%s); t=$(date -d "today $START" +%s); [ "$t" -lt "$now" ] && t=$(date -d "tomorrow $START" +%s)
  echo "$(date '+%F %T') $START 까지 대기"; sleep $((t - now))
fi
export PYTHONIOENCODING=utf-8
groups() { ls -d "$1"/G* 2>/dev/null | xargs -n1 basename | sort -V $2 | tr '\n' ',' | sed 's/,$//'; }
EXTRA=(); RETRY=1
case "$B" in
  codex)
    BK=codex; W=3
    STAGES=("data/interim/full_label_dev|D1,D2,D3,D4,D5" "data/interim/full_label|$(groups data/interim/full_label)"
            "data/interim/full_label_claude|$(groups data/interim/full_label_claude)") ;;
  claude)
    BK=claude; W=2
    STAGES=("data/interim/full_label_dev_claude|D1,D2,D3" "data/interim/full_label_claude_nat|$(groups data/interim/full_label_claude_nat -r)") ;;
  claude-max)
    BK=claude; W=3; RETRY=0; EXTRA=(--claude-config "$HOME/.claude" --max-calls 250)
    STAGES=("data/interim/full_label_dev_claude|D1,D2,D3" "data/interim/full_label_claude_nat|$(groups data/interim/full_label_claude_nat)") ;;
esac
while :; do
  hit=0
  for st in "${STAGES[@]}"; do
    base="${st%%|*}"; gs="${st#*|}"
    echo "$(date '+%F %T') [$B] $base $gs"
    out=$(python scripts/label_llm_full.py --backend "$BK" --base "$base" --groups "$gs" --workers $W "${EXTRA[@]}" 2>&1)
    echo "$out" | grep -v "^  PPS" | grep -v "건 중 0건 진행" | tail -6
    if echo "$out" | grep -q "사용 한도 도달"; then hit=1; break; fi
  done
  [ $hit = 0 ] && { echo "$(date '+%F %T') [$B] 완료"; break; }
  [ $RETRY = 0 ] && { echo "$(date '+%F %T') [$B] 한도·상한 도달 — 재시도 안 함"; break; }
  echo "$(date '+%F %T') [$B] 한도 — 60분 뒤 재시도"; sleep 3600
done
