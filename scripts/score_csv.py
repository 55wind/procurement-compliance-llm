# -*- coding: utf-8 -*-
"""제출 CSV(v1~v24)를 검증셋 합본 라벨로 채점한다 — --dump 가 없던 옛 판(table28·fast79 등)의 합격 시험용.

    python scripts/score_csv.py data/interim/dumps/accept_table28_sub.csv [...] [--subset nat650]
두 가지를 함께 낸다: (a) 라벨이 있는 공고 전체(라벨러 하나뿐이면 그 라벨), (b) 라벨러 둘 이상이 본 공고만.
macro 는 합본 신뢰 항목(dev 교정 F1 ≥ 0.8)과 24항목 둘 다.
"""
import argparse, csv, gzip, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = [f"v{i}" for i in range(1, 25)]


def f1(tp, fp, fn):
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csvs", nargs="+")
    ap.add_argument("--subset", default="nat650")
    a = ap.parse_args()
    d = json.load(io.open(os.path.join(ROOT, "data", "interim", "valset_labels.json"), encoding="utf-8"))
    lab, trusted = d["labels"], d["trusted"]
    keep = {json.loads(l)["id"] for l in gzip.open(os.path.join(ROOT, "data", "interim", f"valset_{a.subset}.jsonl.gz"), "rt", encoding="utf-8")}
    views = {"전체": [i for i in lab if i in keep], "2명이상": [i for i in lab if i in keep and len(lab[i]["by"]) >= 2]}
    print(f"신뢰 항목({len(trusted)}): {' '.join(trusted)} · 공고 전체 {len(views['전체'])} · 2명이상 {len(views['2명이상'])}")
    for p in a.csvs:
        pred = {r["id"]: {v: int(r[v]) for v in ITEMS} for r in csv.DictReader(io.open(p, encoding="utf-8"))}
        out = []
        for name, ids in views.items():
            ids = [i for i in ids if i in pred]
            sc, npos = {}, {}
            for v in ITEMS:
                tp = fp = fn = 0
                for i in ids:
                    y = lab[i]["labels"][v]
                    if y is None:
                        continue
                    q = pred[i][v]
                    tp += y and q; fp += (not y) and q; fn += y and (not q)
                sc[v] = f1(tp, fp, fn); npos[v] = tp + fn
            tr = [v for v in trusted if npos[v] > 0]      # 양성 0건 항목은 뺀다(score_full_label 과 같은 기준)
            out.append(f"{name}({len(ids)}) 신뢰{len(tr)} {sum(sc[v] for v in tr) / max(1, len(tr)):.4f} · 24항목 {sum(sc.values()) / 24:.4f}")
        print(f"{os.path.basename(p):32s} " + " | ".join(out))


if __name__ == "__main__":
    main()
