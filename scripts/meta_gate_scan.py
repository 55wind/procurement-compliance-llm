# -*- coding: utf-8 -*-
"""메타 값으로 항목 적용 범위를 가르는 **게이트 후보**를 전수로 찾는다.

fast220 에서 통한 논리를 기계화한 것이다: v9 는 dev 정답 양성 6건이 전부 업무구분 '물품(내자)'인데
우리는 용역 공고에서도 v9 를 켜고 있었다. 게이트를 걸자 dev 는 한 칸도 안 움직이고 풀 예측률만
4.8% → 3.9% 로 내려갔고, LB 는 +0.0019(전이율 53%) 올랐다.

찾는 꼴: **dev 정답 양성이 어떤 메타 값 집합에 몰려 있는데, 우리 풀 예측은 그 밖에도 퍼져 있는 항목.**
- '몰려 있음'이 우연일 확률 = (그 값들이 풀에서 차지하는 비율)^(양성 수). 0.05 미만만 본다.
- '밖으로 새는 양' = 우리 풀 양성 중 그 값 집합 밖의 비율. 이게 클수록 이득이 크다.

    python scripts/meta_gate_scan.py
"""
import csv
import gzip
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402

ITEMS = [f"v{i}" for i in range(1, 25)]
FIELDS = ("업무구분", "계약방법", "낙찰방법", "적용계약법", "정보화사업여부",
          "지역제한여부", "업종제한여부", "재공고여부", "공동수급방식")
MIN_POS = 4          # dev 양성이 이보다 적으면 판단하지 않는다
MAX_CHANCE = 0.05    # 우연히 몰릴 확률 상한
MIN_LEAK = 0.10      # 풀 예측의 10% 이상이 밖으로 새야 후보


def val(meta, f):
    v = meta.get(f)
    return "∅" if v is None else str(v).strip()


def main():
    labels = {r["id"]: r for r in csv.DictReader(
        io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    dev = {}
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        dev[r["id"]] = r

    ids = {json.loads(l)["id"] for l in io.open(
        os.path.join(ROOT, "data", "interim", "dumps", "fast95_sim1853_raw.jsonl"), encoding="utf-8")}
    pool = {}
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        if r["id"] in ids:
            pool[r["id"]] = r

    base_var = os.environ.get("BASE", "fast220")
    b = C.Bench(base_var)
    m = C.load_variant(base_var)
    pred = C.replay(m, [json.loads(l) for l in io.open(
        os.path.join(ROOT, "data", "interim", "dumps", "fast95_sim1853_raw.jsonl"), encoding="utf-8")], pool)
    print(f"기준 fast220 재생: {b.run(())[0]:.4f}/{b.run(())[1]:.4f} · 풀 {len(pred)}건\n")

    rows = []
    for v in ITEMS:
        pos_ids = [i for i, l in labels.items() if l[v] == "1"]
        if len(pos_ids) < MIN_POS:
            continue
        hit_ids = [i for i, c in pred.items() if c[v]["위반여부"] == 1]
        if not hit_ids:
            continue
        for f in FIELDS:
            seen = {val(dev[i]["meta"], f) for i in pos_ids}
            share = sum(1 for r in pool.values() if val(r["meta"], f) in seen) / len(pool)
            if share >= 0.999:
                continue
            chance = share ** len(pos_ids)
            leak = sum(1 for i in hit_ids if val(pool[i]["meta"], f) not in seen) / len(hit_ids)
            if chance <= MAX_CHANCE and leak >= MIN_LEAK:
                rows.append((leak, chance, v, f, sorted(seen), len(hit_ids)))
    rows.sort(reverse=True)
    print(f"{'항목':5s} {'메타 필드':10s} {'새는 비율':>8s} {'우연확률':>8s} {'풀양성':>6s}  dev 양성이 몰린 값")
    for leak, chance, v, f, seen, n in rows:
        vals = ", ".join(x[:18] for x in seen)[:70]
        print(f"{v:5s} {f:10s} {leak:8.1%} {chance:8.3f} {n:6d}  {vals}")
    if not rows:
        print("후보 없음")


if __name__ == "__main__":
    main()
