# -*- coding: utf-8 -*-
"""풀 1,853건(평가셋과 같은 모집단의 무라벨 공고)을 **사람/에이전트가 판독**하기 위한 조회 도구.

    python scripts/pool_tools.py grep "실적.{0,40}(?:1배|100\\s*%)" --win 200 --limit 40
    python scripts/pool_tools.py grep "현장설명회" --meta 계약방법=제한경쟁 --limit 20
    python scripts/pool_tools.py show PPS-D-000115 --max 12000
    python scripts/pool_tools.py grep "현장설명회" --dev        # dev 200건에서 찾고 각 공고의 정답 위반 항목을 함께
    python scripts/pool_tools.py dev v3                  # dev 정답 양성(근거 포함)
    python scripts/pool_tools.py pred fast242 v3         # 우리 변형이 풀에서 위반 1 로 낸 공고
    python scripts/pool_tools.py pred fast242 v3 --pool data/interim/dumps/fast241_sim1853_raw.jsonl

출력은 UTF-8. 풀 원문은 한 번 data/interim/pool1853.jsonl 로 캐시한다.
"""
import argparse
import csv
import gzip
import io
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
STALE = os.path.join(ROOT, "data", "interim", "dumps", "fast95_sim1853_raw.jsonl")
CACHE = os.path.join(ROOT, "data", "interim", "pool1853.jsonl")
META_KEYS = ("공고명", "업무구분", "계약방법", "낙찰방법", "적용계약법", "배정예산금액", "추정가격",
             "지역제한여부", "업종제한여부", "정보화사업여부", "공동수급방식")


def pool():
    if not os.path.exists(CACHE):
        ids = {json.loads(l)["id"] for l in io.open(STALE, encoding="utf-8")}
        with io.open(CACHE, "w", encoding="utf-8") as fh:
            for line in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
                if json.loads(line)["id"] in ids:
                    fh.write(line if line.endswith("\n") else line + "\n")
    return [json.loads(l) for l in io.open(CACHE, encoding="utf-8")]


def text(r):
    return "\n".join((d.get("text") or "") for d in r.get("docs") or [])


def meta_line(m):
    return " | ".join(f"{k}={m.get(k)}" for k in META_KEYS if k in m)


def dev_recs():
    lab = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    out = []
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        r["_label"] = lab[r["id"]]
        out.append(r)
    return out


def cmd_grep(a):
    rx = re.compile(a.regex)
    conds = [c.split("=", 1) for c in a.meta]
    n = hits = 0
    for r in (dev_recs() if a.dev else pool()):
        m = r["meta"]
        if any(str(m.get(k)) != v for k, v in conds):
            continue
        t = text(r)
        ms = list(rx.finditer(t))
        if not ms:
            continue
        hits += 1
        if n >= a.limit:
            continue
        n += 1
        lab = ""
        if a.dev:
            L = r["_label"]
            lab = "  정답 위반=" + (",".join(v for v in (f"v{i}" for i in range(1, 25)) if L[v] == "1") or "없음")
        print(f"\n== {r['id']}  {meta_line(m)}{lab}")
        for x in ms[:a.per]:
            s = t[max(0, x.start() - a.win):x.end() + a.win].replace("\n", " ⏎ ")
            print(f"   … {s} …")
    print(f"\n[일치 공고 {hits}건, 출력 {n}건]")


def cmd_show(a):
    for r in pool():
        if r["id"] == a.id:
            print(meta_line(r["meta"]))
            print("meta 전체:", json.dumps(r["meta"], ensure_ascii=False))
            for d in r["docs"]:
                print(f"\n----- 문서 {d.get('doc_id')} [{d.get('type')}] {len(d.get('text') or '')}자")
            t = text(r)
            print(f"\n===== 본문 {len(t)}자 (앞 {a.max}자)\n{t[:a.max]}")
            return
    print("없음")


def cmd_dev(a):
    lab = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        L = lab[r["id"]]
        if L[a.item] == "1":
            e = L["e" + a.item[1:]].replace("\n", " ")
            print(f"\n== {r['id']}  {meta_line(r['meta'])}\n   정답 근거: {e[:500]}")


def cmd_pred(a):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import combo_search as C
    m = C.load_variant(a.variant)
    rows = [json.loads(l) for l in io.open(a.pool, encoding="utf-8")]
    recs = {r["id"]: r for r in pool()}
    rows = [r for r in rows if r["id"] in recs]
    pred = C.replay(m, rows, recs)
    hit = sorted(i for i in pred if pred[i][a.item]["위반여부"] == 1)
    for i in hit:
        ev = str(pred[i][a.item].get("근거문구") or "").replace("\n", " ")[:200]
        print(f"{i}\t{ev}")
    print(f"[{a.item} 위반 1: {len(hit)}/{len(pred)}]")


def cmd_why(a):
    """한 공고·한 항목에서 모델 원답 → 코드 최종 판정이 어떻게 갔는지 보여준다(놓침의 원인 귀속용)."""
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import combo_search as C
    m = C.load_variant(a.variant)
    rows = [json.loads(l) for l in io.open(a.pool, encoding="utf-8")]
    row = next((r for r in rows if r["id"] == a.id), None)
    rec = next((r for r in pool() if r["id"] == a.id), None)
    if row is None or rec is None:
        print("덤프 또는 풀에 없음")
        return
    raw = (row.get("judgment") or {}).get(a.item)
    print(f"모델 원답({a.item}): {json.dumps(raw, ensure_ascii=False) if raw is not None else '없음 — 이 항목은 묻지 않았다(게이트 생략) 또는 사실/자격조사에서 코드로 결정'}")
    try:
        print("게이트 통과:", m.gate_passes(a.item, rec["meta"]))
    except Exception as e:
        print("게이트 확인 실패:", e)
    f = {k: x for k, x in (row.get("fact") or {}).items() if x not in (None, False, [], "")}
    q = {k: x for k, x in (row.get("qual") or {}).items() if x not in (None, False, [], "")}
    print("사실조사:", json.dumps(f, ensure_ascii=False)[:1500])
    print("자격조사:", json.dumps(q, ensure_ascii=False)[:1500])
    out = C.replay(m, [row], {a.id: rec})[a.id]
    print(f"최종({a.variant}) {a.item}:", json.dumps(out[a.item], ensure_ascii=False)[:600])


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("grep")
    g.add_argument("regex")
    g.add_argument("--win", type=int, default=150)
    g.add_argument("--limit", type=int, default=30)
    g.add_argument("--per", type=int, default=2, help="공고당 보여줄 일치 수")
    g.add_argument("--meta", action="append", default=[], help="key=value 로 메타 필터(여러 번 가능)")
    g.add_argument("--dev", action="store_true", help="풀 대신 dev 200건에서 찾고 정답 위반 항목을 함께 찍는다")
    s = sp.add_parser("show")
    s.add_argument("id")
    s.add_argument("--max", type=int, default=15000)
    d = sp.add_parser("dev")
    d.add_argument("item")
    p = sp.add_parser("pred")
    p.add_argument("variant")
    p.add_argument("item")
    p.add_argument("--pool", default=STALE)
    w = sp.add_parser("why")
    w.add_argument("variant")
    w.add_argument("item")
    w.add_argument("id")
    w.add_argument("--pool", default=STALE)
    a = ap.parse_args()
    {"grep": cmd_grep, "show": cmd_show, "dev": cmd_dev, "pred": cmd_pred, "why": cmd_why}[a.cmd](a)


if __name__ == "__main__":
    main()
