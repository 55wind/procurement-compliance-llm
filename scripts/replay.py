# -*- coding: utf-8 -*-
"""원시 덤프(raw.jsonl) 재생기 — GPU 없이 후처리 규칙 변경의 dev 점수를 계산한다.

덤프에는 finalize 전 판정(judgment: LLM 그룹 결과 + 결정표 결과)과 사실 조사 결과(fact_raw/fact),
자격제한 조사 결과(qual_raw/qual)가 들어 있다. 여기서 결정표(fact_decide·qual_decide)와 finalize 를
다시 돌리면, 코드 쪽 규칙을 바꿨을 때의 결과를 모델 호출 없이 얻는다.

  python scripts/replay.py --variant fast90 --dump data/interim/dumps/fast92_dev_raw.jsonl
  python scripts/replay.py --variant fast90 --dump ... --patch mypatch.py   # mypatch.apply(module) 로 규칙 교체
"""
import argparse, csv, gzip, importlib.util, io, json, os, sys

os.environ.setdefault("PPS_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "raw", "data"))
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ITEMS = [f"v{i}" for i in range(1, 25)]


def load_module(variant: str):
    p = os.path.join(ROOT, "variants", variant, "script.py")
    spec = importlib.util.spec_from_file_location("variant_mod", p)
    m = importlib.util.module_from_spec(spec)
    sys.modules["variant_mod"] = m
    spec.loader.exec_module(m)
    return m


def score(pred: dict, labels: dict):
    rows = []
    tot = 0.0
    for v in ITEMS:
        tp = fp = fn = 0
        for i, lab in labels.items():
            y = lab[v] == "1"
            p = pred[i][v]["위반여부"] == 1
            tp += y and p
            fp += (not y) and p
            fn += y and (not p)
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * pr * rc / (pr + rc) if pr + rc else 0.0
        rows.append((v, f1, tp, fp, fn))
        tot += f1
    return tot / len(ITEMS), rows


def replay(m, dump_path: str, recs: dict, use_raw: bool = False):
    """덤프의 사실을 결정표에 다시 넣고 finalize 까지 돌린 최종 판정."""
    out = {}
    for line in io.open(dump_path, encoding="utf-8"):
        d = json.loads(line)
        rec = recs[d["id"]]
        meta = rec["meta"]
        judgment = {v: dict(c) for v, c in (d.get("judgment") or {}).items()}
        fact = d.get("fact_raw" if use_raw else "fact")
        qual = d.get("qual_raw" if use_raw else "qual")
        # 사실 조사 결정표 (fact_decide 는 meta 에 _경쟁제품 등을 심는다)
        if isinstance(fact, dict):
            fact = dict(fact)
            meta["_rec"] = rec
            try:
                meta["_경쟁제품후보"] = m.compet_candidate(rec)
            except Exception:
                meta["_경쟁제품후보"] = None
            if use_raw and hasattr(m, "apply_section_veto"):
                m.apply_section_veto(fact, rec)
            meta["_fact"] = fact
            judgment.update(m.fact_decide(fact, meta))
        if isinstance(qual, dict):
            qual = dict(qual)
            if use_raw and hasattr(m, "apply_section_veto_qual"):
                m.apply_section_veto_qual(qual, rec)
            judgment.update(m.qual_decide(qual, rec))
        out[d["id"]] = m.finalize(judgment, rec)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", required=True)
    ap.add_argument("--dump", required=True)
    ap.add_argument("--patch", default=None, help="apply(module) 함수를 가진 파이썬 파일")
    ap.add_argument("--raw", action="store_true", help="거부권 적용 전 사실(fact_raw)로 시작")
    ap.add_argument("--dev", default=os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"))
    ap.add_argument("--labels", default=os.path.join(ROOT, "data", "raw", "dev_labels.csv"))
    a = ap.parse_args()
    m = load_module(a.variant)
    if a.patch:
        spec = importlib.util.spec_from_file_location("patch_mod", a.patch)
        pm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pm)
        pm.apply(m)
    recs = {}
    for line in gzip.open(a.dev, "rt", encoding="utf-8"):
        r = json.loads(line)
        recs[r["id"]] = r
    labels = {r["id"]: r for r in csv.DictReader(io.open(a.labels, encoding="utf-8"))}
    pred = replay(m, a.dump, recs, use_raw=a.raw)
    macro, rows = score(pred, labels)
    print(f"macro {macro:.4f}")
    for v, f1, tp, fp, fn in rows:
        print(f"  {v:4s} F1 {f1:.3f}  TP {tp:2d} FP {fp:2d} FN {fn:2d}")


if __name__ == "__main__":
    main()
