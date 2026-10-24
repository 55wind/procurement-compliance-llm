# -*- coding: utf-8 -*-
"""fast200 1단계 — 전 문서 후보 색인.

지금 파이프라인은 초점 문맥 10,000자(본문의 72%)만 모델에 보여 주고 "요건이 없다"까지 판정한다.
부재탐지형(v10·v11·v16·v18·v20)은 그 선언이 곧 위반 판정이라 커버리지가 곧 정확도다.

여기서는 **코드가 전 문서를 훑어** 가족별 후보 줄만 모은다. 모델은 텍스트를 뒤지는 대신
후보 줄을 읽고 판정만 한다. 토큰은 줄어들고 커버리지는 100%가 된다.

    python scripts/cand_index.py            # 풀 1,853건에서 크기 분포를 잰다
"""
import gzip
import io
import json
import os
import re
import statistics as st
import sys
from typing import Any, Dict, List, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FAMILIES: List[Tuple[str, "re.Pattern"]] = [
    ("규모", re.compile(r"중소\s*기업|소\s*기업|소상공인|확인서|우선\s*조달|판로\s*지원")),
    ("직생", re.compile(r"직접\s*생산")),
    ("실적", re.compile(r"실적")),
    ("지역", re.compile(r"소재지|소재한|소재하는|관내|본점|주된\s*영업소|지역\s*제한")),
    ("업종", re.compile(r"업종|면허|등록한\s*(?:자|업체)|허가")),
    ("확약서", re.compile(r"확약서|협약서|기술\s*지원|물품\s*공급|A\s*/\s*S")),
    ("SW", re.compile(r"소프트\s*웨어|정보\s*시스템|대기업|중견\s*기업|참여\s*제한")),
    ("공동", re.compile(r"공동\s*수급|공동\s*도급|분담|지분|구성원")),
    ("설명회", re.compile(r"설명회|현장\s*설명")),
    ("금액", re.compile(r"추정\s*가격|기초\s*금액|배정\s*예산|사업\s*예산|계약\s*방법|입찰\s*방법")),
    ("모델", re.compile(r"제조사|제조회사|모델\s*명|상표|제품\s*명|규\s*격\s*[:：]")),
    ("동등", re.compile(r"동등|호환|상당\s*(?:제품|품)")),
]
RX_REQ = re.compile(r"소지|보유|갖춘|이어야|여야|로서|에\s*한|한함|제한|참가\s*(?:할|가능|자격)|제출하여야|요구")
RX_HEAD = re.compile(r"^\s*(?:제?\s*\d{1,2}\s*[.)]|\(\s*\d{1,2}\s*\)|[IVX]{1,4}\.|[Ⅰ-Ⅹ]\.?|[가-하]\s*[.)]|[①-⑳]|[□■◈◎▣◆●○▶])\s*\S")
PER_FAMILY = 10          # 가족당 최대 줄 수 — 요건 줄 우선
LINE_CAP = 220           # 한 줄 최대 길이


def index_notice(rec: Dict[str, Any], per_family: int = PER_FAMILY) -> Dict[str, List[Tuple[str, str]]]:
    """공고의 **모든 문서**를 훑어 가족별 후보 줄을 모은다. 반환 = {가족: [(출처, 줄)]}."""
    out: Dict[str, List[Tuple[int, str, str]]] = {f: [] for f, _ in FAMILIES}
    for d in rec.get("docs") or []:
        dtype, did = d.get("type") or "", d.get("doc_id") or ""
        head = ""
        for li, raw in enumerate((d.get("text") or "").split("\n")):
            s = raw.strip()
            if not s:
                continue
            if len(s) <= 60 and RX_HEAD.match(s):
                head = s
            for fam, rx in FAMILIES:
                if rx.search(s):
                    # 요건 동사가 같은 줄에 있으면 0순위, 절 제목을 물고 있으면 1순위, 나머지 2순위
                    pri = 0 if RX_REQ.search(s) else (1 if head else 2)
                    src = f"{dtype}:{li + 1}"
                    line = s[:LINE_CAP] if not head or head == s else f"[{head[:40]}] {s[:LINE_CAP]}"
                    out[fam].append((pri, src, line))
                    break
    ranked: Dict[str, List[Tuple[str, str]]] = {}
    for fam, items in out.items():
        items.sort(key=lambda x: x[0])
        seen, keep = set(), []
        for _pri, src, line in items:
            if line in seen:
                continue
            seen.add(line)
            keep.append((src, line))
            if len(keep) >= per_family:
                break
        if keep:
            ranked[fam] = keep
    return ranked


