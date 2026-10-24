# -*- coding: utf-8 -*-
"""후처리 충돌 시험 — 무라벨 2만 건 각각에 **실제 덤프에서 뽑은** fact·qual·judgment 를 무작위로 붙여
fact_decide → qual_decide → finalize 를 돌리고 예외를 센다. 서버 실행에서 fact_decide 는 try 로 감싸여 있지 않다.
    python scripts/stress_post.py ec246 [fast242]"""
import gzip, io, json, os, random, sys, traceback
from collections import Counter
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402

rows = []
for n in ("fast95_sim1853_raw.jsonl", "fast242_sim650_raw.jsonl", "f105v2a_dev_raw.jsonl"):
    rows += [json.loads(l) for l in io.open(os.path.join(ROOT, "data", "interim", "dumps", n), encoding="utf-8")]
rows = [r for r in rows if isinstance(r.get("fact"), dict)]
for var in sys.argv[1:]:
    m = C.load_variant(var)
    rnd = random.Random(1)
    err = Counter(); first = {}
    n = 0
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        rec = m.normalize(json.loads(line)) if hasattr(m, "normalize") else json.loads(line)
        d = rnd.choice(rows)
        meta = rec["meta"]
        judgment = {v: dict(c) for v, c in (d.get("judgment") or {}).items()}
        stage = "compet"
        try:
            meta["_경쟁제품후보"] = m.compet_candidate(rec)
            stage = "v24gate"
            meta["_v24게이트"] = m.v24_code_mismatch(rec)
            stage = "fact_decide"
            fact = dict(d["fact"]); meta["_fact"] = fact
            judgment.update(m.fact_decide(fact, meta))
            stage = "qual_decide"
            if isinstance(d.get("qual"), dict):
                judgment.update(m.qual_decide(dict(d["qual"]), rec))
            stage = "finalize"
            out = m.finalize(judgment, rec)
            stage = "row"
            m.to_row(rec["id"], out)
        except Exception as e:
            k = (stage, type(e).__name__)
            err[k] += 1
            if k not in first:
                first[k] = (rec["id"], traceback.format_exc()[-600:])
        n += 1
    print(f"== {var}: {n}건, 예외 {sum(err.values())}건")
    for k, c in err.most_common():
        print("  ", k, c)
        print("     예:", first[k][0], first[k][1].replace(chr(10), " | ")[-400:])
