# -*- coding: utf-8 -*-
"""라벨이 아직 없거나 ERROR 로 끝난 공고 id 를 묶음별로 낸다 — GPT 한도 소진 시 Claude 에이전트로 넘길 목록.
    python scripts/remaining_ids.py data/interim/full_label G1,G2,...   → 각 묶음 폴더에 _todo.txt 를 쓴다
"""
import glob, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
base = os.path.join(ROOT, sys.argv[1])
groups = sys.argv[2].split(",")
tot = 0
for g in groups:
    files = sorted(os.path.basename(f)[:-4] for f in glob.glob(os.path.join(base, g, "PPS-*.txt")))
    done = set()
    p = os.path.join(base, f"out_{g}.jsonl")
    if os.path.exists(p):
        for l in io.open(p, encoding="utf-8"):
            try:
                d = json.loads(l)
                if not str(d.get("note", "")).startswith("ERROR"):
                    done.add(d["id"])
            except Exception:
                pass
    todo = [i for i in files if i not in done]
    io.open(os.path.join(base, g, "_todo.txt"), "w", encoding="utf-8").write("\n".join(todo))
    print(f"{g}: 남은 {len(todo)}/{len(files)}")
    tot += len(todo)
print("합계", tot)