def render(idx: Dict[str, List[Tuple[str, str]]]) -> str:
    """모델에게 줄 텍스트. 가족이 통째로 비면 '후보 없음'을 **명시**한다 — 부재 판정의 근거다."""
    blocks = []
    for fam, _rx in FAMILIES:
        rows = idx.get(fam)
        if rows:
            body = "\n".join(f"  ({src}) {line}" for src, line in rows)
        else:
            body = "  (전 문서를 훑었으나 해당 어휘가 없음)"
        blocks.append(f"[{fam}]\n{body}")
    return "\n".join(blocks)


def demo() -> None:
    rec = {"docs": [{"type": "공고문", "doc_id": "d1", "text":
                     "1. 입찰 참가 자격\n가. 중소기업확인서를 소지한 자\n나. 직접생산확인증명서를 보유한 업체\n"
                     "다. 기타 사항은 관련 법령에 따른다\n"},
                    {"type": "규격서", "doc_id": "d2", "text": "제조사: 삼성전자\n모델명: AM160NXGGBH1\n"}]}
    idx = index_notice(rec)
    assert "규모" in idx and any("중소기업확인서" in ln for _s, ln in idx["규모"]), idx
    assert "직생" in idx and any("직접생산확인증명서" in ln for _s, ln in idx["직생"]), idx
    assert any("삼성전자" in ln for _s, ln in idx.get("모델", [])), idx
    assert "설명회" not in idx, "없는 가족은 키가 없어야 한다"
    assert "(전 문서를 훑었으나 해당 어휘가 없음)" in render(idx)
    assert idx["규모"][0][0].startswith("공고문:"), "출처가 붙어야 한다"
    print("demo OK")


def main() -> None:
    if "--demo" in sys.argv:
        return demo()
    ids = {json.loads(l)["id"] for l in io.open(
        os.path.join(ROOT, "data", "interim", "dumps", "fast95_sim1853_raw.jsonl"), encoding="utf-8")}
    sizes, lines, full = [], [], []
    empt = {f: 0 for f, _ in FAMILIES}
    n = 0
    for raw in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        rec = json.loads(raw)
        if rec["id"] not in ids:
            continue
        n += 1
        idx = index_notice(rec)
        txt = render(idx)
        sizes.append(len(txt))
        lines.append(sum(len(v) for v in idx.values()))
        full.append(sum(len(d.get("text") or "") for d in rec["docs"]))
        for f, _ in FAMILIES:
            empt[f] += 0 if idx.get(f) else 1
    print(f"공고 {n}건")
    print(f"색인 텍스트: 중앙값 {int(st.median(sizes)):,}자 · 평균 {int(st.mean(sizes)):,} · 최대 {max(sizes):,}")
    print(f"원문 대비:   중앙값 {st.median(sizes) / st.median(full):.1%} (원문 중앙값 {int(st.median(full)):,}자)")
    print(f"후보 줄 수:  중앙값 {int(st.median(lines))} · 최대 {max(lines)}")
    print("가족별 '후보 없음' 비율:")
    for f, _ in FAMILIES:
        print(f"  {f:6s} {empt[f] / n:6.1%}")


if __name__ == "__main__":
    main()
