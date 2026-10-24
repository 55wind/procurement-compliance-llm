#!/usr/bin/env bash
# Claude Max(주 계정): 보강 실행기(인자 PID)가 끝나면 자연 650 의 남은 공고를 앞쪽(G1)부터 채운다.
# sswind 는 같은 폴더를 뒤쪽(G17)부터 채우므로 겹치지 않는다. 상한 없음 — 한도에 걸리면 멈춘다(사용자가 초기화).
cd "$(dirname "$0")/.."
export PYTHONIOENCODING=utf-8
[ -n "$1" ] && while kill -0 "$1" 2>/dev/null; do sleep 30; done
BASE=data/interim/full_label_claude_nat
G=$(ls -d $BASE/G* | xargs -n1 basename | sort -V | tr '\n' ',' | sed 's/,$//')
echo "$(date '+%F %T') 자연 650 시작 $G"
python scripts/label_llm_full.py --backend claude --claude-config "$HOME/.claude" --base $BASE --groups "$G" --workers 3 2>&1 | grep -v "^  PPS" | tail -5
echo "$(date '+%F %T') 끝"
