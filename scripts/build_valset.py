# -*- coding: utf-8 -*-
"""dev 쌍둥이 전파 검증셋 — 무라벨 풀에서 dev 공고와 본문이 거의 같은 공고를 찾아 dev 라벨을 **항목별로** 옮긴다.

주최측 라벨 관행을 그대로 쓰되 dev 문서 자체는 아닌 셋이다. 외부 LLM 을 쓰지 않는다(규칙 전파만).
자가 라벨링은 대회 규칙상 방법 제한 없이 허용이고, 제출 코드의 추론과 무관한 오프라인 라벨 생성이다.

항목 v 의 라벨을 쌍둥이 t 로 옮기는 조건(셋 다):
  1. 항목 신호 줄 집합이 같다 — 그 항목 판정에 쓰이는 줄(참가자격·지역·규모·설명회·지분 …)을 전 문서에서 모아
     공백 제거·날짜 가림 후 집합으로 비교. 다르면 판정 근거가 달라졌을 수 있으니 비운다.
  2. 항목 전제 메타가 같다 — 금액 구간·계약법·계약방법·소액수의·세부품명 코드 등(항목마다 다름).
  3. 위반(1) 라벨은 dev 근거 문구가 쌍둥이 원문에 부분문자열로 있다(부재탐지형 제외).
  (개정) 1 은 '신호 줄 집합이 같다' 대신 방향별로 본다 — 위반 없음(제시형 0 · 부재형 1)은 쌍둥이에 **새로 생긴**
     항목 관련 줄이 없을 것, 부재형 0(요건 있음)은 dev 의 요건 줄이 **빠지지 않았을** 것. 사업명·날짜처럼 표기만 바뀐 줄은
     유사도 0.9 이상이면 같은 줄로 본다(숫자가 판정을 바꾸는 v2·v3·v21·v23·v24 는 정확 일치만).
어느 하나라도 어긋나면 그 칸은 None(채점 제외).

    python scripts/build_valset.py [--min-overlap 0.3] [--out data/interim/valset_twins.jsonl]
"""
import argparse, collections, csv, difflib, gzip, importlib.util, io, json, math, os, re, sys, unicodedata

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
ITEMS = [f"v{i}" for i in range(1, 25)]


