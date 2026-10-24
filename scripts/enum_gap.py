# -*- coding: utf-8 -*-
"""참가자격 절 열거 번호의 **건너뜀**(가→다, 1)→3), ①→③)을 찾는다 — 주최측이 조항을 지워 위반을 심은 흔적 후보.
    python scripts/enum_gap.py"""
import csv, gzip, io, json, os, re, sys
from collections import Counter, defaultdict
sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import combo_search as C  # noqa: E402

HAN = "가나다라마바사아자차카타파하"
CIR = "①②③④⑤⑥⑦⑧⑨⑩"
RX_H = re.compile(r"^\s*([가-하])\s*[.)]\s*\S")
RX_N = re.compile(r"^\s*\(?(\d{1,2})\s*[)\.]\s*\S")
RX_C = re.compile(r"^\s*([①-⑩])\s*\S")


def gaps(lines):
    """같은 체계의 열거가 한 칸 이상 건너뛰는 곳 목록. 새 절(가 로 재시작)은 허용."""
    out = []
    for kind, rx, key in (("한", RX_H, lambda s: HAN.find(s)), ("숫", RX_N, lambda s: int(s) - 1), ("원", RX_C, lambda s: CIR.find(s))):
        prev = None
        for ln in lines:
            mm = rx.match(ln)
            if not mm:
                continue
            k = key(mm.group(1))
            if k < 0:
                continue
            if prev is not None and k == prev + 2:
                out.append((kind, prev, k, ln.strip()[:60]))
            prev = k
    return out


def qual_lines(m, rec):
    sec, ok = m._qual_section_text(rec)
    return [l for l in (sec or "").split("\n") if l.strip()] if ok else []


def main():
    m = C.load_variant("ec244")
    recs, labels = C.read_dev()
    ABS = ["v10", "v11", "v16", "v18", "v20"]
    ALL = [f"v{i}" for i in range(1, 25)]
    has = {i: bool(gaps(qual_lines(m, r))) for i, r in recs.items()}
    print("dev: 참가자격 절 번호 건너뜀이 있는 공고 비율")
    for v in ALL:
        pos = [i for i in recs if labels[i][v] == "1"]
        if pos:
            print(f"  {v:4s} 양성 {sum(has[i] for i in pos)}/{len(pos)}", end="")
            print("  ← 부재탐지" if v in ABS else "")
    neg = [i for i in recs if all(labels[i][v] != "1" for v in ALL)]
    print(f"  정상(위반 없음) {sum(has[i] for i in neg)}/{len(neg)}")
    anyabs = [i for i in recs if any(labels[i][v] == "1" for v in ABS)]
    other = [i for i in recs if i not in anyabs]
    print(f"  부재탐지 양성 있는 공고 {sum(has[i] for i in anyabs)}/{len(anyabs)} · 그 외 {sum(has[i] for i in other)}/{len(other)}")
    pool = [json.loads(l) for l in io.open(os.path.join(ROOT, "data", "interim", "pool1853.jsonl"), encoding="utf-8")]
    ph = [r["id"] for r in pool if gaps(qual_lines(m, r))]
    print(f"풀: {len(ph)}/{len(pool)} = {len(ph)/len(pool):.1%}")
    test = [json.loads(l) for l in gzip.open(os.path.join(ROOT, "data", "raw", "data", "test.jsonl.gz"), "rt", encoding="utf-8")]
    for r in test:
        g = gaps(qual_lines(m, r))
        if g:
            print("테스트", r["id"], g[:3])
    print("dev 건너뜀 예시:")
    for i in [i for i in recs if has[i]][:12]:
        print("  ", i, [v for v in ALL if labels[i][v] == "1"], gaps(qual_lines(m, recs[i]))[:2])


if __name__ == "__main__":
    main()
