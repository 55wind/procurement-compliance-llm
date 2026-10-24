"""항목별 근거 조문의 **본문**을 뽑아 정적 인덱스로 만든다.

항목표.json의 표기규칙은 "항목→조문은 판정기준상 고정 매핑이다"라고 못박는다. 즉 검색이
필요한 문제가 아니라 조회 문제다. BM25/임베딩 RAG는 검색 오차만 얹을 뿐이다. 여기서는
법령패키지의 txt를 조 단위로 파싱하고, 항목표의 조문 참조를 그 본문으로 해석한다.

결과는 submit/model/ 에 넣는 정적 자산이다(평가 서버는 인터넷이 차단되어 있다).

주의: 결과물은 아직 어느 제출본에도 배선하지 않았다. 조문 본문을 프롬프트에 넣으면
문서가 밀려나는데(24항목 전부면 약 22,000 토큰), 그게 이득인지는 고정 모델 없이 잴 수 없다.
docs/findings.md §9 참조.

    python scripts/build_law_index.py
    python scripts/build_law_index.py --max-chars 400   # 그룹 호출(변형 B)에 맞춘 크기
"""

import argparse
import json
import re
from pathlib import Path
import sys

# 콘솔이 cp949인 Windows에서 한글·특수문자 출력이 UnicodeEncodeError로 죽는 것을 막는다.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

LAW_DIR = Path("data/raw/data/법령패키지/법령")
ITEM_TABLE = Path("data/raw/data/항목표.json")

# 항목표가 쓰는 약칭 → 법령패키지 파일명. 긴 이름부터 맞춰야 부분 일치로 잘못 잡히지 않는다.
ALIASES = [
    ("국가계약법 시행규칙", "국가를 당사자로 하는 계약에 관한 법률 시행규칙"),
    ("국가계약법 시행령", "국가를 당사자로 하는 계약에 관한 법률 시행령"),
    ("국가계약법", "국가를 당사자로 하는 계약에 관한 법률"),
    ("지방계약법 시행규칙", "지방자치단체를 당사자로 하는 계약에 관한 법률 시행규칙"),
    ("지방계약 법시행규칙", "지방자치단체를 당사자로 하는 계약에 관한 법률 시행규칙"),
    ("지방계약법시행규칙", "지방자치단체를 당사자로 하는 계약에 관한 법률 시행규칙"),
    ("지방계약법 시행령", "지방자치단체를 당사자로 하는 계약에 관한 법률 시행령"),
    ("지방계약법", "지방자치단체를 당사자로 하는 계약에 관한 법률"),
    ("중소기업제품 구매촉진 및 판로지원에 관한 법률 시행규칙",
     "중소기업제품 구매촉진 및 판로지원에 관한 법률 시행규칙"),
    ("중소기업제품 구매촉진 및 판로지원에 관한 법률 시행령",
     "중소기업제품 구매촉진 및 판로지원에 관한 법률 시행령"),
    ("중소기업제품 구매촉진 및 판로지원에 관한 법률",
     "중소기업제품 구매촉진 및 판로지원에 관한 법률"),
    ("소프트웨어 진흥법 시행령", "소프트웨어 진흥법 시행령"),
    ("소프트웨어진흥법 시행령", "소프트웨어 진흥법 시행령"),
    ("소프트웨어 진흥법", "소프트웨어 진흥법"),
    ("소프트웨어진흥법", "소프트웨어 진흥법"),
    ("중소기업기본법 시행령", "중소기업기본법 시행령"),
    ("중소기업기본법", "중소기업기본법"),
    ("소상공인기본법 시행령", "소상공인기본법 시행령"),
    ("소상공인기본법", "소상공인기본법"),
    ("정부 입찰·계약 집행기준", "(계약예규) 정부 입찰·계약 집행기준"),
    ("정부입찰계약집행기준", "(계약예규) 정부 입찰·계약 집행기준"),
    ("공동계약운용요령", "(계약예규) 공동계약운용요령"),
    ("지방자치단체 입찰 및 계약 집행기준", "지방자치단체 입찰 및 계약 집행기준"),
    ("지방자치단체 입찰 및 계약집행기준", "지방자치단체 입찰 및 계약 집행기준"),
    ("지방자치단체 입찰시 낙찰자 결정기준", "지방자치단체 입찰시 낙찰자 결정기준"),
    ("중소기업자간 경쟁제품 직접생산 확인기준", "중소기업자간 경쟁제품 직접생산 확인기준"),
    ("중소기업자간 경쟁제품 및 공사용자재 직접구매 대상 품목 지정 내역",
     "중소기업자간 경쟁제품 및 공사용자재 직접구매 대상 품목 지정 내역"),
    ("중소 소프트웨어사업자의 사업 참여 지원에 관한 지침",
     "중소 소프트웨어사업자의 사업 참여 지원에 관한 지침"),
]

