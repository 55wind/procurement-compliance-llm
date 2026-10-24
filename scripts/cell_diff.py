# -*- coding: utf-8 -*-
"""두 변형을 **같은 덤프**로 재생해 dev 점수와 풀에서 바뀌는 칸을 한 번에 낸다(모델 호출 0, 잡음 0).

전이 조건(fast220 LB 로 확인): dev 무손실 + 풀에서 실제로 바뀌는 칸. 바뀌는 칸은 --show 로 근거와 함께
찍어 **직접 판독**한다 — 재생 점수가 같아도 잘못된 제거가 섞여 있을 수 있다.

    python scripts/cell_diff.py fast241 fast242
    python scripts/cell_diff.py fast241 fast242 --pool data/interim/dumps/fast241_sim1853_raw.jsonl --show v18
"""
import argparse
import io
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402
import gzip  # noqa: E402

ITEMS = [f"v{i}" for i in range(1, 25)]


def stratum(m):
    """계약방법 × 금액대. dev(=평가셋과 같은 구성)와 풀(자연 분포)의 비율이 층마다 다르다(수의계약 1억 미만
    dev 17% · 풀 42%). 풀에서 바뀐 칸을 **dev 구성으로 환산**해 평가셋에서의 무게를 가늠한다."""
    try:
        a = float(m.get("배정예산금액") or 0)
    except Exception:
        a = 0
    b = "무" if a <= 0 else ("<1억" if a < 1e8 else ("1억~고시" if a < 2.3e8 else "고시~"))
    return (m.get("계약방법"), b)


DEF_POOL = os.path.join(ROOT, "data", "interim", "dumps", "fast95_sim1853_raw.jsonl")


def per_item(pred, labels):
    out = {}
    for v in ITEMS:
        tp = fp = fn = 0
        for i, lab in labels.items():
            y, p = lab[v] == "1", pred[i][v]["위반여부"] == 1
            tp += y and p
            fp += (not y) and p
            fn += y and (not p)
        f = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
        out[v] = (f, tp, fp, fn)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--pool", default=DEF_POOL)
    ap.add_argument("--show", default="", help="바뀐 칸을 근거와 함께 찍을 항목(쉼표), all 이면 전부")
    ap.add_argument("--no-dev", action="store_true")
    ap.add_argument("--patch", default="", help="b 에 얹을 scripts/patches/*.py (쉼표). a 와 b 를 같은 변형으로 두면 패치 효과만 본다")
    a = ap.parse_args()

    ma = C.load_variant(a.a)
    mb = C.load_variant(a.b)
    for p in [x for x in a.patch.split(",") if x]:
        C.load_patch(os.path.join(C.PATCH_DIR, p if p.endswith(".py") else p + ".py")).apply(mb)
    if not a.no_dev:
        dumps = C.read_dumps()
        recs, labels = C.read_dev()
        for n in C.DUMPS:
            pa, pb = per_item(C.replay(ma, dumps[n], recs), labels), per_item(C.replay(mb, dumps[n], recs), labels)
            sa, sb = sum(x[0] for x in pa.values()) / 24, sum(x[0] for x in pb.values()) / 24
            ch = [f"{v} {pa[v][0]:.3f}→{pb[v][0]:.3f}" for v in ITEMS if abs(pa[v][0] - pb[v][0]) > 1e-9]
            print(f"dev {n}: {a.a} {sa:.4f} → {a.b} {sb:.4f} (Δ{sb - sa:+.4f})  {' · '.join(ch)}")

    rows = [json.loads(l) for l in io.open(a.pool, encoding="utf-8")]
    ids = {r["id"] for r in rows}
    pool = {}
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        if r["id"] in ids:
            pool[r["id"]] = r
    rows = [r for r in rows if r["id"] in pool]
    qa = C.replay(ma, rows, pool)
    pool_b = {}
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        if r["id"] in ids:
            pool_b[r["id"]] = r
    qb = C.replay(mb, rows, pool_b)
    n = len(qa)
    from collections import Counter
    dcnt = Counter()
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        dcnt[stratum(json.loads(line)["meta"])] += 1
    pcnt = Counter(stratum(pool[i]["meta"]) for i in qa)
    nd = sum(dcnt.values())
    wt = {k: (dcnt[k] / nd) / (pcnt[k] / n) for k in pcnt}      # 풀 한 칸 → dev 구성 기준 무게
    show = set(ITEMS) if a.show == "all" else {v for v in a.show.split(",") if v}
    tot = 0
    print(f"\n풀 {n}건 ({os.path.basename(a.pool)})")
    for v in ITEMS:
        on = [i for i in qa if qa[i][v]["위반여부"] == 0 and qb[i][v]["위반여부"] == 1]
        off = [i for i in qa if qa[i][v]["위반여부"] == 1 and qb[i][v]["위반여부"] == 0]
        ra = sum(qa[i][v]["위반여부"] for i in qa) / n
        rb = sum(qb[i][v]["위반여부"] for i in qb) / n
        if on or off:
            tot += len(on) + len(off)
            w_on = sum(wt[stratum(pool[i]["meta"])] for i in on)
            w_off = sum(wt[stratum(pool[i]["meta"])] for i in off)
            print(f"  {v:4s} 켜짐 {len(on):3d} 꺼짐 {len(off):3d}   풀 예측률 {ra:.1%} → {rb:.1%}"
                  f"   dev구성 환산 켜짐 {w_on:5.1f} 꺼짐 {w_off:5.1f}")
        if v in show:
            for tag, lst, src in (("+", on, qb), ("-", off, qa)):
                for i in lst:
                    m = pool[i]["meta"]
                    ev = (src[i][v].get("근거문구") or "").replace("\n", " ")[:150]
                    print(f"    {tag} {i} [{m.get('업무구분')}/{m.get('계약방법')}/w{wt[stratum(m)]:.2f}] {ev}")
    print(f"  바뀐 칸 합계 {tot}")


if __name__ == "__main__":
    main()
