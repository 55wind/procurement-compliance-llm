# -*- coding: utf-8 -*-
"""dev_labels.csv에서 항목별 위반 예시 문구를 뽑아 제출 스크립트에 넣을 블록을 만든다.

## 왜 이게 규칙상 허용인가

규칙의 금지 조항은 "공고 샘플 간 정보 결합 — 다른 공고의 정보·**예측값·통계로 보정**은
금지"다. 이건 추론 시점에 한 공고의 판정을 다른 공고의 결과로 흔드는 것을 막는 조항이고,
그래서 바로 옆에 "한 공고 내 문서 분할 추론 후 종합은 허용"이라는 대비가 붙어 있다.

반대로 허용 조항은 "대회 제공 데이터·자료 자유 활용", "**자가 라벨링 전면 허용** — 무라벨
20,000건에 직접 라벨 생성. 방법 제한 없음", "재현 가능성: … 자가 라벨링 사용 시 라벨 생성
코드·프롬프트·절차도 재현 대상"이다. 파인튜닝과 학습 가중치가 **둘 다 금지**된 상태에서
자가 라벨링이 성립하려면 만든 라벨을 프롬프트에 넣는 것 외에 쓸 방법이 없다.
즉 라벨된 제공 데이터를 프롬프트 예시로 쓰는 것은 주최측이 전제한 사용법이다.

게다가 여기 들어가는 예시는 **모든 평가 공고에 대해 동일한 고정 문자열**이다. 특정 공고의
판정 결과가 다른 공고로 새어 나가는 경로가 없다.

대회 안내도 dev를 "**항목별 판정 유형 예시 세트**"라고 부른다. 예시로 쓰라는 뜻이다.

## 재료

dev 200건의 근거 문구 54개. 전부 해당 공고 원문의 부분문자열임을 확인했다(54/54).
부재탐지형 5항목(v10·v11·v16·v18·v20)은 인용할 원문이 없으므로 예시도 없다.

    python scripts/build_examples.py --out variants/fewshot/examples_block.py
"""
import argparse
import csv
import gzip
import io
import json
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ABSENCE = {10, 11, 16, 18, 20}


def collect(max_per_item: int, max_chars: int):
    labels = os.path.join(ROOT, "data", "raw", "dev_labels.csv")
    devgz = os.path.join(ROOT, "data", "raw", "dev.jsonl.gz")
    rows = list(csv.DictReader(io.open(labels, encoding="utf-8-sig")))
    recs = {}
    with gzip.open(devgz, "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            recs[r["id"]] = "\n".join(d["text"] for d in r["docs"])

    out, dropped = {}, 0
    for i in range(1, 25):
        v = f"v{i}"
        if i in ABSENCE:
            continue
        cands = []
        for r in rows:
            if str(r[v]).strip() not in ("1", "1.0"):
                continue
            q = (r.get(f"e{i}") or "").strip()
            if not q:
                continue
            # 원문 대조 — 통과하지 못하는 문구는 예시로도 쓰지 않는다.
            if q not in recs.get(r["id"], ""):
                dropped += 1
                continue
            cands.append(q)
        # 짧은 것부터. 짧은 인용이 프롬프트도 싸고, 대회 안내가 권하는
        # "위반 부분만 좁게 인용"의 본보기이기도 하다.
        cands = sorted(set(cands), key=len)
        picked = [q[:max_chars] for q in cands[:max_per_item]]
        if picked:
            out[v] = picked
    return out, dropped


def render(ex) -> str:
    L = ['# ===== 항목별 위반 문구 예시 (scripts/build_examples.py 생성) =====',
         '# dev 200건의 근거 문구에서 뽑았다. 전부 해당 공고 원문의 부분문자열임을 확인했다.',
         '# 규칙 근거는 그 스크립트의 docstring 참조. 부재탐지형 5항목은 인용할 원문이 없다.',
         'EXAMPLES: Dict[str, List[str]] = {']
    for v, qs in sorted(ex.items(), key=lambda kv: int(kv[0][1:])):
        L.append(f'    "{v}": [')
        for q in qs:
            L.append("        " + json.dumps(q, ensure_ascii=False) + ",")
        L.append("    ],")
    L.append("}")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-per-item", type=int, default=2)
    ap.add_argument("--max-chars", type=int, default=200)
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "interim", "examples_block.py"))
    a = ap.parse_args()
    ex, dropped = collect(a.max_per_item, a.max_chars)
    block = render(ex)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    io.open(a.out, "w", encoding="utf-8", newline="\n").write(block)
    n = sum(len(q) for qs in ex.values() for q in qs)
    print(f"{a.out}")
    print(f"항목 {len(ex)}/19 (부재탐지 5 제외) · 예시 {sum(len(q) for q in ex.values())}개 "
          f"· {n:,}자 (약 {n / 1.63:,.0f} 토큰) · 원문대조 탈락 {dropped}")
    miss = [f"v{i}" for i in range(1, 25) if i not in ABSENCE and f"v{i}" not in ex]
    if miss:
        print("예시 없는 항목:", ", ".join(miss))
    only1 = [v for v, qs in ex.items() if len(qs) == 1]
    print(f"예시 1개뿐인 항목 {len(only1)}: {', '.join(sorted(only1, key=lambda v: int(v[1:])))}")


if __name__ == "__main__":
    raise SystemExit(main())
