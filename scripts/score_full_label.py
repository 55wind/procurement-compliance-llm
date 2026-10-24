# -*- coding: utf-8 -*-
"""자연 공고 전항목 Claude 라벨(data/interim/full_label/out_G*.jsonl)로 변형을 채점한다.

    python scripts/score_full_label.py ec247 [fast220 ...] [--pool DUMP] [--split tune|hold|all] [--patch a,b]
tune = G1~G4, hold = G5~G8. 라벨은 주최측 라벨과 약 88% 일치(블라인드 시험)하므로 절대값이 아니라 **변형 간 비교**에 쓴다.
"""
import argparse, glob, io, json, os, re, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402

ITEMS = [f"v{i}" for i in range(1, 25)]


def _group_split(g):
    """tune = G1~G4 와 G9 이상 홀수 · hold = G5~G8 과 G10 이상 짝수."""
    return "tune" if g <= 4 or (g >= 9 and g % 2 == 1) else "hold"


def load_labels(split):
    lab = {}
    for p in sorted(glob.glob(os.path.join(ROOT, "data", "interim", "full_label", "out_G*.jsonl"))):
        g = int(re.search(r"out_G(\d+)", p).group(1))
        if split != "all" and _group_split(g) != split:
            continue
        for l in io.open(p, encoding="utf-8"):
            try:
                d = json.loads(l)
            except Exception:
                continue
            if str(d.get("note", "")).startswith("ERROR"):
                continue
            L = d.get("labels") or {}
            if len(L) < 24:
                continue
            lab[d["id"]] = {v: int(L.get(v, 0)) for v in ITEMS}
    return lab


def load_twins():
    """dev 쌍둥이 전파 라벨(scripts/build_valset.py) — 옮기지 못한 칸은 None(채점 제외)."""
    lab = {}
    for l in io.open(os.path.join(ROOT, "data", "interim", "valset_twins.jsonl"), encoding="utf-8"):
        d = json.loads(l)
        lab[d["id"]] = {v: d["labels"].get(v) for v in ITEMS}
    return lab


def load_merged(min_labelers=1):
    """라벨러들을 항목별 규칙으로 합친 라벨(scripts/merge_labels.py) — (라벨, 신뢰 항목).
    min_labelers=2 면 두 라벨러가 모두 본 공고만(9/24 합격 시험: 이 기준에서 table28<fast79<fast220 순서를 맞혔다)."""
    d = json.load(io.open(os.path.join(ROOT, "data", "interim", "valset_labels.json"), encoding="utf-8"))
    return {i: x["labels"] for i, x in d["labels"].items() if len(x["by"]) >= min_labelers}, d["trusted"]


def load_records():
    import gzip
    recs = {json.loads(l)["id"]: json.loads(l) for l in io.open(os.path.join(ROOT, "data", "interim", "pool1853.jsonl"), encoding="utf-8")}
    for name in ("valset_enrich.jsonl.gz", "valset_twins.jsonl.gz"):
        p = os.path.join(ROOT, "data", "interim", name)
        if os.path.exists(p):
            for l in gzip.open(p, "rt", encoding="utf-8"):
                r = json.loads(l)
                recs.setdefault(r["id"], r)
    return recs


def calibration(thr):
    """정답을 가린 dev 에 같은 라벨러를 돌린 결과(full_label_dev)로 항목별 라벨러-주최측 F1 을 낸다."""
    import csv
    org = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    got = {}
    for p in glob.glob(os.path.join(ROOT, "data", "interim", "full_label_dev", "out_D*.jsonl")):
        for l in io.open(p, encoding="utf-8"):
            try:
                d = json.loads(l)
            except Exception:
                continue
            if not str(d.get("note", "")).startswith("ERROR") and d["id"] in org:
                got[d["id"]] = d["labels"]
    cal = {}
    for v in ITEMS:
        tp = sum(1 for i in got if got[i][v] == 1 and org[i][v] == "1")
        fp = sum(1 for i in got if got[i][v] == 1 and org[i][v] != "1")
        fn = sum(1 for i in got if got[i][v] == 0 and org[i][v] == "1")
        f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
        cal[v] = (f1, tp + fn, f1 >= thr and tp + fn >= 3)
    return len(got), cal


def replay(m, rows, recs, raw=""):
    if not raw:
        return C.replay(m, rows, recs)
    out = {}
    for d in rows:
        rec = recs[d["id"]]; meta = rec["meta"]; meta["_rec"] = rec
        judgment = {v: dict(c) for v, c in (d.get("judgment") or {}).items()}
        fact, qual = d.get("fact_raw"), d.get("qual_raw")
        if isinstance(fact, dict):
            fact = dict(fact)
            try:
                meta["_경쟁제품후보"] = m.compet_candidate(rec)
            except Exception:
                meta["_경쟁제품후보"] = None
            if raw == "veto":
                m.apply_section_veto(fact, rec)
            meta["_fact"] = fact
            judgment.update(m.fact_decide(fact, meta))
        if isinstance(qual, dict):
            qual = dict(qual)
            if raw == "veto":
                m.apply_section_veto_qual(qual, rec)
            judgment.update(m.qual_decide(qual, rec))
        out[d["id"]] = m.finalize(judgment, rec)
    return out


