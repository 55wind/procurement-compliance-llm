# -*- coding: utf-8 -*-
"""스윕 결과를 **고칠 수 있는 형태**로 바꾼다 — 어느 항목이, 어느 방향으로 틀렸는가.

## 이 스크립트가 답하는 것

`probe_sweep.py`는 항목별 TP/FP/FN/TN을 준다. 그것만으로는 무엇을 고칠지 모른다.
지표가 양성 클래스 F1의 평균이라 **처방이 항목마다 반대**이기 때문이다:

  - FN이 많다(과소 발사) -> 판정 기준이 너무 좁거나 게이트가 양성을 막고 있다. 넓혀야 한다.
  - FP가 많다(남발)      -> 기준이 너무 넓다. 좁혀야 한다.
  - 둘 다 많다           -> 기준이 항목을 잘못 겨냥하고 있다. 다시 써야 한다.

그래서 항목을 F1 오름차순으로 세우고, 각 항목마다 **모델이 실제로 뭐라고 했는지**
(`검토` 필드)를 틀린 사례에서 뽑아 같이 보여준다. §21·§27에서 확인했듯 이 모델에게
검토 필드는 유일한 추론 자리이고, 거기에 오판의 이유가 적혀 있다.

## 게이트를 따로 세는 이유

게이트(`gate_passes`)가 양성을 막으면 그 항목은 **LLM을 부르기도 전에** FN이 된다.
프롬프트를 아무리 고쳐도 안 고쳐지는 손실이라 원인이 완전히 다르다. 그래서
게이트에 막힌 양성을 별도 열로 뺀다 — 여기 숫자가 0이 아니면 그 게이트부터 봐야 한다.

    python scripts/sweep_report.py
    python scripts/sweep_report.py --item v7 --show 8
"""
import argparse
import glob
import io
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def item_no(p):
    m = re.search(r"v(\d+)", os.path.basename(p))
    return int(m.group(1)) if m else 999


def load_all(outdir, variant):
    rows = {}
    for p in sorted(glob.glob(os.path.join(outdir, "v*.json")), key=item_no):
        v = os.path.basename(p)[:-5]
        try:
            d = json.load(io.open(p, encoding="utf-8"))
        except Exception as e:
            rows[v] = {"오류": f"{type(e).__name__}: {e}"}
            continue
        r = (d.get("결과") or {}).get(variant)
        if not r:
            rows[v] = {"오류": "결과 없음(미완)"}
            continue
        calls = [c for c in d.get("호출별", []) if c.get("변형") == variant]
        r = dict(r)
        r["_호출"] = calls
        # 게이트에 막힌 양성 — LLM을 부르기도 전에 진 FN이다.
        r["게이트_양성차단"] = sum(1 for c in calls
                                if c.get("게이트차단") and c.get("정답") == 1)
        rows[v] = r
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default=os.path.join(ROOT, "data", "interim", "sweep"))
    ap.add_argument("--variant", default="fast")
    ap.add_argument("--item", default=None, help="이 항목만 자세히")
    ap.add_argument("--show", type=int, default=3, help="항목당 보여줄 오판 사례 수")
    ap.add_argument("--names", default=os.path.join(ROOT, "docs", "items.md"))
    a = ap.parse_args()

    rows = load_all(a.outdir, a.variant)
    if not rows:
        print("결과가 없다. probe_sweep.py를 먼저 돌릴 것."); return 1

    names = {}
    if os.path.exists(a.names):
        for line in io.open(a.names, encoding="utf-8"):
            m = re.match(r"\|\s*(v\d+)\s*\|\s*([^|]+)\|", line)
            if m:
                names[m.group(1)] = m.group(2).strip()

    ok = {v: r for v, r in rows.items() if r.get("F1") is not None}
    print(f"변형 {a.variant} · 측정된 항목 {len(ok)}/{len(rows)}\n")
    print(f"{'항목':>5} {'F1':>6} {'정밀도':>6} {'재현율':>6} {'TP':>3} {'FP':>3} {'FN':>3} "
          f"{'게이트FN':>7}  진단")
    print("-" * 78)
    for v, r in sorted(ok.items(), key=lambda kv: kv[1]["F1"]):
        p, rc = r.get("정밀도"), r.get("재현율")
        if r["FN"] > r["FP"] and r["FN"] > 0:
            dx = "과소 발사 — 기준을 넓혀야"
        elif r["FP"] > r["FN"] and r["FP"] > 0:
            dx = "남발 — 기준을 좁혀야"
        elif r["FP"] == r["FN"] == 0:
            dx = "완벽"
        else:
            dx = "양방향 오류 — 기준 재작성"
        if r["게이트_양성차단"]:
            dx += f" · 게이트가 양성 {r['게이트_양성차단']}건 차단"
        print(f"{v:>5} {r['F1']:>6.3f} {str(p):>6} {str(rc):>6} "
              f"{r['TP']:>3} {r['FP']:>3} {r['FN']:>3} {r['게이트_양성차단']:>7}  {dx}")
    for v, r in rows.items():
        if r.get("F1") is None:
            print(f"{v:>5}   —    (무효: {r.get('무효') or r.get('오류','?')})")

    if ok:
        avg = sum(r["F1"] for r in ok.values()) / len(ok)
        dead = [v for v, r in ok.items() if r["F1"] == 0]
        weak = [v for v, r in ok.items() if 0 < r["F1"] < 0.5]
        print(f"\nF1 평균 {avg:.4f} (측정된 {len(ok)}항목)")
        print(f"F1 = 0  : {' '.join(dead) if dead else '없음'}"
              + (f"   <- 각각 전체를 {1/24:.4f}씩 깎는다" if dead else ""))
        print(f"F1 < 0.5: {' '.join(weak) if weak else '없음'}")

    # 오판 사례 — 모델이 뭐라고 했는지
    targets = [a.item] if a.item else [v for v, r in sorted(
        ok.items(), key=lambda kv: kv[1]["F1"])[:5]]
    for v in targets:
        r = rows.get(v)
        if not r or r.get("F1") is None:
            continue
        print(f"\n{'='*78}\n{v} {names.get(v,'')} · F1 {r['F1']:.3f}")
        bad = [c for c in r["_호출"]
               if c.get("정답") != c.get("예측") and "오류" not in c]
        for c in bad[:a.show]:
            kind = "FN(놓침)" if c["정답"] == 1 else "FP(오탐)"
            gate = " [게이트차단]" if c.get("게이트차단") else ""
            print(f"\n  {kind}{gate} {c['id']}")
            if c.get("검토"):
                print(f"    검토: {c['검토'][:280]}")
            if c.get("근거문구"):
                print(f"    근거: {c['근거문구'][:180]}")
        if not bad:
            print("  오판 없음")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
