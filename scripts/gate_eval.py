"""submit/script.py의 전제조건 게이트를 dev 라벨로 검증한다.

게이트는 오탐만 줄이는 장치다. 정답 양성을 하나라도 0으로 되돌리면 그 항목의 재현율이
그만큼 깎이고, Macro F1은 양성 클래스 F1의 평균이라 손실이 그대로 점수에 실린다.
그래서 이 스크립트가 보는 숫자는 하나다 — **죽인 양성이 0인가.**

    python scripts/gate_eval.py
    python scripts/gate_eval.py --input data/raw/dev.jsonl.gz
"""

import argparse
import gzip
import importlib.util
import json
import sys
from pathlib import Path

import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

BASELINE = Path("submit/script.py")


def load_pipeline():
    spec = importlib.util.spec_from_file_location("pipeline", BASELINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="data/raw/dev.jsonl.gz")
    ap.add_argument("--labels", default="data/raw/dev_labels.csv")
    args = ap.parse_args()

    pl = load_pipeline()

    with gzip.open(args.input, "rt", encoding="utf-8") as fh:
        recs = {r["id"]: r for r in (json.loads(l) for l in fh if l.strip())}
    lab = pd.read_csv(args.labels, dtype=str, keep_default_na=False).set_index("id")

    print(f"{len(lab)}건 · 게이트 {len(pl.GATES)}개: {', '.join(sorted(pl.GATES, key=lambda v: int(v[1:])))}\n")
    print(f"{'항목':>5} {'양성':>4} {'죽인양성':>8} {'음성차단':>12}")

    fatal = []
    for v in sorted(pl.GATES, key=lambda x: int(x[1:])):
        meta = None
        tp = fn = fp = tn = 0
        for rid, row in lab.iterrows():
            meta = recs[rid].get("meta") or {}
            # 모델이 1을 냈다고 가정하고 게이트만 통과시켜 본다.
            judgment = {x: {"위반여부": 1, "근거문구": None} for x in pl.ITEMS}
            pl.apply_gates(judgment, meta)
            passed = judgment[v]["위반여부"] == 1
            truth = row[v] == "1"
            tp += truth and passed
            fn += truth and not passed
            fp += (not truth) and passed
            tn += (not truth) and not passed
        rate = f"{tn:>3}/{tn + fp:<3} ({tn / (tn + fp):>3.0%})" if tn + fp else "-"
        mark = "  ← 양성 손실" if fn else ""
        print(f"{v:>5} {tp + fn:>4} {fn:>8} {rate:>12}{mark}")
        if fn:
            fatal.append((v, fn))

    print()
    if fatal:
        print("게이트가 정답 양성을 죽였다 — 해당 게이트를 제거하거나 조건을 넓힐 것:")
        for v, n in fatal:
            print(f"  {v}: {n}건")
        sys.exit(1)
    print("모든 게이트가 정답 양성을 보존한다.")
    print("주의: dev는 항목당 양성이 5~8건뿐이라 '0건 손실'의 통계적 근거는 약하다.")
    print("      게이트는 항목명이 적용 범위를 명시한 것(고시금액 구간·협상계약)에만 걸려 있다.")


if __name__ == "__main__":
    main()
