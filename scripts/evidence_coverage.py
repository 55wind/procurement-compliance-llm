"""프롬프트가 정답 근거를 실제로 담고 있는지 잰다.

글자 보존율은 프롬프트 길이를 정하는 지표로 쓸 수 없다. 버려지는 글자의 대부분은 판정에
쓰이지 않는 부분이기 때문이다. dev_labels의 근거 문구는 정답이 본문 어디에 있는지
알려주므로, "그 문구가 프롬프트 안에 들어왔는가"가 훨씬 직접적인 지표다.

한계: 근거 문구는 dev의 위반 153건 중 54건에만 채워져 있고, 부재탐지 5개 항목은 설계상
근거가 없다. 즉 이 지표는 "근거가 공고문에 명시된 항목"에 치우쳐 있다. 나머지 99건의
근거가 첨부에 있을 가능성은 이 지표로 확인되지 않는다.

    python scripts/evidence_coverage.py
    python scripts/evidence_coverage.py --script variants/recall/script.py
"""

import argparse
import gzip
import importlib.util
import json
import unicodedata
from collections import Counter
from pathlib import Path

import pandas as pd
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")


def load(path: str):
    spec = importlib.util.spec_from_file_location("pipeline", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default="submit/script.py")
    ap.add_argument("--input", default="data/raw/dev.jsonl.gz")
    ap.add_argument("--labels", default="data/raw/dev_labels.csv")
    ap.add_argument("--caps", default="4000,8000,12000,16000,20000,24000,32000,60000")
    args = ap.parse_args()

    pl = load(args.script)
    with gzip.open(args.input, "rt", encoding="utf-8") as fh:
        recs = {r["id"]: r for r in (pl.normalize(json.loads(l)) for l in fh if l.strip())}
    lab = pd.read_csv(args.labels, dtype=str, keep_default_na=False).set_index("id")

    quotes = []
    for rid, row in lab.iterrows():
        for i in range(1, 25):
            q = row[f"e{i}"].strip()
            if q and row[f"v{i}"] == "1":
                quotes.append((rid, f"v{i}", unicodedata.normalize("NFC", q)))

    n = len(quotes)
    print(f"{args.script}")
    print(f"정답 근거 문구 {n}건 · 공고 {len({q[0] for q in quotes})}건")

    missing_src = [(r, i) for r, i, q in quotes if q not in pl.full_text(recs[r])]
    if missing_src:
        print(f"주의: 원문에서 못 찾은 근거 {len(missing_src)}건 — {missing_src[:3]}")

    where = Counter()
    for rid, _, q in quotes:
        for d in recs[rid]["docs"]:
            if q in d["text"]:
                where[d["type"]] += 1
                break
    print(f"근거가 실린 문서 종류: {dict(where)}")

    print(f"\n{'max_chars':>10}  {'근거 포함':>12}")
    for cap in (int(c) for c in args.caps.split(",")):
        hit = sum(1 for rid, _, q in quotes if q in pl.build_context(recs[rid], max_chars=cap))
        print(f"{cap:>10,}  {hit:>4}/{n}  ({hit / n:>4.0%})")

    print("\n공고문은 build_context가 항상 맨 앞에 넣으므로 상한을 낮춰도 잘 살아남는다.")
    print("상한을 올려서 얻는 것은 주로 첨부 문서이고, 그 효과는 이 지표로 다 안 보인다")
    print("(부재탐지 항목은 문서 전체를 봐야 '없음'을 판단할 수 있는데 근거 문구가 없다).")


if __name__ == "__main__":
    main()
