# -*- coding: utf-8 -*-
"""라벨러(GPT-6-SOL · Claude Opus 5.5, 선택적으로 Gemini 3.1 Pro)의 검증셋 라벨을 항목별로 합친다.
기본은 GPT·Claude 두 라벨러(Gemini 는 9/24 폐기). 둘이면 vote = 둘 다 1 일 때만 1.

항목마다 dev 교정(정답을 가린 dev 에 같은 라벨러를 돌린 결과)으로 규칙을 고른다:
  - best:<라벨러>  그 항목에서 주최측 dev 라벨과 F1 이 가장 높은 라벨러 하나
  - vote          세 라벨러 다수결(2표 이상 = 1)
dev 에서 셋이 모두 라벨한 공고로 둘을 비교해 높은 쪽을 쓴다(동점이면 vote). 풀 공고에서 그 규칙에 필요한 라벨이 없으면
있는 라벨러 중 dev F1 이 높은 순으로 대신한다. 규칙의 dev F1 이 --trust 미만인 항목은 '신뢰 안 함'으로 표시한다.

    python scripts/merge_labels.py [--trust 0.8] [--out data/interim/valset_labels.json]
"""
import argparse, csv, glob, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = [f"v{i}" for i in range(1, 25)]
I = lambda *p: os.path.join(ROOT, "data", "interim", *p)

# 라벨러 → (dev 교정 폴더, 풀 폴더들)
SRC = {
    "gpt": ([I("full_label_dev")], [I("full_label"), I("full_label_claude")]),
    "claude": ([I("full_label_dev_claude")], [I("full_label_claude_nat"), I("full_label_claude_enrich"), I("full_label_claude")]),
    "gemini": ([I("full_label_dev_gemini")], [I("full_label_gemini")]),
}


def who(note):
    n = str(note or "")
    return "claude" if n.startswith("CLAUDE") else "gemini" if n.startswith("GEMINI") else "gpt"


def load(dirs, pat, want):
    out = {}
    for d in dirs:
        for p in sorted(glob.glob(os.path.join(d, pat))):
            for l in io.open(p, encoding="utf-8"):
                try:
                    x = json.loads(l)
                except Exception:
                    continue
                if str(x.get("note", "")).startswith("ERROR") or who(x.get("note")) != want:
                    continue
                L = x.get("labels") or {}
                if len(L) >= 24:
                    out[x["id"]] = {v: int(L.get(v, 0)) for v in ITEMS}
    return out


# 주최측 근거가 있는 라벨 교정 — 라벨러가 규칙적으로 틀리는 관행(우리 파이프라인 코드가 아니라 주최측 답변·dev 에서만 가져온다)
#  · v10·v11·v13: 중기간 경쟁제품 항목은 '경쟁입찰인 경우'(조달청 사전설명회), v13 예외는 소액수의견적(주최측 417272)
#  · v18: dev 수의계약 35건 중 v18 양성 0건(주최측 라벨), 판로지원법 시행령 제2조의2①1 '제한경쟁입찰'
SOLE_ZERO = ("v10", "v11", "v13", "v18")


def _meta_index():
    import gzip
    idx = {}
    for l in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(l); idx[r["id"]] = r.get("meta") or {}
    for l in io.open(I("pool1853.jsonl"), encoding="utf-8"):
        r = json.loads(l); idx[r["id"]] = r.get("meta") or {}
    for name in ("valset_enrich.jsonl.gz", "valset_twins.jsonl.gz", "valset_nat650.jsonl.gz"):
        p = I(name)
        if os.path.exists(p):
            for l in gzip.open(p, "rt", encoding="utf-8"):
                r = json.loads(l); idx.setdefault(r["id"], r.get("meta") or {})
    return idx


GOSI, EOK = 230_000_000, 100_000_000
BAND = {"v14": (GOSI, None), "v15": (EOK, GOSI), "v16": (EOK, GOSI), "v17": (None, EOK), "v18": (None, EOK), "v2": (None, GOSI)}
OUT_OF_SCOPE = ("지자체 출자출연기관", "지자체출연연구원")   # 판로지원법 제2조제2호 공공기관 열거 밖 — dev 규모항목 양성 0/50


def _amount(meta):
    a = meta.get("입찰추정가격")
    if isinstance(a, (int, float)) and a >= 1_000_000:
        return a
    b = meta.get("배정예산금액")
    return b / 1.1 if isinstance(b, (int, float)) and b >= 1_000_000 else None


