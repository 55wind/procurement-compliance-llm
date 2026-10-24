# -*- coding: utf-8 -*-
"""패치가 바꾼 풀 칸을 Claude 판독 라벨(data/interim/claude_labels/<item>.jsonl)과 대조한다.

    python scripts/verify_cells.py fast242 a234,a5678 [--pool DUMP]
켜진 칸은 판독 1, 꺼진 칸은 판독 0 이어야 '일치'. 판독이 없는 칸은 '미판독'으로 따로 센다.
"""
import argparse, glob, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("variant")
ap.add_argument("patches")
ap.add_argument("--pool", default=os.path.join(ROOT, "data", "interim", "dumps", "fast95_sim1853_raw.jsonl"))
a = ap.parse_args()
lab = {}
for f in glob.glob(os.path.join(ROOT, "data", "interim", "claude_labels", "v*.jsonl")):
    for l in io.open(f, encoding="utf-8"):
        try:
            d = json.loads(l)
        except Exception:
            continue
        lab[(d["id"], d["item"])] = d
pool = {json.loads(l)["id"]: json.loads(l) for l in io.open(os.path.join(ROOT, "data", "interim", "pool1853.jsonl"), encoding="utf-8")}
rows = [r for r in (json.loads(l) for l in io.open(a.pool, encoding="utf-8")) if r["id"] in pool]
ma = C.load_variant(a.variant)
qa = C.replay(ma, rows, {k: json.loads(json.dumps(v)) for k, v in pool.items()})
mb = C.load_variant(a.variant)
for p in a.patches.split(","):
    C.load_patch(os.path.join(C.PATCH_DIR, p + ".py")).apply(mb)
qb = C.replay(mb, rows, {k: json.loads(json.dumps(v)) for k, v in pool.items()})
tot = {"일치": 0, "불일치": 0, "미판독": 0}
for v in [f"v{i}" for i in range(1, 25)]:
    for i in qa:
        x, y = qa[i][v]["위반여부"], qb[i][v]["위반여부"]
        if x == y:
            continue
        d = lab.get((i, v))
        if d is None:
            tot["미판독"] += 1
            print(f"  미판독 {v} {i} {'켜짐' if y else '꺼짐'}")
        elif int(d["label"]) == y:
            tot["일치"] += 1
        else:
            tot["불일치"] += 1
            print(f"  불일치 {v} {i} {'켜짐' if y else '꺼짐'} 판독={d['label']}({d.get('conf')}) {d.get('reason','')[:120]}")
print(tot)
