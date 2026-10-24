# -*- coding: utf-8 -*-
"""코드 쪽 규칙 패치의 **조합 전수 탐색** — 재생기는 잡음이 0이라 이게 가능하다.

GPU 로 재면 같은 코드도 실행마다 ±0.006 이 흔들려 이런 탐색이 불가능하다. 재생기는 같은 모델 출력을
재사용하므로 코드 변경의 효과가 정확히 나온다. 두 덤프(f105v2a·f105v2b)에서 **동시에** 오르는 것만
진짜로 본다 — 한쪽만 오르면 그 덤프에 맞춘 것이다.

  python scripts/combo_search.py --phase1              # 패치 79종 단독 효과
  python scripts/combo_search.py --greedy              # 단독 통과분으로 탐욕적 조합
  python scripts/combo_search.py --exhaustive a,b,c    # 지정 패치의 2^k 전수
"""
import argparse
import csv
import gzip
import importlib.util
import io
import itertools
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
ITEMS = [f"v{i}" for i in range(1, 25)]
DUMPS = ("f105v2a", "f105v2b")
PATCH_DIR = os.path.join(ROOT, "scripts", "patches")


def load_variant(name):
    p = os.path.join(ROOT, "variants", name, "script.py")
    spec = importlib.util.spec_from_file_location("variant_mod", p)
    m = importlib.util.module_from_spec(spec)
    sys.modules["variant_mod"] = m
    spec.loader.exec_module(m)
    return m


def load_patch(path):
    spec = importlib.util.spec_from_file_location("patch_" + os.path.basename(path)[:-3], path)
    pm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pm)
    return pm


def read_dumps():
    out = {}
    for n in DUMPS:
        p = os.path.join(ROOT, "data", "interim", "dumps", f"{n}_dev_raw.jsonl")
        out[n] = [json.loads(l) for l in io.open(p, encoding="utf-8")]
    return out


