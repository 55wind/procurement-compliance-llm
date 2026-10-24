# -*- coding: utf-8 -*-
"""Check that ec273's inline patches match source patches and evidence contract."""
import copy
import gzip
import io
import json
import os
import sys
import unicodedata

import combo_search as C
import score_full_label as S

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PATCHES = ["z27_v1_npo", "z27_v1_inst", "z27_v234_vetoqf",
           "z27_v5678_ev7raw", "z27_v14_16_smallexc", "z27_v2_explicitperf",
           "z27_v1921_v19hold", "z27_v1_assoc_explicit"]


def main():
    original = C.load_variant("ec270")
    for patch in PATCHES:
        C.load_patch(os.path.join(C.PATCH_DIR, patch + ".py")).apply(original)
    inline = C.load_variant("ec273")
    records = S.load_records()
    dev_path = os.path.join(S.ROOT, "data", "raw", "dev.jsonl.gz")
    records.update({row["id"]: row for row in
                    (json.loads(line) for line in gzip.open(dev_path, "rt", encoding="utf-8"))})
    mismatch = invalid = positive = 0
    for name in ("ec270_devnat_raw.jsonl", "ec270_enrich_raw.jsonl", "syn_ec270_raw.jsonl",
                 "fast95_sim1853_raw.jsonl"):
        path = os.path.join(S.ROOT, "data", "interim", "dumps", name)
        rows = [json.loads(line) for line in io.open(path, encoding="utf-8")]
        if name.startswith("syn_"):
            syn_path = os.path.join(S.ROOT, "data", "interim", "synthetic", "syn_v1_120.jsonl.gz")
            records.update({row["id"]: row for row in
                            (json.loads(line) for line in gzip.open(syn_path, "rt", encoding="utf-8"))})
        subset = {row["id"]: records[row["id"]] for row in rows}
        left = S.replay(original, rows, copy.deepcopy(subset), "veto")
        right = S.replay(inline, rows, copy.deepcopy(subset), "veto")
        prior = S.replay(C.load_variant("ec270"), rows, copy.deepcopy(subset), "veto")
        gains = {item: [0, 0] for item in S.ITEMS}
        for row in rows:
            key = row["id"]
            if left[key] != right[key]:
                mismatch += 1
                print(f"MISMATCH {name} {key}")
            for item in S.ITEMS:
                cell = right[key][item]
                if cell["위반여부"] != prior[key][item]["위반여부"]:
                    gains[item][0 if cell["위반여부"] == 1 else 1] += 1
                if cell["위반여부"] not in (0, 1):
                    invalid += 1
                if cell["위반여부"] == 1:
                    positive += 1
                    evidence = cell.get("근거문구") or ""
                    if evidence and (len(evidence) > 500 or not any(
                        evidence in unicodedata.normalize("NFC", doc.get("text") or "")
                        for doc in subset[key].get("docs") or []
                    )):
                        invalid += 1
                        print(f"BAD_EVIDENCE {name} {key} {item} {evidence[:80]}")
                if item in ("v10", "v11", "v16", "v18", "v20") and cell.get("근거문구"):
                    invalid += 1
        shifts = " ".join(f"{item}:+{up}/-{down}" for item, (up, down) in gains.items() if up or down)
        print(f"{name}: rows={len(rows)} {shifts} mismatches={mismatch}")
    print(f"positive={positive} mismatch={mismatch} invalid={invalid}")
    if mismatch or invalid:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