def load_mod(v="ec249"):
    spec = importlib.util.spec_from_file_location(v, os.path.join(ROOT, "variants", v, "script.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def recs(p):
    for l in gzip.open(p, "rt", encoding="utf-8"):
        yield json.loads(l)


# ---------------------------------------------------------------- 정규화
RX_DATE = re.compile(
    r"\d{2,4}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*일?(?:\s*\([월화수목금토일]\))?"
    r"|\d{1,2}\s*:\s*\d{2}|\d{1,2}\s*시(?:\s*\d{1,2}\s*분)?|\([월화수목금토일]\)")
RX_NOTICE_NO = re.compile(r"R\d{2}[A-Z]{2}\d{6,}|\d{11}-\d{2}|제\s*\d{4}-\d+\s*호")


def norm_line(s, keep_dates=False):
    s = unicodedata.normalize("NFC", s)
    s = RX_NOTICE_NO.sub("#", s)
    if not keep_dates:
        s = RX_DATE.sub("@", s)
    return re.sub(r"\s+", "", s)


def all_lines(rec):
    for d in rec.get("docs") or []:
        for ln in (d.get("text") or "").split("\n"):
            if ln.strip():
                yield d.get("type") or "", ln


# ---------------------------------------------------------------- 항목 신호
SIG = {
    "qual": re.compile(r"자격|실적|보유|등록|인증|한정|참여\s*가능|참가\s*가능|만\s*참|대학|협회|조합|면허|업종|기관"),
    "region": re.compile(r"소재|지역|본점|본사|주된\s*영업소|관내|인접|주소지|사업장"),
    "size": re.compile(r"중소기업|소기업|소상공인|직접\s*생산|판로|경쟁\s*제품|확인서|중기업"),
    "model": re.compile(r"[A-Za-z]{2,}[\s\-]?\d|제조사|제작사|모델|브랜드|동등|상당품|규격"),
    "pledge": re.compile(r"확약서|공급\s*확인|기술\s*지원|물품\s*공급|정품|A/?S"),
    "sw": re.compile(r"소프트\s*웨어|대기업|중견기업|상호\s*출자|정보\s*시스템|S/?W|정보화"),
    "joint": re.compile(r"지분|공동\s*수급|구성원|공동\s*도급"),
    "brief": re.compile(r"설명회|현장\s*설명|제안\s*설명|사업\s*설명"),
    "reg": re.compile(r"예산|추정\s*가격|기초\s*금액|사업\s*금액|계약\s*방법|제한\s*경쟁|일반\s*경쟁|지명\s*경쟁|수의|지역\s*제한|업종|면허"),
}
ITEM_SIG = {
    "v1": ("qual",), "v2": ("qual",), "v3": ("qual",), "v4": ("qual",),
    "v5": ("region",), "v6": ("region",), "v7": ("region",), "v8": ("qual", "region"),
    "v9": ("model",), "v10": ("size",), "v11": ("size",), "v12": ("size",), "v13": ("size",),
    "v14": ("size",), "v15": ("size",), "v16": ("size",), "v17": ("size",), "v18": ("size",),
    "v19": ("pledge",), "v20": ("sw",), "v21": ("joint",), "v22": ("brief",), "v23": ("brief",),
    "v24": ("reg", "region"),
}
KEEP_DATES = {"v23"}      # 설명회가 공고기간 안에 있는지가 판정 요소 — 날짜를 가리지 않는다


KEEP_DIGITS = {"v2", "v3", "v21", "v23", "v24"}   # 숫자(실적 금액·지분율·날짜·예산)가 판정을 바꾸는 항목


def skel(line, v):
    s = unicodedata.normalize("NFC", line)
    s = RX_NOTICE_NO.sub("#", s)
    if v not in KEEP_DATES:
        s = RX_DATE.sub("@", s)
    if v not in KEEP_DIGITS:
        s = re.sub(r"\d+", "9", s)
    return re.sub(r"\s+", "", s)


def signatures(rec):
    out = {}
    lines = list(all_lines(rec))
    for v, fams in ITEM_SIG.items():
        s = set()
        for _t, ln in lines:
            if any(SIG[f].search(ln) for f in fams):
                k = skel(ln, v)
                if len(k) >= 6:
                    s.add(k)
        out[v] = frozenset(s)
    return out


def _uncovered(a, b, v, thr=0.9):
    """a 에만 있는 줄 중 b 의 어느 줄과도 비슷하지 않은 줄. 숫자가 판정을 바꾸는 항목은 유사 매칭을 하지 않는다."""
    diff = [x for x in a if x not in b]
    if not diff or v in KEEP_DIGITS:
        return diff
    out = []
    bl = list(b)
    for x in diff:
        ok = False
        for y in bl:
            if abs(len(x) - len(y)) > 0.2 * max(len(x), len(y)):
                continue
            if difflib.SequenceMatcher(None, x, y, autojunk=False).quick_ratio() < thr:
                continue
            if difflib.SequenceMatcher(None, x, y, autojunk=False).ratio() >= thr:
                ok = True
                break
        if not ok:
            out.append(x)
    return out


# ---------------------------------------------------------------- 전제 메타
def regimes(m, rec):
    meta = rec.get("meta") or {}
    a = meta.get("입찰추정가격")
    if not isinstance(a, (int, float)) or a < 1_000_000:
        am = m._amounts(meta)
        a = min(am) if am else None
    law = str(meta.get("적용계약법") or "").strip()
    method = str(meta.get("계약방법") or "").strip()
    award = str(meta.get("낙찰방법") or "").strip()
    try:
        rlo = m.region_limit_lo(rec)
    except Exception:
        rlo = m.GOSI_AMOUNT
    sl = m._is_small_local(meta)
    sole = m.is_sole_source(meta)
    codes = tuple(sorted(set(m._CODE_RE.findall(str(meta.get("세부품명번호목록") or "")))))
    biz = str(meta.get("업무구분") or "").strip()
    scope = str(meta.get("소관구분") or "").strip() in m._PPS_OUT_OF_SCOPE
    lt = (lambda x: None if a is None else a < x)
    band3 = None if a is None else (0 if a < m.ONE_EOK else 1 if a < m.GOSI_AMOUNT else 2)
    nego = "협상" in award + method
    days = None
    try:
        d0 = m._to_date(meta.get("공고게시일자")); d1 = m._to_date(meta.get("개찰예정일자"))
        days = (d1 - d0).days if d0 and d1 else None
    except Exception:
        pass
    reg24 = tuple(str(meta.get(k)) for k in ("배정예산금액", "입찰추정가격", "계약방법", "제한지역코드목록",
                                              "지역제한여부", "면허업종제한목록", "업종제한여부"))
    return {
        "v1": (law, sole, sl), "v2": (law, lt(m.GOSI_AMOUNT), lt(m.ONE_EOK), sl),
        "v3": (law, None if a is None else round(math.log10(a), 1)),
        "v4": (law, lt(m.GOSI_AMOUNT)), "v5": (law, lt(rlo), rlo),
        "v6": (law, lt(m.GOSI_AMOUNT), lt(rlo), sl, method), "v7": (law, lt(m.GOSI_AMOUNT), lt(rlo), sl, method),
        "v8": (law, lt(m.GOSI_AMOUNT), sl),
        "v9": (biz,),
        "v10": (codes, sole, sl, lt(10_000_000), biz), "v11": (codes, sole, sl, biz), "v12": (codes, biz),
        "v13": (codes, sole, sl),
        "v14": (band3, sole, scope, biz), "v15": (band3, sole, scope, biz), "v16": (band3, sole, scope, biz),
        "v17": (band3, sole, scope, biz), "v18": (band3, sole, scope, biz),
        "v19": (biz,), "v20": (biz, str(meta.get("정보화사업여부"))),
        "v21": (law,), "v22": (nego,), "v23": (nego, law, days), "v24": reg24,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-overlap", type=float, default=0.3)
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "interim", "valset_twins.jsonl"))
    args = ap.parse_args()
    m = load_mod()

    lab = {r["id"]: r for r in csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8"))}
    dev = {r["id"]: r for r in recs(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"))}

    def uniq_lines(r):
        s = set()
        for t, ln in all_lines(r):
            if t != "공고문":
                continue
            x = re.sub(r"\s+|\d", "", ln)
            if len(x) >= 25:
                s.add(hash(x))
        return s

    dev_u = {k: uniq_lines(r) for k, r in dev.items()}
    common = collections.Counter()
    pool_u = {}
    for r in recs(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz")):
        u = uniq_lines(r)
        pool_u[r["id"]] = u
        common.update(u)
    bp = {h for h, c in common.items() if c > 50}          # 상투문 줄(풀 50건 초과)은 쌍둥이 판정에서 뺀다
    idx = collections.defaultdict(set)
    for pid, u in pool_u.items():
        for h in u - bp:
            idx[h].add(pid)
    twin = {}                                              # pid -> (dev id, overlap) 가장 가까운 dev 하나
    for did, u in dev_u.items():
        u2 = u - bp
        if len(u2) < 5:
            continue
        cnt = collections.Counter()
        for h in u2:
            for pid in idx.get(h, ()):
                cnt[pid] += 1
        for pid, c in cnt.items():
            ov = c / len(u2)
            if ov >= args.min_overlap and ov > twin.get(pid, ("", 0))[1]:
                twin[pid] = (did, round(ov, 3))
    print(f"쌍둥이 후보 {len(twin)}건 (overlap ≥ {args.min_overlap})")

    dev_sig = {k: signatures(r) for k, r in dev.items()}
    dev_reg = {k: regimes(m, r) for k, r in dev.items()}
    dev_src = {k: norm_line(m.full_text(r), keep_dates=True) for k, r in dev.items()}

    n_lab = collections.Counter(); n_pos = collections.Counter(); why = collections.Counter()
    rows = []
    for r in recs(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz")):
        if r["id"] not in twin:
            continue
        did, ov = twin[r["id"]]
        sig, reg = signatures(r), regimes(m, r)
        src = norm_line(m.full_text(r), keep_dates=True)
        L = {}
        for v in ITEMS:
            y = int(lab[did][v])
            if reg[v] != dev_reg[did][v]:
                L[v] = None; why[(v, "메타")] += 1; continue
            absent = v in m.ABSENCE
            if y == 1 and not absent:
                ev = norm_line(lab[did]["e" + v[1:]] or "", keep_dates=True)
                if ev:
                    if ev not in src:
                        L[v] = None; why[(v, "근거")] += 1; continue
                elif _uncovered(sig[v], dev_sig[did][v], v) or _uncovered(dev_sig[did][v], sig[v], v):
                    # dev 근거가 비어 있는 양성(200건 중 근거 기재 54칸뿐) — 항목 관련 줄이 양방향으로 같을 때만 옮긴다
                    L[v] = None; why[(v, "근거")] += 1; continue
            elif y == 0 and not absent:
                # 위반 없음(제시형) — 쌍둥이에 dev 에 없던 항목 관련 줄이 새로 생기면 비운다
                if _uncovered(sig[v], dev_sig[did][v], v):
                    L[v] = None; why[(v, "새 줄")] += 1; continue
            else:
                # 부재형은 라벨이 **전제**(경쟁제품·SW사업·금액 구간)와 **요건의 부재**를 함께 담는다 — 항목 관련 줄이 양방향으로
                # 같아야 옮긴다. (9/24 수정: 한 방향만 보다가 DEV-134 'SW 시스템 구축'의 v20=1 을 같은 양식의 조사 용역 쌍둥이
                # 17건에 옮겼다. 쌍둥이에는 '소프트웨어'가 한 번도 없었다 — 전제 줄이 빠진 것을 못 거른 것.)
                if _uncovered(sig[v], dev_sig[did][v], v):
                    L[v] = None; why[(v, "새 줄")] += 1; continue
                if _uncovered(dev_sig[did][v], sig[v], v):
                    L[v] = None; why[(v, "빠진 줄")] += 1; continue
            L[v] = y
            n_lab[v] += 1
            n_pos[v] += y
        rows.append({"id": r["id"], "dev": did, "overlap": ov, "labels": L})
    with io.open(args.out, "w", encoding="utf-8") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    print(f"저장 {args.out} · 공고 {len(rows)}건 · 라벨 칸 {sum(n_lab.values())} / {len(rows) * 24}")
    print("항목  라벨칸  양성  (비움 사유: 메타/근거/새 줄/빠진 줄)")
    for v in ITEMS:
        print(f"{v:4} {n_lab[v]:6} {n_pos[v]:5}   {why[(v, '메타')]}/{why[(v, '근거')]}/{why[(v, '새 줄')]}/{why[(v, '빠진 줄')]}")


if __name__ == "__main__":
    main()
