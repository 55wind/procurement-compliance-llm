# -*- coding: utf-8 -*-
"""두 판(A→B)의 차이를 한 번에 잰다 — 패치 하나를 뺀 판과 넣은 판을 비교하는 용도(leave-one-out 검수, 9/25).

    python scripts/loo_eval.py ec262_no_a19_rule ec262 [--show v19] [--max-cells 25]
재는 것:
  1. dev(주최측 라벨) — ec258 GPU 덤프(현재 프롬프트 = ec262 와 같음) + 옛 덤프 f105v2a·f105v2b
  2. 검증셋 자연 650(ec258 GPU 덤프) — GPT·Claude 합본 라벨, 두 라벨러 공고(366)·라벨 있는 전체(650), 항목별 tp/fp/fn
  3. 옛 1,853건 풀 덤프(구 프롬프트) — 바뀐 칸 수(방향만 참고)
  4. 바뀐 칸 목록(자연 650 · dev) — 라벨·근거와 함께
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


def load(p):
    return [json.loads(l) for l in io.open(os.path.join(D, p), encoding="utf-8")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("a"); ap.add_argument("b")
    ap.add_argument("--show", default="", help="바뀐 칸 목록을 찍을 항목(쉼표, 비우면 전 항목)")
    ap.add_argument("--max-cells", type=int, default=25)
    a = ap.parse_args()
    ma, mb = C.load_variant(a.a), C.load_variant(a.b)
    show = set(x for x in a.show.split(",") if x)
    recs = {}
    for l in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(l); recs[r["id"]] = r
    lab = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    print(f"### {a.a} → {a.b}")
    print("[1] dev (주최측 라벨)")
    for name in ("ec258_dev_raw.jsonl", "f105v2a_dev_raw.jsonl", "f105v2b_dev_raw.jsonl"):
        rows = load(name)
        pa = C.replay(ma, rows, {k: json.loads(json.dumps(x)) for k, x in recs.items()})
        pb = C.replay(mb, rows, {k: json.loads(json.dumps(x)) for k, x in recs.items()})
        def sc(p):
            o = {}
            for v in ITEMS:
                tp = sum(1 for i in p if p[i][v]["위반여부"] == 1 and lab[i][v] == "1")
                fp = sum(1 for i in p if p[i][v]["위반여부"] == 1 and lab[i][v] != "1")
                fn = sum(1 for i in p if p[i][v]["위반여부"] == 0 and lab[i][v] == "1")
                o[v] = (f1(tp, fp, fn), tp, fp, fn)
            return o
        sa, sb = sc(pa), sc(pb)
        diffs = [f"{v} {sa[v][0]:.3f}(tp{sa[v][1]}fp{sa[v][2]}fn{sa[v][3]})→{sb[v][0]:.3f}(tp{sb[v][1]}fp{sb[v][2]}fn{sb[v][3]})" for v in ITEMS if sa[v] != sb[v]]
        print(f"  {name:24s} macro {sum(x[0] for x in sa.values()) / 24:.4f} → {sum(x[0] for x in sb.values()) / 24:.4f}  " + (" · ".join(diffs) or "변화 없음"))
        if name.startswith("ec258"):
            for i in pa:
                for v in ITEMS:
                    if pa[i][v]["위반여부"] != pb[i][v]["위반여부"] and (not show or v in show):
                        print(f"     dev칸 {i} {v}: {pa[i][v]['위반여부']}→{pb[i][v]['위반여부']} (주최측 {lab[i][v]}) 근거: {str(pb[i][v].get('근거문구') or pa[i][v].get('근거문구') or '')[:110]}".replace(chr(10), " "))
    print("[2] 검증셋 자연 650 (GPT·Claude 합본 라벨)")
    precs = S.load_records()
    nat = load("ec258_nat650_raw.jsonl")
    pa = S.replay(ma, nat, {r["id"]: json.loads(json.dumps(precs[r["id"]])) for r in nat}, "")
    pb = S.replay(mb, nat, {r["id"]: json.loads(json.dumps(precs[r["id"]])) for r in nat}, "")
    for mn in (2, 1):
        L, trusted = S.load_merged(mn)
        def vs(p):
            o = {}
            for v in ITEMS:
                tp = fp = fn = 0
                for r in nat:
                    y = L.get(r["id"], {}).get(v)
                    if y is None:
                        continue
                    q = p[r["id"]][v]["위반여부"]
                    tp += y and q; fp += (not y) and q; fn += y and (not q)
                o[v] = (f1(tp, fp, fn), tp, fp, fn)
            return o
        sa, sb = vs(pa), vs(pb)
        tr = [v for v in trusted if sa[v][1] + sa[v][3] > 0]
        diffs = [f"{v}{'*' if v in trusted else ''} {sa[v][0]:.3f}(tp{sa[v][1]}fp{sa[v][2]}fn{sa[v][3]})→{sb[v][0]:.3f}(tp{sb[v][1]}fp{sb[v][2]}fn{sb[v][3]})" for v in ITEMS if sa[v] != sb[v]]
        print(f"  라벨러≥{mn}: 신뢰 항목 macro({len(tr)}) {sum(sa[v][0] for v in tr) / max(1, len(tr)):.4f} → {sum(sb[v][0] for v in tr) / max(1, len(tr)):.4f}  " + (" · ".join(diffs) or "변화 없음") + "   (*=신뢰 항목)")
    L1, _ = S.load_merged(1)
    n = 0
    for r in nat:
        i = r["id"]
        for v in ITEMS:
            if pa[i][v]["위반여부"] != pb[i][v]["위반여부"] and (not show or v in show):
                n += 1
                if n <= a.max_cells:
                    print(f"     풀칸 {i} {v}: {pa[i][v]['위반여부']}→{pb[i][v]['위반여부']} (합본 라벨 {L1.get(i, {}).get(v)}) 근거: {str(pb[i][v].get('근거문구') or pa[i][v].get('근거문구') or '')[:110]}".replace(chr(10), " "))
    print(f"  자연 650 바뀐 칸 합계 {n}" + (f" (목록 {a.max_cells}개까지)" if n > a.max_cells else ""))
    old = load("fast95_sim1853_raw.jsonl")
    import collections
    cnt = collections.Counter()
    oa = C.replay(ma, old, {r["id"]: json.loads(json.dumps(precs[r["id"]])) for r in old})
    ob = C.replay(mb, old, {r["id"]: json.loads(json.dumps(precs[r["id"]])) for r in old})
    for i in oa:
        for v in ITEMS:
            if oa[i][v]["위반여부"] != ob[i][v]["위반여부"]:
                cnt[(v, "켜짐" if ob[i][v]["위반여부"] else "꺼짐")] += 1
    print("[3] 옛 1,853건 풀(구 프롬프트) 바뀐 칸: " + (" · ".join(f"{v} {k} {c}" for (v, k), c in sorted(cnt.items())) or "없음"))


if __name__ == "__main__":
    main()
