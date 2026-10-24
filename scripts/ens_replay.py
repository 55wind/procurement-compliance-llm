# -*- coding: utf-8 -*-
"""두 입력 방식(비례 절단 fast104 · 초점 문맥 fast105)의 사실을 필드별로 합쳐 재생한다 — GPU 없이 앙상블 효과를 잰다.

  요건 '있음' 필드(부재탐지 재료)는 OR — 한쪽이라도 요건을 봤으면 있음(부재 오탐을 줄인다).
  위반 쪽 필드는 AND — 둘 다 볼 때만(한쪽만의 오판을 거른다).
  묶음 판정(v1·v22·v23·v24)은 MODE 에 따라 AND/OR/B(초점만).
"""
import copy, csv, gzip, importlib.util, io, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("replay", os.path.join(ROOT, "scripts", "replay.py")); rp = importlib.util.module_from_spec(spec); spec.loader.exec_module(rp)
spec2 = importlib.util.spec_from_file_location("lr", os.path.join(ROOT, "scripts", "lp_replay.py")); lr = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(lr)

F_OR = ["소기업소상공인요구", "중소기업요구", "직접생산요구", "판로지원예외", "소프트웨어참여제한기재"]
F_AND = ["소프트웨어사업", "경쟁제품여부"]
Q_AND = ["실적제한", "실적기관한정", "지역제한"]


def merge(a, b, grp="AND"):
    r = copy.deepcopy(b)
    fa, fb = a.get("fact_raw"), r.get("fact_raw")
    if isinstance(fa, dict) and isinstance(fb, dict):
        for k in F_OR:
            if fa.get(k) and not fb.get(k):
                fb[k] = True
                for kk in ("규모확인서명", "규모근거", "직생근거"):
                    if not fb.get(kk) and fa.get(kk):
                        fb[kk] = fa[kk]
        for k in F_AND:
            fb[k] = bool(fa.get(k)) and bool(fb.get(k))
        if not fa.get("특정모델명") or str(fa.get("특정모델명")).lower() in ("null", "none", "없음"):
            fb["특정모델명"] = None
        if fa.get("확약서요구시점") != "입찰단계" and fb.get("확약서요구시점") == "입찰단계":
            fb["확약서요구시점"] = fa.get("확약서요구시점")
    qa, qb = a.get("qual_raw"), r.get("qual_raw")
    if isinstance(qa, dict) and isinstance(qb, dict):
        for k in Q_AND:
            qb[k] = bool(qa.get(k)) and bool(qb.get(k))
    ja, jb = a.get("judgment") or {}, r.get("judgment") or {}
    for v in ("v1", "v22", "v23", "v24"):
        if v in ja and v in jb:
            x, y = ja[v].get("위반여부") == 1, jb[v].get("위반여부") == 1
            z = (x and y) if grp == "AND" else (x or y) if grp == "OR" else y
            jb[v] = dict(jb[v], 위반여부=1 if z else 0)
    return r


def main():
    recs, labels = lr.load_dev()
    m = rp.load_module(sys.argv[1] if len(sys.argv) > 1 else "fast105")
    pairs = [("fast104lp_dev_raw.jsonl", "f105v2a_dev_raw.jsonl"), ("f104_r2_dev_raw.jsonl", "f105v2b_dev_raw.jsonl")]
    D = os.path.join(ROOT, "data", "interim", "dumps")
    for pa, pb in pairs:
        A = {json.loads(l)["id"]: json.loads(l) for l in io.open(os.path.join(D, pa), encoding="utf-8")}
        B = [json.loads(l) for l in io.open(os.path.join(D, pb), encoding="utf-8")]
        base, _ = rp.score(lr.replay_rows(m, B, copy.deepcopy(recs)), labels)
        out = [f"{pa[:10]}+{pb[:8]}: 초점만 {base:.4f}"]
        for g in ("AND", "OR", "B"):
            sc, rows = rp.score(lr.replay_rows(m, [merge(A[r['id']], r, g) for r in B], copy.deepcopy(recs)), labels)
            out.append(f"합침(묶음 {g}) {sc:.4f}")
        print(" | ".join(out))
    # 항목별(첫 쌍, 묶음 AND)
    A = {json.loads(l)["id"]: json.loads(l) for l in io.open(os.path.join(D, pairs[0][0]), encoding="utf-8")}
    B = [json.loads(l) for l in io.open(os.path.join(D, pairs[0][1]), encoding="utf-8")]
    _, r0 = rp.score(lr.replay_rows(m, B, copy.deepcopy(recs)), labels)
    _, r1 = rp.score(lr.replay_rows(m, [merge(A[r['id']], r, "AND") for r in B], copy.deepcopy(recs)), labels)
    for (v, f0, *_), (_, f1, tp, fp, fn) in zip(r0, r1):
        if abs(f1 - f0) > 1e-9:
            print(f"   {v} {f0:.3f} → {f1:.3f}  TP {tp} FP {fp} FN {fn}")


if __name__ == "__main__":
    main()
