# -*- coding: utf-8 -*-
"""Inspect v19 labeled misses for bidder-stage supplier commitment."""
import io
import json
import os
import re
import sys

import combo_search as C
import score_full_label as S

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main():
    labels, _ = S.load_merged(1)
    rows = [json.loads(x) for x in io.open(os.path.join(S.ROOT, "data", "interim", "dumps", "ec270_enrich_raw.jsonl"), encoding="utf-8")]
    records = S.load_records()
    pred = S.replay(C.load_variant("ec272"), rows, records, "veto")
    pat = re.compile(r"확약서|기술지원|공급사|제조사|공급자|공급업체")
    for row in rows:
        key = row["id"]
        if labels.get(key, {}).get("v19") != 1 or pred[key]["v19"]["위반여부"] != 0:
            continue
        print("\n###", key)
        n = 0
        for doc in records[key].get("docs") or []:
            for line in (doc.get("text") or "").splitlines():
                if pat.search(line):
                    print(doc.get("type"), " ".join(line.split())[:270])
                    n += 1
                    if n >= 5:
                        break
            if n >= 5:
                break


if __name__ == "__main__":
    main()
