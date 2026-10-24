# -*- coding: utf-8 -*-
"""Print compact source context and extracted fields for selected missed notices."""
import gzip
import io
import json
import os
import re
import sys

import score_full_label as S

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

IDS = [
    "PPS-D-008349", "PPS-D-008909", "PPS-D-003888", "PPS-D-004773",
    "PPS-D-007060", "PPS-D-004737", "PPS-D-017608", "PPS-D-020784",
    "PPS-D-021957", "PPS-D-018109", "PPS-D-009669", "PPS-D-000019",
    "PPS-D-021183", "PPS-D-008963", "PPS-D-005393", "PPS-D-002896",
    "PPS-D-001451", "PPS-D-002594",
]


def main():
    records = S.load_records()
    dumps = {}
    for name in ("ec270_devnat_raw.jsonl", "ec270_enrich_raw.jsonl"):
        path = os.path.join(S.ROOT, "data", "interim", "dumps", name)
        dumps.update({row["id"]: row for row in
                      (json.loads(line) for line in io.open(path, encoding="utf-8"))
                      if row["id"] in IDS})
    pattern = re.compile(r"실적|중소기업|소기업|소상공인|기업규모|중기업")
    for key in IDS:
        rec, raw = records[key], dumps[key]
        print(f"\n### {key} {rec['meta'].get('계약방법')} budget={rec['meta'].get('배정예산금액')} "
              f"price={rec['meta'].get('입찰추정가격')}")
        qual = raw.get("qual_raw") or raw.get("qual") or {}
        fact = raw.get("fact_raw") or raw.get("fact") or {}
        print("QUAL", {k: qual.get(k) for k in ("실적제한", "실적문장", "실적금액")})
        print("FACT", {k: fact.get(k) for k in ("규모", "규모근거", "판로지원예외", "경쟁제품여부")})
        hits = 0
        for doc in rec.get("docs") or []:
            for line in (doc.get("text") or "").splitlines():
                if pattern.search(line) and ("참가" in line or "입찰" in line or "제한" in line or "실적" in line):
                    print(doc.get("type"), " ".join(line.split())[:350])
                    hits += 1
                    if hits >= 5:
                        break
            if hits >= 5:
                break


if __name__ == "__main__":
    main()
