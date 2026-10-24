# -*- coding: utf-8 -*-
"""검증셋 오류 판독표 — 한 항목에서 우리 판정과 합본 라벨이 어긋난 칸을 라벨러 근거·우리 근거와 나란히 찍는다.

    python scripts/err_list.py ec251 v7 [--pool data/interim/dumps/ec250_nat650_raw.jsonl] [--min-labelers 1] [--subset nat650]
FN = 라벨 1·우리 0, FP = 라벨 0·우리 1. 결함 찾기용(채점은 score_full_label.py).
"""
import argparse, glob, gzip, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402
import merge_labels as ML  # noqa: E402
import score_full_label as S  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("variant"); ap.add_argument("item")
    ap.add_argument("--pool", default=os.path.join(ROOT, "data", "interim", "dumps", "ec250_nat650_raw.jsonl"))
    ap.add_argument("--min-labelers", type=int, default=1)
    ap.add_argument("--subset", default="nat650")
    ap.add_argument("--only", default="", help="FN 또는 FP 만")
    a = ap.parse_args()
    v = a.item
    lab, _ = S.load_merged(a.min_labelers)
    keep = {json.loads(l)["id"] for l in gzip.open(os.path.join(ROOT, "data", "interim", f"valset_{a.subset}.jsonl.gz"), "rt", encoding="utf-8")}
    ev = {}
    for k in ("gpt", "claude"):
        for d in ML.SRC[k][1]:
            for p in glob.glob(os.path.join(d, "out_G*.jsonl")):
                for l in io.open(p, encoding="utf-8"):
                    try:
                        x = json.loads(l)
                    except Exception:
                        continue
                    if str(x.get("note", "")).startswith("ERROR") or ML.who(x.get("note")) != k:
                        continue
                    e = (x.get("evidence") or {}).get(v)
                    if e:
                        ev.setdefault(x["id"], {})[k] = e
    recs = S.load_records()
    rows = [r for r in (json.loads(l) for l in io.open(a.pool, encoding="utf-8")) if r["id"] in lab and r["id"] in keep]
    m = C.load_variant(a.variant)
    pred = S.replay(m, rows, {r["id"]: json.loads(json.dumps(recs[r["id"]])) for r in rows}, "")
    raw = {r["id"]: r for r in rows}
    n = {"FN": 0, "FP": 0}
    for i in sorted(pred):
        y = lab[i].get(v)
        if y is None:
            continue
        p = pred[i][v]["위반여부"]
        if y == p:
            continue
        kind = "FN" if y else "FP"
        if a.only and kind != a.only:
            continue
        n[kind] += 1
        mt = recs[i]["meta"]
        j = (raw[i].get("judgment") or {}).get(v) or {}
        print(f"■ {kind} {i} [{mt.get('소관구분')}/{mt.get('업무구분')}/{mt.get('계약방법')}/{mt.get('적용계약법')}/추정 {mt.get('입찰추정가격')}]")
        for k, e in (ev.get(i) or {}).items():
            print(f"   {k}: {str(e)[:220]}".replace(chr(10), " "))
        ours = pred[i][v].get("근거문구") or j.get("근거문구")
        print(f"   우리(모델 {j.get('위반여부')}→최종 {p}): {str(ours or '')[:220]}".replace(chr(10), " "))
    print(f"— {v}: FN {n['FN']} · FP {n['FP']}")


if __name__ == "__main__":
    main()
