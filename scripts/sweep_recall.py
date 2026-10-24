# -*- coding: utf-8 -*-
"""Compare recall oriented patches on dev, natural, and enriched raw dumps."""
import copy
import csv
import gzip
import io
import json
import os
import sys

import combo_search as C
import score_full_label as S

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RAW_MODE = "veto" if "--raw-veto" in sys.argv[1:] else ""
DETAILS = "--details" in sys.argv[1:]
BASE = next((arg.split("=", 1)[1] for arg in sys.argv[1:] if arg.startswith("--base=")), "ec270")
PATCHES = [arg for arg in sys.argv[1:] if arg not in ("--raw-veto", "--details") and not arg.startswith("--base=")] or ["z27_v1_inst", "z27_v14_16_smallexc", "z27_v1013_v13joint"]


def datasets():
    merged, trusted = S.load_merged(1)
    pool = S.load_records()
    dev_path = os.path.join(S.ROOT, "data", "raw", "dev.jsonl.gz")
    pool.update({r["id"]: r for r in
                 (json.loads(line) for line in gzip.open(dev_path, "rt", encoding="utf-8"))})
    dev_labels = {row["id"]: {item: int(row[item]) for item in S.ITEMS}
                  for row in csv.DictReader(io.open(os.path.join(S.ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    paths = {
        "dev": os.path.join(S.ROOT, "data", "interim", "dumps", "ec270_devnat_raw.jsonl"),
        "nat": os.path.join(S.ROOT, "data", "interim", "dumps", "ec270_devnat_raw.jsonl"),
        "enrich": os.path.join(S.ROOT, "data", "interim", "dumps", "ec270_enrich_raw.jsonl"),
    }
    output = {}
    for name, path in paths.items():
        rows = [json.loads(line) for line in io.open(path, encoding="utf-8")]
        if name == "dev":
            labels = dev_labels
        else:
            keep_path = os.path.join(S.ROOT, "data", "interim", f"valset_{'nat650' if name == 'nat' else 'enrich'}.jsonl.gz")
            keep = {json.loads(line)["id"] for line in gzip.open(keep_path, "rt", encoding="utf-8")}
            labels = {key: value for key, value in merged.items() if key in keep}
        output[name] = ([row for row in rows if row["id"] in labels], labels)
    needed = {row["id"] for rows, _ in output.values() for row in rows}
    return output, {key: value for key, value in pool.items() if key in needed}, set(trusted)


def compare(base, new, labels, trusted):
    on_tp = on_fp = off_tp = off_fp = 0
    by_item = []
    for item in S.ITEMS:
        gains = [0, 0, 0, 0]
        for key, lab in labels.items():
            actual = lab[item]
            if actual is None:
                continue
            old = base[key][item]["위반여부"]
            cur = new[key][item]["위반여부"]
            if old == cur:
                continue
            pos = 0 if cur == 1 and actual == 1 else 1 if cur == 1 else 2 if actual == 1 else 3
            gains[pos] += 1
        if any(gains):
            by_item.append(item + ":" + "/".join(map(str, gains)))
            on_tp += gains[0]; on_fp += gains[1]
            off_tp += gains[2]; off_fp += gains[3]
    bscore, nscore = S.score(base, labels), S.score(new, labels)
    focus = S.ITEMS if trusted is None else [item for item in trusted if bscore[item][1] + bscore[item][3]]
    gain = sum(nscore[item][0] - bscore[item][0] for item in focus) / len(focus)
    return f"+{on_tp}/{on_fp} -{off_tp}/{off_fp} F1{gain:+.4f} " + " ".join(by_item)


def main():
    data, records, trusted = datasets()
    print("change notation: +correct/wrong -lost_correct/removed_wrong", flush=True)
    base = C.load_variant(BASE)
    baselines = {name: S.replay(base, rows, copy.deepcopy(records), RAW_MODE)
                 for name, (rows, _) in data.items()}
    for name, (_, labels) in data.items():
        scores = S.score(baselines[name], labels)
        focus = S.ITEMS if name == "dev" else [item for item in trusted if scores[item][1] + scores[item][3]]
        print(f"baseline {name} F1={sum(scores[item][0] for item in focus)/len(focus):.4f}", flush=True)
    for patch in PATCHES:
        try:
            model = C.load_variant(BASE)
            for part in patch.split("+"):
                C.load_patch(os.path.join(C.PATCH_DIR, part + ".py")).apply(model)
            result = []
            for name, (rows, labels) in data.items():
                pred = S.replay(model, rows, copy.deepcopy(records), RAW_MODE)
                result.append(name + " " + compare(baselines[name], pred, labels, None if name == "dev" else trusted))
                if DETAILS:
                    for key, lab in labels.items():
                        for item in S.ITEMS:
                            if lab[item] is None:
                                continue
                            if baselines[name][key][item]["위반여부"] == 0 and pred[key][item]["위반여부"] == 1:
                                evidence = str(pred[key][item].get("근거문구") or "").replace("\n", " ")[:180]
                                print(f"  {name} {key} {item} y={lab[item]} {evidence}", flush=True)
            print(patch + " | " + " | ".join(result), flush=True)
        except Exception as exc:
            print(patch + " ERROR " + repr(exc), flush=True)


if __name__ == "__main__":
    main()
