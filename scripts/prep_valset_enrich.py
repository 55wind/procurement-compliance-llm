# -*- coding: utf-8 -*-
"""검증셋 보강 표본 — 희소 항목의 양성을 늘리려고 항목별 **문서 키워드·메타 조건**으로 후보 풀을 만들고 항목당 N건씩 뽑는다.

우리 파이프라인의 예측으로 고르지 않는다(판독 라벨이 LB 를 예측하지 못한 원인 중 하나가 예측 기반 표본 선택이었다).
자연 표본(fast242_sim650 650건)과 섞지 말고 따로 채점한다 — 키워드로 뽑은 양성은 키워드로 잡히는 꼴에 치우친다.

산출:
  data/interim/full_label/G{n}/…txt       라벨 입력(G1~ 과 같은 형식)
  data/interim/valset_enrich.json          {id: [뽑힌 항목들]}
  data/interim/valset_enrich.jsonl.gz      GPU 실행 입력(원본 레코드 그대로)
    python scripts/prep_valset_enrich.py [--per-item 20] [--seed 7]
"""
import argparse, glob, gzip, importlib.util, io, json, os, random, re, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
BASE = os.path.join(ROOT, "data", "interim", "full_label")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
from prep_valset import META  # noqa: E402

GOSI, EOK = 230_000_000, 100_000_000


def amount(meta):
    a = meta.get("입찰추정가격")
    if isinstance(a, (int, float)) and a >= 1_000_000:
        return a
    b = meta.get("배정예산금액")
    return b / 1.1 if isinstance(b, (int, float)) and b >= 1_000_000 else None


def rx(p):
    return re.compile(p)


