# -*- coding: utf-8 -*-
"""변형이 덤프에서 위반 1 로 낸 칸 중 Claude 판독 라벨이 있는/없는 칸 수, 라벨 있는 칸의 정밀도.
    python scripts/unlabeled_pos.py ec244 data/interim/dumps/fast242_sim650_raw.jsonl"""
import glob, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402
var, dump = sys.argv[1], sys.argv[2]
lab = {}
for f in glob.glob(os.path.join(ROOT, "data", "interim", "claude_labels", "*.jsonl")):
    for l in io.open(f, encoding="utf-8"):
        try:
            d = json.loads(l)
            lab[(d["id"], d["item"])] = int(d["label"])
        except Exception:
            pass
pool = {json.loads(l)["id"]: json.loads(l) for l in io.open(os.path.join(ROOT, "data", "interim", "pool1853.jsonl"), encoding="utf-8")}
rows = [r for r in (json.loads(l) for l in io.open(dump, encoding="utf-8")) if r["id"] in pool]
m = C.load_variant(var)
pred = C.replay(m, rows, pool)
print(f"{'item':5s} {'양성':>4s} {'판독':>4s} {'정밀도':>6s} {'미판독':>5s}")
for v in [f"v{i}" for i in range(1, 25)]:
    pos = [i for i in pred if pred[i][v]["위반여부"] == 1]
    L = [lab[(i, v)] for i in pos if (i, v) in lab]
    print(f"{v:5s} {len(pos):4d} {len(L):4d} {(sum(L)/len(L) if L else float('nan')):6.2f} {len(pos)-len(L):5d}")
print("\n판독 1 인데 우리 0 (놓침) — 항목별")
fn = {}
for (i, v), y in lab.items():
    if y == 1 and i in pred and pred[i][v]["위반여부"] == 0:
        fn.setdefault(v, []).append(i)
for v in sorted(fn, key=lambda x: int(x[1:])):
    print(f"  {v:4s} {len(fn[v]):3d}  {' '.join(sorted(fn[v]))[:300]}")
