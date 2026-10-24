# -*- coding: utf-8 -*-
"""변형끼리 비교하되 **오차와 함께** 낸다 — 어제 이걸 안 해서 틀렸다.

## 왜 필요한가

2026-08-30에 변형 M을 "예상 0.4959"라고 단정해서 제출했다. 실제는 0.4851이었다.
예측한 상승폭이 +0.0121인데 실제는 +0.0013 — 열 배 빗나갔다.

원인은 모델도 게이트도 아니고 **표본이었다.** 오탐률을 음성 20건에서 재서 실제 음성
수(항목당 ~193건)로 9.65배 환산한다. 20건에서 오탐 5건을 봤다면 95% 신뢰구간이
대략 1~9건이고, 환산하면 실제 오탐이 10~87건이다. 그 폭이 F1 추정을 크게 흔든다.

**추정기의 실측 오차(0.019)보다 작은 차이를 단정하면 안 된다.** 그걸 알려면 오차를
같이 계산해야 하는데, 어제는 점 추정만 냈다.

## 어떻게 재는가

오탐 수를 이항분포로 보고 Wilson 구간으로 오탐률의 상하한을 잡는다. 정탐/미탐도
양성 수가 5~8건뿐이라 같은 처리를 한다. 그 조합의 최악/최선으로 F1 구간을 낸다.

이 구간은 **양자화 차이(로컬 q4_0 vs 서버 int8)나 dev와 test의 분포 차이는 담지
않는다.** 표본 크기에서 오는 불확실성만이다. 실제 오차는 이보다 크다 — J' 제출에서
추정 0.4650 대 실제 0.4838(+0.019), M에서 0.4771 대 0.4851(+0.008)이었다.

    python scripts/compare_variants.py --dirs sweep sweep_calib --names J M
"""
import argparse
import csv
import io
import json
import math
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def wilson(k, n, z=1.96):
    """이항비율의 Wilson 구간. n이 작을 때 정규근사보다 정직하다."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def f1(tp, fp, fn):
    return 0.0 if tp <= 0 else 2 * tp / (2 * tp + fp + fn)


def load(d, v):
    p = os.path.join(ROOT, "data", "interim", d, f"{v}.json")
    if not os.path.exists(p):
        return None
    j = json.load(io.open(p, encoding="utf-8"))
    res = j.get("결과") or {}
    for k, r in res.items():
        if r.get("F1") is not None:
            calls = [c for c in j.get("호출별", []) if c.get("변형") == k and "오류" not in c]
            n_neg = sum(1 for c in calls if c.get("정답") == 0)
            return dict(r, _음성표본=n_neg or 20)
    return None


def macro_bootstrap(d, lab, N, only=None, iters=2000, seed=11):
    """호출 단위 재표집으로 Macro F1의 95% 구간을 만든다.

    항목별 구간을 그대로 더하는 것은 24항목의 오차가 완벽히 같은 방향으로 움직인다고
    보는 것이라 크게 과대평가한다. 실제로는 서로 독립이라 평균에서 상쇄된다.
    여기서는 그 상쇄를 직접 흉내 낸다 — 항목마다 양성 호출과 음성 호출을 각각
    복원추출해 재현율과 오탐률을 다시 뽑고, 실제 양성/음성 수로 환산해 F1을 계산한다.
    """
    import random
    rng = random.Random(seed)
    per = []
    for i in range(1, 25):
        v = f"v{i}"
        if only is not None and v not in only:
            continue
        p = os.path.join(ROOT, "data", "interim", d, f"{v}.json")
        if not os.path.exists(p):
            continue
        j = json.load(io.open(p, encoding="utf-8"))
        res = j.get("결과") or {}
        key = next((k for k, r in res.items() if r.get("F1") is not None), None)
        if key is None:
            continue
        calls = [c for c in j.get("호출별", []) if c.get("변형") == key and "오류" not in c]
        pos = [c.get("예측", 0) for c in calls if c.get("정답") == 1]
        neg = [c.get("예측", 0) for c in calls if c.get("정답") == 0]
        P = sum(1 for x in lab if str(x[v]).strip() in ("1", "1.0"))
        per.append((pos, neg, P, N - P))
    if not per:
        return None
    div = len(per) if only is not None else 24
    out = []
    for _ in range(iters):
        tot = 0.0
        for pos, neg, P, negN in per:
            if not pos or not neg:
                continue
            tp_r = sum(rng.choice(pos) for _ in pos) / len(pos)
            fp_r = sum(rng.choice(neg) for _ in neg) / len(neg)
            tp, fn, fp = tp_r * P, (1 - tp_r) * P, fp_r * negN
            tot += f1(tp, fp, fn)
        out.append(tot / div)
    out.sort()
    return out[int(0.025 * len(out))], out[int(0.975 * len(out))], iters


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dirs", nargs="+", required=True, help="data/interim 아래 스윕 디렉터리들")
    ap.add_argument("--names", nargs="+", required=True)
    ap.add_argument("--labels", default=os.path.join(ROOT, "data", "raw", "dev_labels.csv"))
    ap.add_argument("--common", action="store_true",
                    help="모든 변형이 측정한 항목만으로 비교한다(부분 측정끼리 붙일 때)")
    a = ap.parse_args()
    assert len(a.dirs) == len(a.names), "--dirs 와 --names 개수가 달라야 하지 않는다"

    lab = list(csv.DictReader(io.open(a.labels, encoding="utf-8-sig")))
    N = len(lab)

    # 부분 측정끼리 비교할 때는 24로 나누면 안 된다 — 안 잰 항목이 0점으로 들어가
    # "N 0.2355"처럼 완전히 잘못된 숫자가 나온다. 공통 항목만 세고 그 수로 나눈다.
    common = None
    if a.common:
        common = {f"v{i}" for i in range(1, 25)
                  if all(load(d, f"v{i}") for d in a.dirs)}
        order = sorted(common, key=lambda x: int(x[1:]))
        print(f"공통 측정 항목 {len(common)}개: {' '.join(order)}")
        print()

    print(f"{'항목':>5} " + " ".join(f"{n:>22}" for n in a.names))
    print("-" * (6 + 23 * len(a.names)))
    totals = {n: [0.0, 0.0, 0.0] for n in a.names}   # 점추정 · 하한 · 상한
    covered = {n: 0 for n in a.names}
    for i in range(1, 25):
        v = f"v{i}"
        P = sum(1 for x in lab if str(x[v]).strip() in ("1", "1.0"))
        neg = N - P
        if common is not None and v not in common:
            continue
        cells = []
        for d, name in zip(a.dirs, a.names):
            r = load(d, v)
            if not r:
                cells.append(f"{'—':>22}"); continue
            ns = r["_음성표본"]
            # 오탐률 구간 -> 실제 음성 수로 환산
            lo_r, hi_r = wilson(r["FP"], ns)
            fp_hat, fp_lo, fp_hi = r["FP"] * neg / ns, lo_r * neg, hi_r * neg
            # 재현율 구간 -> TP/FN 구간
            P_seen = r["TP"] + r["FN"]
            lo_rc, hi_rc = wilson(r["TP"], P_seen) if P_seen else (0.0, 1.0)
            tp_lo, tp_hi = lo_rc * P, hi_rc * P
            pt = f1(r["TP"] * P / max(P_seen, 1), fp_hat, (P_seen - r["TP"]) * P / max(P_seen, 1))
            lo = f1(tp_lo, fp_hi, P - tp_lo)
            hi = f1(tp_hi, fp_lo, P - tp_hi)
            totals[name][0] += pt; totals[name][1] += lo; totals[name][2] += hi
            covered[name] += 1
            cells.append(f"{pt:>6.3f} [{lo:.3f},{hi:.3f}]".rjust(22))
        print(f"{v:>5} " + " ".join(cells))

    print()
    div = len(common) if common is not None else 24
    boot = {n: macro_bootstrap(d, lab, N, only=common) for d, n in zip(a.dirs, a.names)}
    for n in a.names:
        c = covered[n]
        if not c:
            print(f"{n}: 측정된 항목 없음"); continue
        pt = totals[n][0] / div
        b = boot[n]
        if b:
            print(f"{n}: {div}항목 평균 F1 {pt:.4f}  "
                  f"95% [{b[0]:.4f}, {b[1]:.4f}]  (측정 {c}/24항목)")
        else:
            print(f"{n}: {div}항목 평균 F1 {pt:.4f}   (측정 {c}/24항목)")
    if len(a.names) == 2:
        n0, n1 = a.names
        d = (totals[n1][0] - totals[n0][0]) / div
        print(f"\n차이 {d:+.4f}")
        b0, b1 = boot[n0], boot[n1]
        if b0 and b1:
            w = max(b0[1] - b0[0], b1[1] - b1[0]) / 2
            print(f"각 변형의 95% 반폭 약 ±{w:.4f}")
            if abs(d) < w:
                print("**차이가 자체 오차보다 작다 — 이 표본으로는 우열을 단정할 수 없다.**")
                print("   음성 표본을 늘리거나, 더 큰 변경을 시도할 것.")
            else:
                print("차이가 표본 오차를 넘는다.")
        print("\n주의: 이 구간은 표본 크기만 담는다. 양자화(q4_0 vs int8)와 dev/test 분포")
        print("      차이는 안 담긴다. 실측 오차는 J' +0.019, M +0.008이었다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
