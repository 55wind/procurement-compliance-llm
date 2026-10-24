# -*- coding: utf-8 -*-
"""같은 코드로 두 GPU 덤프(기준·실험)를 재생해 항목별로 비교한다 — 프롬프트 실험 판정용(9/25).

    python scripts/cmp_dumps.py <기준 덤프> <실험 덤프> [--code ec265] [--groups "A:v1,v22,v23,v24;C:v2,v3,v4,v5,v6,v7,v8,v13,v15,v17"]
덤프는 dev(PPS-DEV-*)와 자연 650 이 섞인 devnat 형식이어도 된다. 두 덤프에 공통인 공고만 쓴다.
dev = 주최측 라벨(항목별 tp/fp/fn), 자연 650 = GPT·Claude 합본 라벨(라벨러≥1·≥2, 신뢰 항목 표시).
그룹 밖 항목의 바뀐 칸 수는 GPU 재실행 흔들림(대조군)이다.
"""
import argparse, csv, gzip, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402
import score_full_label as S  # noqa: E402

ITEMS = [f"v{i}" for i in range(1, 25)]


def f1(tp, fp, fn):
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base"); ap.add_argument("exp")
    ap.add_argument("--code", default="ec265")
    ap.add_argument("--groups", default="A:v1,v22,v23,v24;C:v2,v3,v4,v5,v6,v7,v8,v13,v15,v17")
    ap.add_argument("--show", default="", help="바뀐 칸을 찍을 항목(쉼표). 비우면 그룹 항목 전부")
    a = ap.parse_args()
    groups = {g.split(":")[0]: g.split(":")[1].split(",") for g in a.groups.split(";") if g}
    in_group = {v for vs in groups.values() for v in vs}
    show = set(x for x in a.show.split(",") if x) or in_group
    ld = lambda p: {json.loads(l)["id"]: json.loads(l) for l in io.open(p, encoding="utf-8")}
    B, E = ld(a.base), ld(a.exp)
    ids = sorted(set(B) & set(E))
    m = C.load_variant(a.code)
    dev = {}
    for l in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(l); dev[r["id"]] = r
    P = S.load_records()
    lab = {r["id"]: {v: int(r[v]) for v in ITEMS} for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    L1, trusted = S.load_merged(1); L2, _ = S.load_merged(2)
    dids = [i for i in ids if i.startswith("PPS-DEV")]
    nids = [i for i in ids if not i.startswith("PPS-DEV")]
    def rp(rows, idl, src, fn):
        rs = [rows[i] for i in idl]
        return fn(m, rs, {i: json.loads(json.dumps(src[i])) for i in idl})
    pb_d = rp(B, dids, dev, C.replay); pe_d = rp(E, dids, dev, C.replay)
    srp = lambda mm, rs, rc: S.replay(mm, rs, rc, "")
    pb_n = rp(B, nids, P, srp); pe_n = rp(E, nids, P, srp)
    print(f"공고: dev {len(dids)} · 자연 {len(nids)}  (코드 {a.code})")

    def score(p, idl, L):
        o = {}
        for v in ITEMS:
            tp = fp = fn = 0
            for i in idl:
                y = L.get(i, {}).get(v)
                if y is None:
                    continue
                q = p[i][v]["위반여부"]; tp += y and q; fp += (not y) and q; fn += y and (not q)
            o[v] = (f1(tp, fp, fn), tp, fp, fn)
        return o
    rows = [("dev(주최측)", pb_d, pe_d, dids, lab), ("자연650 라벨≥1", pb_n, pe_n, nids, L1), ("자연650 라벨≥2", pb_n, pe_n, nids, L2)]
    for name, pb, pe, idl, L in rows:
        sb, se = score(pb, idl, L), score(pe, idl, L)
        tr = [v for v in trusted if sb[v][1] + sb[v][3] > 0]
        mac = lambda s, vs: sum(s[v][0] for v in vs) / max(1, len(vs))
        print(f"\n[{name}] macro24 {mac(sb, ITEMS):.4f}→{mac(se, ITEMS):.4f} · 신뢰({len(tr)}) {mac(sb, tr):.4f}→{mac(se, tr):.4f}")
        for g, vs in groups.items():
            d = [f"{v}{'*' if v in trusted else ''} {sb[v][0]:.2f}({sb[v][1]}/{sb[v][2]}/{sb[v][3]})→{se[v][0]:.2f}({se[v][1]}/{se[v][2]}/{se[v][3]})" for v in vs if sb[v] != se[v]]
            print(f"  {g}: " + (" · ".join(d) or "변화 없음"))
        other = [f"{v} {sb[v][0]:.2f}→{se[v][0]:.2f}" for v in ITEMS if v not in in_group and sb[v] != se[v]]
        print("  대조군(그룹 밖): " + (" · ".join(other) or "변화 없음"))
    # 바뀐 칸 수
    for name, pb, pe, idl in (("dev", pb_d, pe_d, dids), ("자연650", pb_n, pe_n, nids)):
        cnt = {g: 0 for g in groups}; cnt["대조군"] = 0
        for i in idl:
            for v in ITEMS:
                if pb[i][v]["위반여부"] != pe[i][v]["위반여부"]:
                    g = next((g for g, vs in groups.items() if v in vs), "대조군")
                    cnt[g] += 1
        print(f"\n바뀐 칸({name}): " + " · ".join(f"{g} {n}" for g, n in cnt.items()))
    print("\n바뀐 칸 목록")
    for name, pb, pe, idl, L in (("dev", pb_d, pe_d, dids, lab), ("자연", pb_n, pe_n, nids, L1)):
        for i in idl:
            for v in ITEMS:
                a0, b0 = pb[i][v]["위반여부"], pe[i][v]["위반여부"]
                if a0 != b0 and v in show:
                    ev = str(pe[i][v].get("근거문구") or pb[i][v].get("근거문구") or "")[:90].replace(chr(10), " ")
                    print(f"  {name} {i} {v}: {a0}→{b0} (라벨 {L.get(i, {}).get(v)}) {ev}")


if __name__ == "__main__":
    main()
