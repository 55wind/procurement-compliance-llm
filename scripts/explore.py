"""배포 데이터 기초 통계 — 프롬프트 예산 설계에 필요한 숫자를 뽑는다.

    python scripts/explore.py                      # dev 기준
    python scripts/explore.py --input data/raw/train_unlabeled.jsonl.gz --limit 3000
"""

import argparse
import gzip
import json
import statistics as st
from collections import Counter
from pathlib import Path
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")


def load(path: Path, limit: int | None):
    op = gzip.open if path.suffix == ".gz" else open
    with op(path, "rt", encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            if limit and i >= limit:
                return
            line = line.strip()
            if line:
                yield json.loads(line)


def q(xs: list[int], p: float) -> int:
    return sorted(xs)[min(int(len(xs) * p), len(xs) - 1)]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="data/raw/dev.jsonl.gz")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--caps", default="4000,8000,12000,16000,24000,32000")
    args = ap.parse_args()

    recs = list(load(Path(args.input), args.limit))
    lens = [sum(len(d["text"]) for d in r["docs"]) for r in recs]
    ndocs = [len(r["docs"]) for r in recs]
    types = Counter(d["type"] for r in recs for d in r["docs"])
    dropped = sum(1 for r in recs if r.get("dropped_doc_counts"))
    incomplete = Counter(
        k for r in recs for k, v in (r.get("input_completeness") or {}).items() if not v
    )

    print(f"{args.input} — 공고 {len(recs)}건 · 문서 {sum(ndocs)}개")
    print(f"공고당 문서 수 : 중앙 {st.median(ndocs):.0f} · 최대 {max(ndocs)}")
    print(f"문서 type      : {dict(types)}")
    print(f"첨부 탈락 공고 : {dropped}건 ({dropped / len(recs):.1%})")
    print(f"완전관측 아님  : {dict(incomplete)}")

    print(f"\n공고당 총 글자수")
    for p in (0.5, 0.75, 0.9, 0.99):
        print(f"  p{int(p * 100):<3} {q(lens, p):>8,}")
    print(f"  max  {max(lens):>8,}")

    print(f"\n프롬프트 글자 상한별 커버리지")
    total = sum(lens)
    for cap in (int(c) for c in args.caps.split(",")):
        full = sum(1 for t in lens if t <= cap) / len(lens)
        kept = sum(min(t, cap) for t in lens) / total
        print(f"  max_chars={cap:>6,} : 전문 수용 {full:6.1%} · 글자 보존율 {kept:6.1%}")

    print("\nmeta 필드별 결측")
    fields = Counter()
    nulls, unfilled = Counter(), Counter()
    for r in recs:
        for k, v in (r.get("meta") or {}).items():
            fields[k] += 1
            if v is None:
                nulls[k] += 1
            elif v == "미입력":
                unfilled[k] += 1
    for k in fields:
        if nulls[k] or unfilled[k]:
            print(f"  {k:<16} null {nulls[k]:>4} · 미입력 {unfilled[k]:>4}")


if __name__ == "__main__":
    main()
