# -*- coding: utf-8 -*-
"""초점 문맥 오프라인 게이트. python scripts/focused_audit.py --variant fast105"""
import argparse, csv, gzip, importlib.util, io, json, os, re, statistics as st, sys, tempfile
from collections import Counter
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = [f"v{i}" for i in range(1, 25)]
NS = lambda s: re.sub(r"\s+", "", s or "")
G2 = {"규모": re.compile(r"(?:소기업|소상공인|중소기업)[^\n]{0,160}?(?:으로서|로서)[^\n]{0,160}?(?:소지|보유)\s*한\s*(?:자|업체)"),
      "직생": re.compile(r"직접\s*생산[^\n]{0,160}?(?:증명서|확인서)[^\n]{0,160}?(?:소지|보유)"),
      "SW": re.compile(r"중소\s*소프트\s*웨어\s*사업자|대기업[^\n]{0,60}?참여[^\n]{0,30}?(?:제한|할\s*수\s*없)")}

def load(v):
    os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
    spec = importlib.util.spec_from_file_location("v", os.path.join(ROOT, "variants", v, "script.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--variant", default="fast105"); ap.add_argument("--budget", type=int, default=10000)
    a = ap.parse_args(); m = load(a.variant)
    dev = [json.loads(l) for l in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8")]
    lab = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    pool = [json.loads(l) for l in gzip.open(os.path.join(tempfile.gettempdir(), "pps_sim1853.jsonl.gz"), "rt", encoding="utf-8")]
    old = {r["id"]: NS(m.build_context(r, 13000)) for r in dev}
    new = {r["id"]: NS(m.build_focused_context(r, a.budget)) for r in dev}
    print("G1 항목별 dev 정답 근거 포함(현행 13k → 초점)")
    worse = 0
    for v in ITEMS:
        ev = [(i, NS(lab[i]["e" + v[1:]])) for i in lab if lab[i][v] == "1" and (lab[i]["e" + v[1:]] or "").strip()]
        o = sum(e in old[i] for i, e in ev); n = sum(e in new[i] for i, e in ev)
        flag = "  ← 감소" if n < o else ""; worse += n < o
        if ev: print(f"  {v:4} {o}/{len(ev)} → {n}/{len(ev)}{flag}")
    bad_mono = 0
    for r in dev + pool:
        prev = None
        for b in (10000, 8000, 6000, 4000, 3000, 2000):
            n = len(m.build_focused_context(r, b))
            if n > b: bad_mono += 1; break
            prev = n
    print(f"G1-2 상한(≤budget) 위반 {bad_mono}건 / {len(dev) + len(pool)}")
    for name, recs in (("dev", dev), ("풀", pool)):
        miss = Counter()
        for r in recs:
            full = "\n".join(d.get("text") or "" for d in r["docs"]); ctx = NS(m.build_focused_context(r, a.budget))
            for f, rx in G2.items():
                mm = rx.search(full)
                if mm and NS(mm.group(0)) not in ctx: miss[f] += 1
        print(f"G2 {name} 부재형 요건 누락: {dict(miss) or 0}")
        L = [len(m.build_focused_context(r, a.budget)) for r in recs]
        foc = sum(1 for r in recs if "[초점]" in m.build_focused_context(r, a.budget))
        print(f"G3 {name} 초점 적용 {foc}/{len(recs)} · 길이 중앙 {int(st.median(L))} · 최대 {max(L)}")
    print(f"G1 감소 항목 {worse}개")
    return 1 if (worse or bad_mono) else 0

if __name__ == "__main__":
    sys.exit(main())