def conds(comp_codes):
    """항목 → (메타, 본문) 조건. 본문은 전 문서 이어 붙인 것."""
    code_re = re.compile(r"\[(\d{10})\]")

    def comp(m):
        return any(c in comp_codes for c in code_re.findall(str(m.get("세부품명번호목록") or "")))
    A = amount
    return {
        "v1": lambda m, t: rx(r"만\s*(?:참여|참가|입찰)\s*(?:가능|할\s*수)|에\s*한하여\s*(?:참가|참여)|(?:으로|로)\s*한정").search(t),
        "v2": lambda m, t: (A(m) or 0) < GOSI and rx(r"실적이\s*있는\s*(?:자|업체)|수행\s*실적").search(t),
        "v3": lambda m, t: rx(r"(?:실적|수행).{0,40}(?:\d{1,3}(?:,\d{3})+\s*원|억\s*원|천만\s*원)\s*이상").search(t),
        "v4": lambda m, t: (A(m) or 0) >= GOSI and rx(r"(?:공공기관|국가기관|지방자치단체|정부기관|관공서).{0,30}(?:발주|수행|납품).{0,20}실적").search(t),
        "v5": lambda m, t: (A(m) or 0) >= GOSI and str(m.get("지역제한여부")) == "Y",
        "v6": lambda m, t: (A(m) or GOSI) < GOSI and "단위=기초" in str(m.get("제한지역코드목록") or ""),
        "v7": lambda m, t: rx(r"인접\s*(?:시|도|지역|광역)|연접").search(t) or str(m.get("제한지역코드목록") or "").count("[") >= 2,
        "v8": lambda m, t: str(m.get("지역제한여부")) == "Y" and rx(r"실적").search(t),
        "v9": lambda m, t: "물품" in str(m.get("업무구분") or "") and rx(r"(?:모델명|제조사|브랜드|제품명)\s*[:：]|[A-Z]{2,}[\-\s]?\d{2,}").search(t),
        "v10": lambda m, t: comp(m), "v11": lambda m, t: comp(m), "v13": lambda m, t: comp(m) and rx(r"소기업|소상공인").search(t),
        "v12": lambda m, t: not comp(m) and rx(r"직접\s*생산\s*(?:확인|증명)").search(t),
        "v14": lambda m, t: (A(m) or 0) >= GOSI and rx(r"중소기업|소기업|소상공인").search(t),
        "v15": lambda m, t: EOK <= (A(m) or 0) < GOSI and rx(r"소기업|소상공인").search(t),
        "v16": lambda m, t: EOK <= (A(m) or 0) < GOSI,
        "v17": lambda m, t: (A(m) or GOSI) < EOK and rx(r"중소기업(?:자)?\s*(?:만|간|으로|확인서)").search(t),
        "v18": lambda m, t: (A(m) or GOSI) < EOK,
        "v19": lambda m, t: rx(r"확약서|공급\s*확인서|기술\s*지원\s*확약").search(t),
        "v20": lambda m, t: "용역" in str(m.get("업무구분") or "") and rx(r"소프트\s*웨어|정보\s*시스템|홈페이지|누리집|플랫폼").search(t),
        "v21": lambda m, t: rx(r"지분\s*율|최소\s*지분|지분\s*비율").search(t),
        "v22": lambda m, t: "협상" in str(m.get("낙찰방법") or "") + str(m.get("계약방법") or "") and rx(r"설명회").search(t),
        "v23": lambda m, t: "협상" in str(m.get("낙찰방법") or "") + str(m.get("계약방법") or "")
                            and str(m.get("적용계약법")) == "지방계약법" and rx(r"설명회").search(t),
        "v24": lambda m, t: True,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-item", type=int, default=20)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    spec = importlib.util.spec_from_file_location("m", os.path.join(ROOT, "variants", "ec249", "script.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    comp_codes = set(m.compet_table())
    C = conds(comp_codes)
    exclude = {json.loads(l)["id"] for l in io.open(os.path.join(ROOT, "data", "interim", "pool1853.jsonl"), encoding="utf-8")}
    exclude |= set(json.load(io.open(os.path.join(ROOT, "data", "interim", "dev_twins.json"), encoding="utf-8")))
    cand = {v: [] for v in C}
    recs = {}
    for l in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(l)
        if r["id"] in exclude:
            continue
        meta = r.get("meta") or {}
        t = "\n".join(d.get("text") or "" for d in r.get("docs") or [])
        hit = False
        for v, f in C.items():
            try:
                if f(meta, t):
                    cand[v].append(r["id"]); hit = True
            except Exception:
                pass
        if hit:
            recs[r["id"]] = r
    rnd = random.Random(a.seed)
    pick = {}
    for v in sorted(C, key=lambda x: int(x[1:])):
        pool = [i for i in cand[v] if i not in pick]
        for i in rnd.sample(pool, min(a.per_item, len(pool))):
            pick.setdefault(i, []).append(v)
        print(f"{v:4s} 후보 {len(cand[v]):6d}")
    ids = sorted(pick)
    rnd.shuffle(ids)
    g0 = 1 + max(int(os.path.basename(d)[1:]) for d in glob.glob(os.path.join(BASE, "G*")) if os.path.isdir(d))
    for k in range(0, len(ids), 40):
        part = ids[k:k + 40]
        d = os.path.join(BASE, f"G{g0 + k // 40}")
        os.makedirs(d, exist_ok=True)
        for i in part:
            r = recs[i]
            with io.open(os.path.join(d, f"{i}.txt"), "w", encoding="utf-8") as fh:
                fh.write(f"공고 {i}\n메타: " + json.dumps({k2: r["meta"].get(k2) for k2 in META}, ensure_ascii=False) + "\n\n")
                for doc in r["docs"]:
                    fh.write(f"----- 문서 [{doc.get('type')}] -----\n{doc.get('text') or ''}\n\n")
        io.open(os.path.join(d, "_ids.txt"), "w", encoding="utf-8").write("\n".join(part))
    json.dump({"groups": [f"G{g0 + k // 40}" for k in range(0, len(ids), 40)], "pick": pick},
              io.open(os.path.join(ROOT, "data", "interim", "valset_enrich.json"), "w", encoding="utf-8"), ensure_ascii=False)
    with gzip.open(os.path.join(ROOT, "data", "interim", "valset_enrich.jsonl.gz"), "wt", encoding="utf-8") as fh:
        for i in ids:
            fh.write(json.dumps(recs[i], ensure_ascii=False) + "\n")
    print(f"보강 {len(ids)}건 → G{g0}~G{g0 + (len(ids) - 1) // 40} · GPU 입력 data/interim/valset_enrich.jsonl.gz")


if __name__ == "__main__":
    main()
