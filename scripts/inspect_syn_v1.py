# -*- coding: utf-8 -*-
"""Inspect the remaining v1 misses in the synthetic stress set."""
import gzip
import io
import json
import os
import sys
from collections import Counter

import combo_search as C
import score_full_label as S

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main():
    model = C.load_variant(sys.argv[1] if len(sys.argv) > 1 else "ec272")
    raw = os.path.join(S.ROOT, "data", "interim", "dumps", "syn_ec270_raw.jsonl")
    src = os.path.join(S.ROOT, "data", "interim", "synthetic", "syn_v1_120.jsonl.gz")
    rows = [json.loads(x) for x in io.open(raw, encoding="utf-8")]
    recs = {r["id"]: r for r in (json.loads(x) for x in gzip.open(src, "rt", encoding="utf-8"))}
    pred = S.replay(model, rows, recs, "veto")
    misses = Counter()
    for row in rows:
        key = row["id"]
        if pred[key]["v1"]["위반여부"] == 1:
            continue
        rec = recs[key]
        lines = [ln.strip() for d in rec.get("docs") or [] for ln in (d.get("text") or "").splitlines()
                 if any(s in ln for s in ("비영리법인만", "협회", "산학협력단", "대학교"))]
        text = (lines[0] if lines else "").replace("\n", " ")[:180]
        misses[text] += 1
        c = (row.get("judgment_raw") or row.get("judgment") or {}).get("v1") or {}
        print(key, "raw", c.get("위반여부"), "e", str(c.get("근거문구") or "")[:80], text)
    print("TOTAL", sum(misses.values()))
    for text, count in misses.items():
        print(count, text)


if __name__ == "__main__":
    main()
