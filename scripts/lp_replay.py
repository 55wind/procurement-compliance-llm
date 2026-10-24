# -*- coding: utf-8 -*-
"""logprob 덤프(fast104lp --dump, PPS_LOGPROBS=K) 재생기 — 필드별 임계로 사실·판정을 다시 만들고 채점한다.

주최측 9/18(토크 417746): 같은 호출의 0·1 토큰 logprob 에 항목별로 미리 고정한 임계를 적용하는 것은
허용된 후처리이며, 임계는 dev 라벨로 정해도 된다(학습된 가중치·분류기는 불가, 평가 데이터로 갱신 불가).

  python scripts/lp_replay.py --variant fast104 --dump <dev raw.jsonl> --scan          # 필드별 임계 훑기
  python scripts/lp_replay.py --variant fast104 --dump <dev raw.jsonl> --set 중소기업요구=0.3,v1=0.7

임계 키: 사실조사·자격조사 불린 필드 이름(예: 소기업소상공인요구) 또는 묶음 항목(v1·v22·v23·v24 → "v1.위반여부").
"""
import argparse, copy, csv, gzip, importlib.util, io, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
_spec = importlib.util.spec_from_file_location("replay", os.path.join(ROOT, "scripts", "replay.py"))
rp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rp)
ITEMS = rp.ITEMS


def load_rows(path):
    return [json.loads(l) for l in io.open(path, encoding="utf-8")]


def apply_T(row, T):
    """임계 T 를 한 공고의 덤프에 적용한 사본."""
    r = copy.deepcopy(row)
    lf, lq, lg = r.get("lp_fact") or {}, r.get("lp_qual") or {}, r.get("lp_grp") or {}
    for src, lp in (("fact_raw", lf), ("qual_raw", lq)):
        obj = r.get(src)
        if not isinstance(obj, dict):
            continue
        for k, t in T.items():
            if k in lp and isinstance(obj.get(k), bool):
                obj[k] = lp[k] >= t
    j = r.get("judgment") or {}
    for k, t in T.items():
        if k.startswith("v") and f"{k}.위반여부" in lg and k in j:
            j[k] = dict(j[k], 위반여부=1 if lg[f"{k}.위반여부"] >= t else 0)
    return r


def replay_rows(m, rows, recs):
    out = {}
    for d in rows:
        rec = recs[d["id"]]
        meta = rec["meta"]
        judgment = {v: dict(c) for v, c in (d.get("judgment") or {}).items()}
        fact, qual = d.get("fact_raw"), d.get("qual_raw")
        if isinstance(fact, dict):
            fact = dict(fact)
            try:
                meta["_경쟁제품후보"] = m.compet_candidate(rec)
            except Exception:
                meta["_경쟁제품후보"] = None
            m.apply_section_veto(fact, rec)
            meta["_fact"] = fact
            judgment.update(m.fact_decide(fact, meta))
        if isinstance(qual, dict):
            qual = dict(qual)
            m.apply_section_veto_qual(qual, rec)
            judgment.update(m.qual_decide(qual, rec))
        out[d["id"]] = m.finalize(judgment, rec)
    return out


def load_dev():
    recs = {}
    for l in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(l)
        recs[r["id"]] = r
    labels = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    return recs, labels


def fields(rows):
    fs = {}
    for r in rows:
        for src in ("lp_fact", "lp_qual"):
            for k in (r.get(src) or {}):
                if "#" not in k and "." not in k:
                    fs.setdefault(k, set()).add(src)
        for k in (r.get("lp_grp") or {}):
            if k.endswith(".위반여부") and "#" not in k:
                fs.setdefault(k.split(".")[0], set()).add("lp_grp")
    return sorted(fs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="fast104")
    ap.add_argument("--dump", required=True)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--set", default="")
    a = ap.parse_args()
    recs0, labels = load_dev()
    rows = load_rows(a.dump)
    m = rp.load_module(a.variant)
    base_pred = replay_rows(m, rows, copy.deepcopy(recs0))
    base, brow = rp.score(base_pred, labels)
    print(f"기준(임계 없음) macro {base:.4f}")
    T = {}
    for kv in filter(None, a.set.split(",")):
        k, v = kv.split("=")
        T[k] = float(v)
    if T:
        pr = replay_rows(m, [apply_T(r, T) for r in rows], copy.deepcopy(recs0))
        sc, srow = rp.score(pr, labels)
        print(f"임계 {T} → macro {sc:.4f} ({sc - base:+.4f})")
        for (v, f0, *_), (_, f1, tp, fp, fn) in zip(brow, srow):
            if abs(f1 - f0) > 1e-9:
                print(f"   {v} {f0:.3f} → {f1:.3f}  TP {tp} FP {fp} FN {fn}")
    if a.scan:
        for f in fields(rows):
            best = None
            line = []
            for t in (0.05, 0.1, 0.2, 0.3, 0.4, 0.6, 0.7, 0.8, 0.9, 0.95):
                pr = replay_rows(m, [apply_T(r, {f: t}) for r in rows], copy.deepcopy(recs0))
                sc, _ = rp.score(pr, labels)
                line.append(f"{t}:{sc - base:+.4f}")
                if best is None or sc > best[1]:
                    best = (t, sc)
            print(f"{f:14s} 최선 t={best[0]} Δ{best[1] - base:+.4f} | " + " ".join(line))


if __name__ == "__main__":
    main()