# 참조 문자열에서 "제N조" (+ 이어지는 "제M항")을 뽑는다.
REF_RE = re.compile(r"제\s*(\d+)\s*조(?:의\s*(\d+))?((?:\s*제\s*\d+\s*항)*)")
HANG_RE = re.compile(r"제\s*(\d+)\s*항")
HANG_MARKS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮"


def parse_articles(text: str) -> dict[str, list[dict[str, str]]]:
    """법령 전문을 조 단위로 자른다. 키는 '21' 또는 '2-2'(제2조의2).

    같은 조 번호가 한 파일에 여러 번 나오는 법령이 있다(공동계약운용요령은 표준협정서
    유형별로 제1조부터 다시 시작한다). 덮어쓰면 뒤엣것만 남으므로 리스트로 모은다.
    """
    heads = list(re.finditer(r"^제(\d+)조(?:의(\d+))?\(([^)]*)\)", text, re.M))
    out: dict[str, list[dict[str, str]]] = {}
    for i, m in enumerate(heads):
        key = m.group(1) if not m.group(2) else f"{m.group(1)}-{m.group(2)}"
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out.setdefault(key, []).append(
            {"제목": m.group(3), "본문": text[m.start():end].strip()}
        )
    return out


def take_hangs(body: str, hangs: list[int]) -> str:
    """조 본문에서 지정된 항만 남긴다. 항 표시(①②…)가 없으면 원문 그대로."""
    if not hangs:
        return body
    parts = re.split(r"(?m)^\s*(?=[" + HANG_MARKS + r"])", body)
    if len(parts) <= 1:
        return body
    head, paras = parts[0], parts[1:]
    picked = [p for p in paras if p.strip()[:1] in {HANG_MARKS[h - 1] for h in hangs if 1 <= h <= len(HANG_MARKS)}]
    return (head + "".join(picked)).strip() if picked else body


def load_laws() -> dict[str, dict[str, dict[str, str]]]:
    laws = {}
    for p in sorted(LAW_DIR.glob("*.txt")):
        laws[p.stem] = parse_articles(p.read_text(encoding="utf-8"))
    return laws


def resolve(ref: str, laws: dict, max_chars: int) -> list[dict]:
    """'국가계약법 시행령 제21조 국가계약법 시행규칙 제25조' 같은 문자열을 조문 본문으로."""
    hits, seen = [], set()
    # 약칭이 나타나는 위치를 모두 찾아, 그 뒤에 오는 조 번호들을 그 법령에 귀속시킨다.
    marks = []
    for alias, filename in ALIASES:
        start = 0
        while (i := ref.find(alias, start)) != -1:
            marks.append((i, len(alias), filename))
            start = i + 1
    marks.sort()
    # 같은 위치에서 시작하는 약칭이 여럿이면 가장 긴 것만 남긴다.
    pruned = []
    for pos, ln, fn in marks:
        if pruned and pos < pruned[-1][0] + pruned[-1][1]:
            if ln > pruned[-1][1]:
                pruned[-1] = (pos, ln, fn)
            continue
        pruned.append((pos, ln, fn))

    for idx, (pos, ln, filename) in enumerate(pruned):
        seg_end = pruned[idx + 1][0] if idx + 1 < len(pruned) else len(ref)
        for m in REF_RE.finditer(ref, pos + ln, seg_end):
            key = m.group(1) if not m.group(2) else f"{m.group(1)}-{m.group(2)}"
            arts = laws.get(filename, {}).get(key)
            if not arts:
                hits.append({"법령": filename, "조": f"제{key}조", "상태": "본문없음"})
                continue
            hangs = [int(h) for h in HANG_RE.findall(m.group(3) or "")]
            tag = (filename, key, tuple(hangs))
            if tag in seen:
                continue
            seen.add(tag)
            # 같은 조 번호가 여러 개면 가장 긴 것(본칙일 가능성이 높다)을 쓴다.
            art = max(arts, key=lambda a: len(a["본문"]))
            body = take_hangs(art["본문"], hangs)
            hits.append({
                "법령": filename,
                "조": f"제{key}조" + ("".join(f" 제{h}항" for h in hangs) if hangs else ""),
                "제목": art["제목"],
                "본문": body[:max_chars] + ("…" if len(body) > max_chars else ""),
                "전체길이": len(body),
                "동명조문수": len(arts),
            })
    return hits