def read_dev():
    recs = {}
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        recs[r["id"]] = r
    labels = {r["id"]: r for r in csv.DictReader(
        io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    return recs, labels


def replay(m, rows, recs):
    out = {}
    for d in rows:
        rec = recs[d["id"]]
        meta = rec["meta"]
        meta["_rec"] = rec
        judgment = {v: dict(c) for v, c in (d.get("judgment") or {}).items()}
        fact, qual = d.get("fact"), d.get("qual")
        if isinstance(fact, dict):
            fact = dict(fact)
            try:
                meta["_경쟁제품후보"] = m.compet_candidate(rec)
            except Exception:
                meta["_경쟁제품후보"] = None
            meta["_fact"] = fact
            judgment.update(m.fact_decide(fact, meta))
        if isinstance(qual, dict):
            judgment.update(m.qual_decide(dict(qual), rec))
        out[d["id"]] = m.finalize(judgment, rec)
    return out


def macro(pred, labels):
    tot = 0.0
    for v in ITEMS:
        tp = fp = fn = 0
        for i, lab in labels.items():
            y, p = lab[v] == "1", pred[i][v]["위반여부"] == 1
            tp += y and p
            fp += (not y) and p
            fn += y and (not p)
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        tot += 2 * pr * rc / (pr + rc) if pr + rc else 0.0
    return tot / len(ITEMS)


class Bench:
    def __init__(self, variant):
        self.variant = variant
        self.dumps = read_dumps()
        self.recs, self.labels = read_dev()
        self.cache = {}

    def run(self, patches):
        key = tuple(sorted(patches))
        if key in self.cache:
            return self.cache[key]
        m = load_variant(self.variant)
        for p in key:
            load_patch(os.path.join(PATCH_DIR, p)).apply(m)
        res = tuple(macro(replay(m, self.dumps[n], self.recs), self.labels) for n in DUMPS)
        self.cache[key] = res
        return res


def fmt(res, base):
    da, db = res[0] - base[0], res[1] - base[1]
    flag = "  ✓ 둘 다 상승" if min(da, db) > 0.0005 else ("  ✗ 하락" if max(da, db) < -0.0005 else "")
    return f"{res[0]:.4f}/{res[1]:.4f}  Δ{da:+.4f}/{db:+.4f}{flag}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="fast105")
    ap.add_argument("--phase1", action="store_true")
    ap.add_argument("--greedy", action="store_true")
    ap.add_argument("--exhaustive", default="")
    ap.add_argument("--pairs", action="store_true")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "interim", "combo_phase1.json"))
    a = ap.parse_args()

    b = Bench(a.variant)
    base = b.run(())
    print(f"기준 {a.variant}: {base[0]:.4f} / {base[1]:.4f}", flush=True)

    if a.phase1:
        names = sorted(f for f in os.listdir(PATCH_DIR) if f.endswith(".py"))
        res = {}
        for i, n in enumerate(names, 1):
            t0 = time.time()
            try:
                r = b.run((n,))
            except Exception as e:
                print(f"[{i:2d}/{len(names)}] {n:28s} 실패 {type(e).__name__}: {str(e)[:60]}", flush=True)
                continue
            res[n] = r
            print(f"[{i:2d}/{len(names)}] {n:28s} {fmt(r, base)}  ({time.time() - t0:.0f}s)", flush=True)
        json.dump({k: list(v) for k, v in res.items()}, io.open(a.out, "w", encoding="utf-8"))
        keep = [n for n, r in res.items() if min(r[0] - base[0], r[1] - base[1]) > 0.0005]
        print("\n단독 통과(둘 다 상승):", keep or "없음")

    if a.greedy:
        res = {k: tuple(v) for k, v in json.load(io.open(a.out, encoding="utf-8")).items()}
        pool = [n for n, r in res.items() if min(r[0] - base[0], r[1] - base[1]) > -0.0005]
        print(f"\n탐욕 조합 후보 {len(pool)}종(손해 없는 것 전부)")
        cur, cur_res = [], base
        while True:
            best, best_res = None, cur_res
            for n in pool:
                if n in cur:
                    continue
                try:
                    r = b.run(tuple(cur + [n]))
                except Exception:
                    continue
                if min(r[0] - best_res[0], r[1] - best_res[1]) > 0.0005:
                    best, best_res = n, r
            if not best:
                break
            cur.append(best)
            cur_res = best_res
            print(f"  + {best:28s} → {fmt(cur_res, base)}", flush=True)
        print(f"\n탐욕 결과: {cur} → {fmt(cur_res, base)}")

    if a.pairs:
        res = {k: tuple(v) for k, v in json.load(io.open(a.out, encoding="utf-8")).items()}
        pool = sorted(n for n, r in res.items() if min(r[0] - base[0], r[1] - base[1]) > -0.0005)
        print("")
        print(f"쌍 조합 전수: {len(pool)}종 → {len(pool) * (len(pool) - 1) // 2}쌍", flush=True)
        hits = []
        for i, (x, y) in enumerate(itertools.combinations(pool, 2), 1):
            try:
                r = b.run((x, y))
            except Exception:
                continue
            if min(r[0] - base[0], r[1] - base[1]) > 0.0005:
                hits.append(((x, y), r))
                print(f"  {x} + {y} → {fmt(r, base)}", flush=True)
            if i % 200 == 0:
                print(f"  ... {i}쌍 검사", flush=True)
        hits.sort(key=lambda h: -min(h[1]))
        print("")
        print(f"쌍 통과 {len(hits)}개")
        for (x, y), r in hits[:10]:
            print(f"  {x} + {y} → {fmt(r, base)}")

    if a.exhaustive:
        names = [x.strip() for x in a.exhaustive.split(",") if x.strip()]
        best, best_res = None, base
        for k in range(1, len(names) + 1):
            for combo in itertools.combinations(names, k):
                try:
                    r = b.run(combo)
                except Exception:
                    continue
                if min(r[0] - best_res[0], r[1] - best_res[1]) > 0.0005:
                    best, best_res = combo, r
                    print(f"  {'+'.join(combo)} → {fmt(r, base)}", flush=True)
        print(f"\n전수 최고: {best} → {fmt(best_res, base)}")


if __name__ == "__main__":
    main()
