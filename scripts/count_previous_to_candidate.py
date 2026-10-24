# -*- coding: utf-8 -*-
"""Count cell-level switches between two variants on identical stored model output."""
import copy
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
    before_name, after_name = sys.argv[1:3]
    sources = sys.argv[3:] or ["ec270_devnat_raw.jsonl", "ec270_enrich_raw.jsonl",
                               "syn_ec270_raw.jsonl", "fast95_sim1853_raw.jsonl"]
    before, after = C.load_variant(before_name), C.load_variant(after_name)
    records = S.load_records()
    for fname, extra in (("dev.jsonl.gz", True),):
        path = os.path.join(S.ROOT, "data", "raw", fname)
        if extra:
            records.update((r["id"], r) for r in
                           (json.loads(x) for x in gzip.open(path, "rt", encoding="utf-8")))
    for fname in sources:
        if fname.startswith("syn_"):
            path = os.path.join(S.ROOT, "data", "interim", "synthetic", "syn_v1_120.jsonl.gz")
            records.update((r["id"], r) for r in
                           (json.loads(x) for x in gzip.open(path, "rt", encoding="utf-8")))
        path = os.path.join(S.ROOT, "data", "interim", "dumps", fname)
        rows = [json.loads(line) for line in io.open(path, encoding="utf-8")]
        subset = {row["id"]: records[row["id"]] for row in rows}
        b = S.replay(before, rows, copy.deepcopy(subset), "veto")
        a = S.replay(after, rows, copy.deepcopy(subset), "veto")
        on, off = Counter(), Counter()
        for row in rows:
            key = row["id"]
            for item in S.ITEMS:
                x, y = b[key][item]["위반여부"], a[key][item]["위반여부"]
                if x == 0 and y == 1:
                    on[item] += 1
                if x == 1 and y == 0:
                    off[item] += 1
        print(fname, "rows", len(rows), "on", sum(on.values()), dict(on),
              "off", sum(off.values()), dict(off), "net", sum(on.values()) - sum(off.values()), flush=True)


if __name__ == "__main__":
    main()
