# -*- coding: utf-8 -*-
"""build_focused_context 단위 검사 — 합성 레코드. python scripts/test_focused.py --variant fast105"""
import argparse, importlib.util, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def load(v):
    os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
    spec = importlib.util.spec_from_file_location("v", os.path.join(ROOT, "variants", v, "script.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

def rec_long():
    filler = "\n".join(f"과업 내용 설명 문장 {i} 입니다. 성실히 수행한다." for i in range(900))
    notice = ("1. 입찰에 부치는 사항\n추정가격 : 금 120,000,000원\n계약방법 : 제한경쟁\n" + "안내 문장.\n" * 50 +
              "3. 입찰참가자격\n가. 「중소기업기본법」 제2조에 따른 소기업 또는 소상공인으로서 확인서를 소지한 자\n"
              "나. 보안인력 50명 이상을 보유한 업체\n4. 제출서류\n가. 사업자등록증 1부\n" + filler)
    spec = filler + "\n모델명: DM500THZ\n" + filler
    return {"id": "T", "meta": {}, "docs": [{"type": "공고문", "doc_id": "a", "text": notice},
                                           {"type": "규격서", "doc_id": "b", "text": spec}]}

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--variant", default="fast105"); a = ap.parse_args()
    m = load(a.variant); bad = 0
    r = rec_long(); full = "\n".join(d["text"] for d in r["docs"])
    t = m.build_focused_context(r, 10000)
    checks = [
        ("예산 이하", len(t) <= 10000),
        ("규모 자격 줄", "소기업 또는 소상공인으로서 확인서를 소지한 자" in t),
        ("자격 문형(인력 보유)", "보안인력 50명 이상을 보유한 업체" in t),
        ("모델 코드", "모델명: DM500THZ" in t),
        ("금액", "추정가격 : 금 120,000,000원" in t),
        ("문서 머리표", "[규격서:b]" in t),
    ]
    prev = None
    for b in (10000, 8000, 6000, 4000, 3000, 2000):
        n = len(m.build_focused_context(r, b))
        checks.append((f"budget {b} 이하", n <= b))
        prev = n
    short = {"id": "S", "meta": {}, "docs": [{"type": "공고문", "doc_id": "a", "text": "짧은 공고\n소재지 서울"}]}
    checks.append(("짧은 공고는 기존과 동일", m.build_focused_context(short, 10000) == m.build_context(short, 10000)))
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name); bad += (not ok)
    print(f"검사 {len(checks)}건 · FAIL {bad}"); return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main())
