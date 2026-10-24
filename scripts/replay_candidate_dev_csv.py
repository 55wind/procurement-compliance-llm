# -*- coding: utf-8 -*-
"""Write a dev submission from a stored GPU dump for zip contract auditing."""
import gzip
import io
import json
import os
import sys

import combo_search as C
import score_full_label as S


def main():
    variant, dump, out_path = sys.argv[1:4]
    dev_path = os.path.join(S.ROOT, "data", "raw", "dev.jsonl.gz")
    records = [json.loads(line) for line in gzip.open(dev_path, "rt", encoding="utf-8")]
    by_id = {record["id"]: record for record in records}
    rows = [json.loads(line) for line in io.open(dump, encoding="utf-8")]
    rows = [row for row in rows if row["id"] in by_id]
    model = C.load_variant(variant)
    pred = S.replay(model, rows, by_id, "veto")
    model.write_csv([model.to_row(record["id"], pred[record["id"]]) for record in records], out_path)
    print(f"wrote {out_path}: {len(records)} rows")


if __name__ == "__main__":
    main()