def score(pred, lab):
    out = {}
    for v in ITEMS:
        tp = fp = fn = 0
        for i, L in lab.items():
            if L[v] is None:
                continue
            y, p = L[v] == 1, pred[i][v]["위반여부"] == 1
            tp += y and p; fp += (not y) and p; fn += y and (not p)
        f = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
        out[v] = (f, tp, fp, fn)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("variants", nargs="+")
    ap.add_argument("--pool", default=os.path.join(ROOT, "data", "interim", "dumps", "fast242_sim650_raw.jsonl"))
    ap.add_argument("--split", default="all")
    ap.add_argument("--patch", default="")
    ap.add_argument("--raw", default="", help="veto|noveto — fact_raw/qual_raw 에서 다시 시작(veto: 현재 코드의 절 거부권 재적용, noveto: 거부권 없이)")
    ap.add_argument("--labelset", default="full", choices=["full", "twins", "merged"],
                    help="full = GPT 전항목 라벨(out_G*) · twins = dev 쌍둥이 전파 라벨(주최측 관행, 빈 칸 제외) · merged = 세 라벨러 합본")
    ap.add_argument("--min-labelers", type=int, default=1, help="merged: 이 수 이상의 라벨러가 본 공고만(2 권장)")
    ap.add_argument("--subset", default="", help="nat650 | enrich — 자연 표본/보강 표본만 채점")
    ap.add_argument("--trusted", type=float, default=0.0,
                    help="dev 교정 F1 이 이 값 이상이고 dev 양성 3건 이상인 항목만 macro 에 넣는다(0 이면 끔)")
    ap.add_argument("--show", default="", help="오류(FP/FN)를 근거와 함께 찍을 항목(쉼표) — 첫 변형 기준")
    a = ap.parse_args()
    merged_trusted = None
    if a.labelset == "full":
        lab = load_labels(a.split)
    elif a.labelset == "twins":
        lab = load_twins()
    else:
        lab, merged_trusted = load_merged(a.min_labelers)
    if a.subset:
        import gzip
        keep = {json.loads(l)["id"] for l in gzip.open(os.path.join(ROOT, "data", "interim", f"valset_{a.subset}.jsonl.gz"), "rt", encoding="utf-8")}
        lab = {i: L for i, L in lab.items() if i in keep}
    pool = load_records()
    rows = [r for r in (json.loads(l) for l in io.open(a.pool, encoding="utf-8")) if r["id"] in lab]
    lab = {r["id"]: lab[r["id"]] for r in rows}
    npos = {v: sum(L[v] or 0 for L in lab.values()) for v in ITEMS}
    print(f"라벨 공고 {len(lab)}건 ({a.split}) · 항목별 양성: " + " ".join(f"{v}:{npos[v]}" for v in ITEMS))
    res = {}
    for var in a.variants:
        m = C.load_variant(var)
        for p in [x for x in a.patch.split(",") if x]:
            C.load_patch(os.path.join(C.PATCH_DIR, p + ".py")).apply(m)
        pred = replay(m, rows, {k: json.loads(json.dumps(x)) for k, x in pool.items()}, a.raw)
        res[var] = score(pred, lab)
    hdr = f"{'item':5s} {'양성':>3s} | " + " | ".join(f"{v:>22s}" for v in a.variants)
    print(hdr)
    for v in ITEMS:
        line = f"{v:5s} {npos[v]:3d} | " + " | ".join(f"F1 {res[x][v][0]:.2f} tp{res[x][v][1]:2d} fp{res[x][v][2]:2d} fn{res[x][v][3]:2d}" for x in a.variants)
        print(line)
    show = {v for v in a.show.split(",") if v}
    if show:
        m = C.load_variant(a.variants[0])
        for p in [x for x in a.patch.split(",") if x]:
            C.load_patch(os.path.join(C.PATCH_DIR, p + ".py")).apply(m)
        pred = replay(m, rows, {k: json.loads(json.dumps(x)) for k, x in pool.items()}, a.raw)
        raw = {r["id"]: r for r in rows}
        for v in sorted(show, key=lambda x: int(x[1:])):
            print(f"{chr(10)}#### {v} 오류 ({a.variants[0]})")
            for i, L in lab.items():
                if L[v] is None:
                    continue                    # 라벨을 옮기지 못한 칸(쌍둥이 셋)은 채점에서 빠지므로 오류 목록에서도 뺀다
                y, p = L[v] == 1, pred[i][v]["위반여부"] == 1
                if y == p:
                    continue
                mt = pool[i]["meta"]
                ev = str(pred[i][v].get("근거문구") or (raw[i].get("judgment") or {}).get(v, {}).get("근거문구") or "").replace(chr(10), " ")[:160]
                print(f"  {'FN' if y else 'FP'} {i} [{mt.get('소관구분')}/{mt.get('계약방법')}/{mt.get('배정예산금액')}] 우리근거: {ev}")
    trusted = None
    if merged_trusted is not None:
        trusted = [v for v in merged_trusted if npos[v] > 0]
        print(f"{chr(10)}합본 신뢰 항목(dev 교정 F1≥0.8, 풀 양성>0): " + " ".join(trusted))
    elif a.trusted:
        ndev, cal = calibration(a.trusted)
        trusted = [v for v in ITEMS if cal[v][2] and npos[v] > 0]
        print(f"{chr(10)}dev 교정 {ndev}건 · 신뢰 항목(F1≥{a.trusted}, dev 양성≥3, 풀 양성>0): " + " ".join(trusted))
        print("  교정 F1: " + " ".join(f"{v}:{cal[v][0]:.2f}" for v in ITEMS))
    for x in a.variants:
        if trusted:
            print(f"{x}: 신뢰 항목 macro({len(trusted)}) {sum(res[x][v][0] for v in trusted)/len(trusted):.4f}")
        mac = sum(res[x][v][0] for v in ITEMS) / 24
        mac_pos = [res[x][v][0] for v in ITEMS if npos[v] > 0]
        print(f"{x}: macro(24) {mac:.4f} · 양성 있는 항목 평균({len(mac_pos)}) {sum(mac_pos)/max(1,len(mac_pos)):.4f}")


if __name__ == "__main__":
    main()
