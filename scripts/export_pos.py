# -*- coding: utf-8 -*-
"""풀에서 우리가 **위반 1로 낸 칸**을 항목별 판독 파일로 뽑는다(정밀도 전수 판독용).

한 칸마다: 메타 요약 · 사실/자격조사의 관련 값 · 우리 근거 · 원문 발췌.
근거가 있는 항목은 원문에서 근거 위치 앞뒤를, 부재탐지형(v10·v11·v16·v18·v20)은 참가자격 절 전체를 싣는다.

    python scripts/export_pos.py ec243 --pool data/interim/dumps/fast241_sim1853_raw.jsonl --out data/interim/pos_audit
"""
import argparse
import gzip
import io
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402

ITEMS = [f"v{i}" for i in range(1, 25)]
ABSENCE = {"v10", "v11", "v16", "v18", "v20"}
META_KEYS = ("공고명", "업무구분", "계약방법", "낙찰방법", "적용계약법", "배정예산금액", "추정가격",
             "지역제한여부", "업종제한여부", "정보화사업여부", "공동수급방식", "재공고여부")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("variant")
    ap.add_argument("--pool", default=os.path.join(ROOT, "data", "interim", "dumps", "fast95_sim1853_raw.jsonl"))
    ap.add_argument("--items", default="")
    ap.add_argument("--n", type=int, default=0, help="항목당 최대 칸 수(0=전부, 넘으면 무작위 표본)")
    ap.add_argument("--ctx", type=int, default=700)
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "interim", "pos_audit"))
    a = ap.parse_args()
    items = [v for v in a.items.split(",") if v] or ITEMS
    os.makedirs(a.out, exist_ok=True)

    m = C.load_variant(a.variant)
    rows = [json.loads(l) for l in io.open(a.pool, encoding="utf-8")]
    ids = {r["id"] for r in rows}
    recs = {}
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        if r["id"] in ids:
            recs[r["id"]] = r
    rows = [r for r in rows if r["id"] in recs]
    raw = {r["id"]: r for r in rows}
    pred = C.replay(m, rows, recs)
    rnd = random.Random(0)
    for v in items:
        hit = sorted(i for i in pred if pred[i][v]["위반여부"] == 1)
        pick = hit if not a.n or len(hit) <= a.n else sorted(rnd.sample(hit, a.n))
        buf = [f"# {v} — 풀 {len(pred)}건 중 위반 1 로 낸 칸 {len(hit)}개, 여기 {len(pick)}개\n"]
        for i in pick:
            rec = recs[i]
            meta = rec["meta"]
            f = raw[i].get("fact") or {}
            q = raw[i].get("qual") or {}
            ev = str(pred[i][v].get("근거문구") or "")
            buf.append(f"\n==================== {i}")
            buf.append("메타: " + " | ".join(f"{k}={meta.get(k)}" for k in META_KEYS if k in meta))
            fs = {k: x for k, x in f.items() if x not in (None, False, [], "", "없음")}
            if fs:
                buf.append("사실조사: " + json.dumps(fs, ensure_ascii=False)[:600])
            q = {k: x for k, x in q.items() if x not in (None, False, [], "", "없음")}
            if q:
                buf.append("자격조사: " + json.dumps(q, ensure_ascii=False)[:600])
            try:
                buf.append(f"규모해석: {m.resolve_size(f)} · 경쟁제품후보: {meta.get('_경쟁제품후보')}")
            except Exception:
                pass
            buf.append(f"우리 근거: {ev[:400]}")
            text = m.full_text(rec)
            if v in ABSENCE or not ev:
                sec, ok = m._qual_section_text(rec)
                body = sec if ok else text[:6000]
                buf.append(f"[참가자격 절{'' if ok else ' 못 찾음 — 앞 6000자'}]\n{body[:7000]}")
            else:
                k = text.find(ev[:60])
                if k < 0:
                    k = text.find(ev[:25])
                lo = max(0, k - a.ctx) if k >= 0 else 0
                buf.append(f"[원문 발췌 @{k}]\n{text[lo:lo + 2 * a.ctx + len(ev)]}")
        with io.open(os.path.join(a.out, f"{v}.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(buf))
        print(v, len(hit), "→", len(pick))


if __name__ == "__main__":
    main()
