# -*- coding: utf-8 -*-
"""외부 LLM 라벨(정답을 가린 dev 200건, data/interim/full_label_dev/out_D*.jsonl)을 주최측 dev 라벨과 대조한다.

풀 검증셋(full_label)의 어느 항목 라벨을 믿을 수 있는지 정하는 교정표다.
    python scripts/calib_dev.py
"""
import csv, glob, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = [f"v{i}" for i in range(1, 25)]


def main():
    lab = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    got = {}
    for f in glob.glob(os.path.join(ROOT, "data", "interim", os.environ.get("CAL_DIR", "full_label_dev"), "out_D*.jsonl")):
        for l in io.open(f, encoding="utf-8"):
            try:
                d = json.loads(l)
            except Exception:
                continue
            if str(d.get("note", "")).startswith("ERROR"):
                continue
            got[d["id"]] = d["labels"]
    ids = [i for i in got if i in lab]
    print(f"대조 {len(ids)}/200건")
    print(f"{'item':5s} {'정답':>4s} {'LLM1':>4s} | {'P':>5s} {'R':>5s} {'F1':>5s} | P(주최1|LLM0) P(주최0|LLM1)")
    tot = []
    for v in ITEMS:
        tp = sum(1 for i in ids if got[i][v] == 1 and lab[i][v] == "1")
        fp = sum(1 for i in ids if got[i][v] == 1 and lab[i][v] != "1")
        fn = sum(1 for i in ids if got[i][v] == 0 and lab[i][v] == "1")
        n0 = sum(1 for i in ids if got[i][v] == 0)
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * pr * rc / (pr + rc) if pr + rc else 0.0
        tot.append(f1)
        print(f"{v:5s} {tp+fn:4d} {tp+fp:4d} | {pr:5.2f} {rc:5.2f} {f1:5.2f} | {fn/max(1,n0):12.1%} {fp/max(1,tp+fp):13.1%}")
    print(f"LLM 라벨의 dev macro F1(주최측 대비) = {sum(tot)/24:.4f}")


if __name__ == "__main__":
    main()
