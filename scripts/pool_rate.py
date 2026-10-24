# -*- coding: utf-8 -*-
"""같은 덤프로 **dev 점수와 풀 예측률**을 한 번에 잰다 — 둘 다 모델 호출이 없어 잡음이 0이다.

왜 필요한가: dev 는 항목당 정답 6건으로 인위 구성돼 있고, 평가셋 1,853건은 풀과 같은 자연 분포다.
dev 에서 멀쩡해 보이는 항목이 풀에서 과다 예측이면(v18 5.3% vs dev 정답률 3.5%) 평가셋 정밀도가 깎인다.
채택 조건은 하나다 — **dev 정탐을 잃지 않으면서 풀 예측률이 dev 정답률 쪽으로 내려올 것**.

    python scripts/pool_rate.py --variant fast105
    python scripts/pool_rate.py --variant fast105 --patch scripts/patches/size_fulltext.py
"""
import argparse
import csv
import gzip
import importlib.util
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import replay as R  # noqa: E402

ITEMS = [f"v{i}" for i in range(1, 25)]
POOL_DUMP = os.path.join(ROOT, "data", "interim", "dumps", "fast95_sim1853_raw.jsonl")
DEV_DUMPS = [os.path.join(ROOT, "data", "interim", "dumps", f"{n}_dev_raw.jsonl")
             for n in ("f105v2a", "f105v2b")]


def load(variant, patch):
    m = R.load_module(variant)
    if patch:
        spec = importlib.util.spec_from_file_location("patch_mod", patch)
        pm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pm)
        pm.apply(m)
    return m


def pool_recs():
    ids = {json.loads(l)["id"] for l in io.open(POOL_DUMP, encoding="utf-8")}
    out = {}
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        if r["id"] in ids:
            out[r["id"]] = r
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", required=True)
    ap.add_argument("--patch", default=None)
    ap.add_argument("--items", default="", help="쉼표로 구분, 비우면 전부")
    a = ap.parse_args()
    watch = [v for v in a.items.split(",") if v] or ITEMS

    m = load(a.variant, a.patch)
    labels = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    truth = {v: sum(1 for r in labels.values() if r[v] == "1") / len(labels) for v in ITEMS}

    devrecs = {}
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        devrecs[r["id"]] = r
    macros, cells = [], {}
    for dump in DEV_DUMPS:
        pred = R.replay(m, dump, devrecs, use_raw=False)
        macro, rows = R.score(pred, labels)
        macros.append(macro)
        for v, f1, tp, fp, fn in rows:
            cells.setdefault(v, []).append((f1, tp, fp, fn))

    m2 = load(a.variant, a.patch)          # 풀 재생은 별도 인스턴스(메타 오염 방지)
    pool = R.replay(m2, POOL_DUMP, pool_recs(), use_raw=False)
    n = len(pool)
    rate = {v: sum(1 for c in pool.values() if c[v]["위반여부"] == 1) / n for v in ITEMS}

    print(f"dev macro {macros[0]:.4f} / {macros[1]:.4f}   (평균 {sum(macros) / 2:.4f})   풀 {n}건")
    print(f"{'항목':5s} {'dev F1(a/b)':>14s} {'TP':>3s} {'FP':>3s} {'풀예측':>7s} {'dev정답':>7s} {'배수':>6s}")
    for v in watch:
        (f1a, tpa, fpa, _), (f1b, tpb, fpb, _) = cells[v]
        mult = rate[v] / truth[v] if truth[v] else 0
        mark = "  ← 과다" if mult >= 1.4 else ("  ← 과소" if mult <= 0.5 else "")
        print(f"{v:5s} {f1a:6.3f}/{f1b:6.3f} {tpa:3d} {fpa:3d} {rate[v]:7.1%} {truth[v]:7.1%} {mult:6.2f}{mark}")


if __name__ == "__main__":
    main()
