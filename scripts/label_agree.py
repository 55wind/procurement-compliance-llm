# -*- coding: utf-8 -*-
"""LLM 라벨이 dev 정답과 항목별로 얼마나 맞는가 — 라벨러를 계측기로 쓸 수 있는 항목을 가린다.

라벨러 자체를 '제출물'처럼 채점한다(정답 = dev_labels.csv, 예측 = LLM 라벨). 항목 F1 이 높은 항목만
무라벨 검증셋에서 믿는다. 추가로 우리 제출 출력(--sub)이 있으면 같은 공고에서 **라벨러와 우리가 어긋나는
셀**의 정답 편을 센다: 어긋날 때 라벨러가 맞는 비율이 높아야 계측기로 쓸 수 있다.

사용: python scripts/label_agree.py data/labels/dev_astra [--sub path/to/submission.csv]
"""
import argparse, csv, glob, io, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = [f"v{i}" for i in range(1, 25)]


def f1(tp, fp, fn):
    return 0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("label_dir")
    ap.add_argument("--sub", default=None)
    a = ap.parse_args()
    gold = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data/raw/dev_labels.csv"), encoding="utf-8-sig"))}
    lab = {}
    for p in glob.glob(os.path.join(a.label_dir, "*.json")):
        name = os.path.basename(p)[:-5]
        if name.startswith("_") or name == "run_meta":
            continue
        lab[name] = json.load(io.open(p, encoding="utf-8"))
    ids = [i for i in lab if i in gold]
    sub = {r["id"]: r for r in csv.DictReader(io.open(a.sub, encoding="utf-8-sig"))} if a.sub else None
    print(f"라벨 {len(lab)}건 · dev 정답과 겹침 {len(ids)}건")
    hdr = f"{'항목':>4} {'라벨러 TP FP FN':>16} {'F1':>6}"
    if sub:
        hdr += f" | {'우리 F1':>7} | {'어긋난 셀':>8} {'라벨러가 맞음':>12}"
    print(hdr)
    ml = mo = 0.0
    for v in ITEMS:
        tp = fp = fn = 0; otp = ofp = ofn = 0; dis = lr = 0
        for i in ids:
            t = gold[i][v] == "1"; p = lab[i][v]["위반"] == 1
            tp += p and t; fp += p and not t; fn += t and not p
            if sub:
                o = sub.get(i, {}).get(v) == "1"
                otp += o and t; ofp += o and not t; ofn += t and not o
                if o != p:
                    dis += 1; lr += (p == t)
        ml += f1(tp, fp, fn)
        line = f"{v:>4} {tp:5d}{fp:5d}{fn:5d}  {f1(tp, fp, fn):6.3f}"
        if sub:
            mo += f1(otp, ofp, ofn)
            line += f" | {f1(otp, ofp, ofn):7.3f} | {dis:8d} {lr:12d}"
        print(line)
    print(f"라벨러 macro {ml/24:.4f}" + (f" · 우리 macro {mo/24:.4f}" if sub else ""))


if __name__ == "__main__":
    main()
