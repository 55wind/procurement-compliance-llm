# -*- coding: utf-8 -*-
"""Audit the broad 'turn back on every suppressed positive' proposal on a dump."""
import argparse
import csv
import io
import json
import sys

import combo_search as C
import score_full_label as S

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def f1(tp, fp, fn):
    return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("variant")
    parser.add_argument("dump")
    parser.add_argument("--subset", choices=("enrich", "nat650", "dev"), default="enrich")
    args = parser.parse_args()

    import gzip
    import os
    if args.subset == "dev":
        label_path = os.path.join(S.ROOT, "data", "raw", "dev_labels.csv")
        labels = {row["id"]: {item: int(row[item]) for item in S.ITEMS}
                  for row in csv.DictReader(io.open(label_path, encoding="utf-8"))}
        trusted = S.ITEMS
    else:
        labels, trusted = S.load_merged(1)
        keep_path = os.path.join(S.ROOT, "data", "interim", f"valset_{args.subset}.jsonl.gz")
        keep = {json.loads(line)["id"] for line in gzip.open(keep_path, "rt", encoding="utf-8")}
        labels = {key: value for key, value in labels.items() if key in keep}
    rows = [json.loads(line) for line in io.open(args.dump, encoding="utf-8")]
    rows = [row for row in rows if row["id"] in labels]
    records = S.load_records()
    if args.subset == "dev":
        dev_path = os.path.join(S.ROOT, "data", "raw", "dev.jsonl.gz")
        records.update({row["id"]: row for row in
                        (json.loads(line) for line in gzip.open(dev_path, "rt", encoding="utf-8"))})
    predictions = S.replay(C.load_variant(args.variant), rows, records, "")

    print(f"rows={len(rows)} trusted={','.join(trusted)}")
    print("item  base   broad  gain   suppressed_true/false  remaining_misses")
    scores = {}
    for item in S.ITEMS:
        base_tp = base_fp = base_fn = broad_tp = broad_fp = broad_fn = 0
        suppressed_true = suppressed_false = 0
        for row in rows:
            label = labels[row["id"]][item]
            if label is None:
                continue
            actual = int(label)
            final = int(predictions[row["id"]][item]["위반여부"])
            raw = int(((row.get("judgment") or {}).get(item) or {}).get("위반여부") == 1)
            broad = final or raw
            base_tp += bool(actual and final)
            base_fp += bool(not actual and final)
            base_fn += bool(actual and not final)
            broad_tp += bool(actual and broad)
            broad_fp += bool(not actual and broad)
            broad_fn += bool(actual and not broad)
            if raw and not final:
                suppressed_true += actual
                suppressed_false += not actual
        before = f1(base_tp, base_fp, base_fn)
        after = f1(broad_tp, broad_fp, broad_fn)
        scores[item] = (before, after)
        if suppressed_true or suppressed_false or base_fn:
            print(f"{item:4s} {before:5.2f} {after:6.2f} {after-before:+6.2f} "
                  f"{suppressed_true:5d}/{suppressed_false:<5d} {broad_fn:5d}")
    print(f"macro24 {sum(v[0] for v in scores.values())/24:.4f} -> "
          f"{sum(v[1] for v in scores.values())/24:.4f}")
    observed_trusted = [item for item in trusted if any(labels[row["id"]][item] for row in rows)]
    print(f"trusted{len(observed_trusted)} "
          f"{sum(scores[item][0] for item in observed_trusted)/len(observed_trusted):.4f} -> "
          f"{sum(scores[item][1] for item in observed_trusted)/len(observed_trusted):.4f}")


if __name__ == "__main__":
    main()