def correct(labels, meta):
    """주최측 정의로 성립할 수 없는 라벨을 0 으로 — 수의계약(v10·v11·v13·v18), 금액 구간 밖(v2·v14~v18),
    판로지원법 적용 범위 밖 발주기관(v14~v18)."""
    out = dict(labels)
    if "수의" in str(meta.get("계약방법") or "") or "소액" in str(meta.get("낙찰방법") or ""):
        for v in SOLE_ZERO:
            out[v] = 0
    a = _amount(meta)
    if a is not None:
        for v, (lo, hi) in BAND.items():
            if (lo is not None and a < lo) or (hi is not None and a >= hi):
                out[v] = 0
    if str(meta.get("소관구분") or "").strip() in OUT_OF_SCOPE:
        for v in ("v14", "v15", "v16", "v17", "v18"):
            out[v] = 0
    return out


def f1(pairs):
    tp = sum(1 for y, p in pairs if y and p); fp = sum(1 for y, p in pairs if not y and p); fn = sum(1 for y, p in pairs if y and not p)
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0, tp + fn


def vote(labs, v):
    xs = [L[v] for L in labs if L is not None]
    return int(sum(xs) * 2 > len(xs)) if len(xs) >= 2 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trust", type=float, default=0.8)
    ap.add_argument("--no-correct", action="store_true", help="주최측 근거 라벨 교정을 끈다")
    ap.add_argument("--labelers", default="gpt,claude",
                    help="쓸 라벨러(쉼표). 9/24 Gemini 는 폐기 — dev 교정 최하(0.65)·혼자만 위반 판정 최다(126칸)")
    ap.add_argument("--out", default=I("valset_labels.json"))
    a = ap.parse_args()
    use = [k for k in a.labelers.split(",") if k in SRC]
    for k in list(SRC):
        if k not in use:
            del SRC[k]
    org = {r["id"]: {v: int(r[v]) for v in ITEMS} for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    dev = {k: load(SRC[k][0], "out_D*.jsonl", k) for k in SRC}
    pool = {k: load(SRC[k][1], "out_G*.jsonl", k) for k in SRC}
    if not a.no_correct:
        mi = _meta_index()
        dev = {k: {i: correct(L, mi.get(i, {})) for i, L in d.items()} for k, d in dev.items()}
        pool = {k: {i: correct(L, mi.get(i, {})) for i, L in d.items()} for k, d in pool.items()}
    print("dev 교정: " + " · ".join(f"{k} {len(dev[k])}" for k in SRC) + "  |  풀: " + " · ".join(f"{k} {len(pool[k])}" for k in SRC))
    all3 = [i for i in org if all(i in dev[k] for k in SRC)]
    print(f"라벨러 모두가 라벨한 dev {len(all3)}건")
    rule, rows = {}, []
    for v in ITEMS:
        sc = {k: f1([(org[i][v], dev[k][i][v]) for i in dev[k] if i in org]) for k in SRC}
        order = sorted(SRC, key=lambda k: -sc[k][0])
        best = order[0]
        on3 = {k: f1([(org[i][v], dev[k][i][v]) for i in all3])[0] for k in SRC} if all3 else {}
        vt = f1([(org[i][v], vote([dev[k][i] for k in SRC], v) or 0) for i in all3])[0] if all3 else 0.0
        use = "vote" if all3 and vt >= on3.get(best, 0) else "best"
        rule[v] = {"use": use, "best": best, "order": order, "f1": vt if use == "vote" else sc[best][0]}
        rows.append((v, sc, vt, use, best))
    print(f"{'항목':4s} " + " ".join(f"{k:>12s}" for k in SRC) + f" {'vote':>6s}  규칙")
    for v, sc, vt, use, best in rows:
        r = rule[v]
        print(f"{v:4s} " + " ".join(f"{sc[k][0]:6.2f}(n{sc[k][1]:2d})" for k in SRC) + f" {vt:6.2f}  "
              + (f"vote" if use == "vote" else f"best:{best}") + ("" if r["f1"] >= a.trust else "  (신뢰 안 함)"))
    ids = set().union(*[set(pool[k]) for k in SRC])
    merged = {}
    for i in ids:
        labs = {k: pool[k].get(i) for k in SRC}
        L = {}
        for v in ITEMS:
            r = rule[v]
            y = vote(list(labs.values()), v) if r["use"] == "vote" else None
            if y is None:
                y = next((labs[k][v] for k in r["order"] if labs[k] is not None), None)
            L[v] = y
        merged[i] = {"labels": L, "by": [k for k in SRC if labs[k] is not None]}
    trusted = [v for v in ITEMS if rule[v]["f1"] >= a.trust]
    json.dump({"rule": rule, "trusted": trusted, "labels": merged}, io.open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"저장 {a.out} · 공고 {len(merged)} · 신뢰 항목({len(trusted)}): {' '.join(trusted)}")


if __name__ == "__main__":
    main()