# 조 번호가 없는 참조 - 예규가 장·절·번호 항목 구조를 쓰는 경우다.
# 참조 문자열의 특징적인 소제목으로 해당 구간을 잘라낸다. 구간 시작/끝을 소제목으로
# 잡으므로 법령 개정이 없는 스냅샷에서는 안정적이다.
SECTION_PINS = {
    # (항목, 계약법) -> (파일명, 시작 소제목, 끝 소제목)
    ("v4", "지방계약법"): ("지방자치단체 입찰 및 계약 집행기준",
                        "7. 계약담당자 주의사항", "제2장"),
    ("v9", "지방계약법"): ("지방자치단체 입찰 및 계약 집행기준",
                        "7. 계약담당자 주의사항", "제2장"),
    # v21은 "공동 5%(10%)" - 최소지분율 조항이 대상이다. 이 파일에는 제9조가 둘 있다.
    # 본칙 제9조(공동수급체의 구성) ⑤가 "공동이행 10% 이상, 주계약자관리 5% 이상"을 정하고,
    # 표준협정서 제9조(구성원의 출자비율)는 빈칸 서식이라 판정 근거가 못 된다.
    ("v21", "국가계약법"): ("(계약예규) 공동계약운용요령", "제9조(공동수급체의 구성)", "제10조("),
    # 제6장 공동계약 운영요령 전체는 2만 5천 자다. 항목이 가리키는 것은 최소지분율
    # 조항 하나이므로 그 소항목만 잘라 온다.
    ("v21", "지방계약법"): ("지방자치단체 입찰 및 계약 집행기준",
                         "구성원별 계약참여 최소지분율", "나. 공동수급체 대표자"),
}


def pinned_section(key: tuple, max_chars: int) -> list[dict]:
    """SECTION_PINS로 지정된 구간을 잘라 온다."""
    if key not in SECTION_PINS:
        return []
    filename, start_mark, end_mark = SECTION_PINS[key]
    path = LAW_DIR / f"{filename}.txt"
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    # 목차가 아니라 본문에서 찾는다 - 목차 줄에는 점선(···)이 붙는다.
    i = -1
    for m in re.finditer(re.escape(start_mark), text):
        line_end = text.find("\n", m.start())
        if "·" not in text[m.start():line_end if line_end > 0 else len(text)]:
            i = m.start()
            break
    if i < 0:
        return []
    j = text.find(end_mark, i + len(start_mark))
    body = text[i: j if j > 0 else i + max_chars * 3].strip()
    return [{
        "법령": filename,
        "조": start_mark,
        "제목": start_mark,
        "본문": body[:max_chars] + ("…" if len(body) > max_chars else ""),
        "전체길이": len(body),
        "출처": "구간지정",
    }]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/interim/law_index.json",
                    help="아직 어느 제출본에도 배선하지 않았으므로 기본 출력은 submit/ 밖이다. "
                         "배선할 때 submit/model/ 로 복사할 것 - 그 전에는 zip에 죽은 무게로만 들어간다.")
    ap.add_argument("--max-chars", type=int, default=900, help="조문 1건당 본문 글자 상한")
    args = ap.parse_args()

    laws = load_laws()
    print(f"법령 {len(laws)}건 · 조문 {sum(len(v) for v in laws.values()):,}개")

    table = json.loads(ITEM_TABLE.read_text(encoding="utf-8"))["항목"]
    index, unresolved = {}, []
    for v, it in table.items():
        entry = {"항목명": it["항목명"], "부재탐지": it["부재탐지"]}
        for law_key in ("국가계약법", "지방계약법"):
            ref = it.get(law_key) or ""
            arts = resolve(ref, laws, args.max_chars)
            if not arts:
                arts = pinned_section((v, law_key), args.max_chars)
            entry[law_key] = arts
            for a in arts:
                if a.get("상태") == "본문없음":
                    unresolved.append((v, law_key, a["법령"], a["조"]))
            if ref and not arts:
                unresolved.append((v, law_key, "(약칭 미매칭)", ref[:60]))
        index[v] = entry

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")

    sizes = {
        v: sum(len(a.get("본문", "")) for k in ("국가계약법", "지방계약법") for a in e[k])
        for v, e in index.items()
    }
    per_law = {
        v: sum(len(a.get("본문", "")) for a in e["국가계약법"]) for v, e in index.items()
    }
    print(f"\n{out}  {out.stat().st_size / 1024:.0f}KB")
    print(f"항목별 조문 본문 글자수(국가계약법 쪽만): "
          f"합계 {sum(per_law.values()):,} · 최대 {max(per_law.values()):,} "
          f"({max(per_law, key=per_law.get)})")
    print(f"양쪽 다 합치면 {sum(sizes.values()):,}자")

    if unresolved:
        print(f"\n미해결 참조 {len(unresolved)}건:")
        for u in unresolved[:15]:
            print(f"  {u}")
    else:
        print("\n모든 조문 참조가 본문으로 해석됐다.")


if __name__ == "__main__":
    main()
