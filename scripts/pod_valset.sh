#!/usr/bin/env bash
# GPU(포드)에서 검증셋 공고에 파이프라인을 돌려 원시 덤프를 뜬다 — 이후 판정 재생·채점은 로컬에서 GPU 없이 한다.
#   bash scripts/pod_valset.sh <변형> [nat650|enrich|twins|all]
# 필요: PPS_MODEL_DIR(가중치), PPS_EMBED_DIR(있으면). 입력은 이 저장소의 data/interim/valset_*.jsonl.gz.
# 산출: out/valset_<변형>_<셋>/raw.jsonl → 로컬 data/interim/dumps/<변형>_<셋>_raw.jsonl 로 내려받는다.
# 시간: 3.1초/건 기준 자연 650건 ≈ 34분 · 보강 480건 ≈ 25분 · 쌍둥이 1,026건 ≈ 53분 (+ 모델 로드 5분).
set -e
cd "$(dirname "$0")/.."
V="${1:?변형 이름}"; SET="${2:-all}"
TAG="${TAG:-$V}"; EXTRA="${EXTRA:-}"     # 같은 변형을 다른 실행 옵션으로(예: TAG=ec249_16k EXTRA="--max-chars 16000")
export PPS_DATA_DIR="${PPS_DATA_DIR:-data/raw/data}"
for s in nat650 enrich twins; do
  [ "$SET" != all ] && [ "$SET" != "$s" ] && continue
  out="out/valset_${TAG}_${s}"; mkdir -p "$out"
  PPS_OUTPUT_DIR="$out" python "variants/$V/script.py" $EXTRA --dump --input "data/interim/valset_${s}.jsonl.gz" 2>&1 | tee "$out/run.log" | grep -a "\[시간\]\|자가검증" || true
  echo "== $s → $out/raw.jsonl ($(wc -l < "$out/raw.jsonl") 건)"
done
