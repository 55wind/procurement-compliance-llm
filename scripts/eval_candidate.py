# -*- coding: utf-8 -*-
"""프롬프트 후보 판정 — 후보의 dev+자연650 합본 덤프를 기준판 덤프와 비교한다.

    python scripts/eval_candidate.py ec257 data/interim/dumps/ec257_devnat_raw.jsonl [--base ec256] [--items v1,v9]
기준판은 L40S 에서 뜬 ec250 덤프(dev·자연650, 프롬프트는 ec256 과 같다)를 재생한다.
dev = 주최측 라벨(항목별 tp/fp/fn · macro), 자연650 = 합본 라벨(두 라벨러 366건·전체, 신뢰 항목 macro).
GPU 실행 간 흔들림이 다른 항목에도 섞이므로 목표 항목을 따로 본다.
"""
import argparse, csv, gzip, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402
import score_full_label as S  # noqa: E402

ITEMS = [f"v{i}" for i in range(1, 25)]
D = os.path.join(ROOT, "data", "interim", "dumps")


def f1(tp, fp, fn):
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def dev_score(m, rows, recs, lab):
    pred = C.replay(m, rows, {k: json.loads(json.dumps(x)) for k, x in recs.items()})
    out = {}
    for v in ITEMS:
        tp = sum(1 for i in pred if pred[i][v]["위반여부"] == 1 and lab[i][v] == "1")
        fp = sum(1 for i in pred if pred[i][v]["위반여부"] == 1 and lab[i][v] != "1")
        fn = sum(1 for i in pred if pred[i][v]["위반여부"] == 0 and lab[i][v] == "1")
        out[v] = (f1(tp, fp, fn), tp, fp, fn)
    return out


def val_score(m, rows, recs, lab, trusted):
    pred = S.replay(m, rows, {r["id"]: json.loads(json.dumps(recs[r["id"]])) for r in rows}, "")
    out = {}
    for v in ITEMS:
        tp = fp = fn = 0
        for r in rows:
            y = lab.get(r["id"], {}).get(v)
            if y is None:
                continue
            p = pred[r["id"]][v]["위반여부"]
            tp += y and p; fp += (not y) and p; fn += y and (not p)
        out[v] = (f1(tp, fp, fn), tp, fp, fn)
    tr = [v for v in trusted if out[v][1] + out[v][3] > 0]
    return out, sum(out[v][0] for v in tr) / max(1, len(tr)), len(tr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cand"); ap.add_argument("dump")
    ap.add_argument("--base", default="ec256")
    ap.add_argument("--items", default="v1,v9")
    a = ap.parse_args()
    focus = a.items.split(",")
    rows = [json.loads(l) for l in io.open(a.dump, encoding="utf-8")]
    dev_rows = [r for r in rows if r["id"].startswith("PPS-DEV")]
    nat_rows = [r for r in rows if not r["id"].startswith("PPS-DEV")]
    base_dev = [json.loads(l) for l in io.open(os.path.join(D, "ec250_dev_raw.jsonl"), encoding="utf-8")]
    base_nat = [json.loads(l) for l in io.open(os.path.join(D, "ec250_nat650_raw.jsonl"), encoding="utf-8")]
    recs = {}
    for l in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(l); recs[r["id"]] = r
    lab = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    mb, mc = C.load_variant(a.base), C.load_variant(a.cand)
    db, dc = dev_score(mb, base_dev, recs, lab), dev_score(mc, dev_rows, recs, lab)
    print(f"dev(주최측) macro: {a.base} {sum(x[0] for x in db.values()) / 24:.4f} → {a.cand} {sum(x[0] for x in dc.values()) / 24:.4f}")
    for v in ITEMS:
        if db[v] != dc[v] or v in focus:
            print(f"   {v}: {db[v][0]:.3f}(tp{db[v][1]} fp{db[v][2]} fn{db[v][3]}) → {dc[v][0]:.3f}(tp{dc[v][1]} fp{dc[v][2]} fn{dc[v][3]})")
    precs = S.load_records()
    for mn in (2, 1):
        L, trusted = S.load_merged(mn)
        (ob, mb_, nb), (oc, mc_, nc) = val_score(mb, base_nat, precs, L, trusted), val_score(mc, nat_rows, precs, L, trusted)
        print(f"검증셋 라벨러≥{mn}: 신뢰 항목 macro({nb}) {mb_:.4f} → {mc_:.4f}")
        for v in focus:
            print(f"   {v}: {ob[v][0]:.3f}(tp{ob[v][1]} fp{ob[v][2]} fn{ob[v][3]}) → {oc[v][0]:.3f}(tp{oc[v][1]} fp{oc[v][2]} fn{oc[v][3]})")
    rl = [l for l in io.open(a.dump.replace("_raw.jsonl", "_run.log"), encoding="utf-8", errors="ignore") if '"건당_s"' in l] \
        if os.path.exists(a.dump.replace("_raw.jsonl", "_run.log")) else []
    if rl:
        import re
        x = re.search(r'"건당_s": ([0-9.]+)', rl[-1]); print(f"건당 {x.group(1)}초 (기준 L40S 3.07초)")


if __name__ == "__main__":
    main()
