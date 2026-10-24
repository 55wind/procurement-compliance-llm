# -*- coding: utf-8 -*-
"""검증셋 확장 — 현재 프롬프트 GPU 덤프(fast242_sim650) 650건 중 아직 라벨 입력이 없는 공고를 G9~ 묶음으로 쓴다.

형식은 G1~G8 과 같다(공고 ID · 메타 · 문서 전문). 이 650건은 GPU 출력이 이미 있어서 라벨만 붙으면 재생으로 바로 채점된다.
    python scripts/prep_valset.py
"""
import glob, gzip, io, json, os, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(ROOT, "data", "interim", "full_label")
META = ("업무구분", "계약방법", "낙찰방법", "적용계약법", "배정예산금액", "입찰추정가격", "소관구분", "지역제한여부", "제한지역코드목록",
        "업종제한여부", "면허업종제한목록", "정보화사업여부", "공동수급방식", "공동도급구성방식", "조항호내용", "세부품명번호목록", "긴급공고여부",
        "재공고여부", "공고게시일자", "개찰예정일자")


def main():
    dump = [json.loads(l)["id"] for l in io.open(os.path.join(ROOT, "data", "interim", "dumps", "fast242_sim650_raw.jsonl"), encoding="utf-8")]
    have = {os.path.basename(f)[:-4] for f in glob.glob(os.path.join(BASE, "G*", "PPS-*.txt"))}
    need = [i for i in dump if i not in have]
    pool = {}
    want = set(need)
    for l in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(l)
        if r["id"] in want:
            pool[r["id"]] = r
    g0 = 1 + max(int(os.path.basename(d)[1:]) for d in glob.glob(os.path.join(BASE, "G*")) if os.path.isdir(d))
    for k in range(0, len(need), 40):
        part = need[k:k + 40]
        d = os.path.join(BASE, f"G{g0 + k // 40}")
        os.makedirs(d, exist_ok=True)
        for i in part:
            r = pool[i]
            with io.open(os.path.join(d, f"{i}.txt"), "w", encoding="utf-8") as fh:
                fh.write(f"공고 {i}\n메타: " + json.dumps({k2: r["meta"].get(k2) for k2 in META}, ensure_ascii=False) + "\n\n")
                for doc in r["docs"]:
                    fh.write(f"----- 문서 [{doc.get('type')}] -----\n{doc.get('text') or ''}\n\n")
        io.open(os.path.join(d, "_ids.txt"), "w", encoding="utf-8").write("\n".join(part))
    print(f"650건 중 기존 {len(dump) - len(need)} · 새로 {len(need)}건 → G{g0}~G{g0 + (len(need) - 1) // 40}")


if __name__ == "__main__":
    main()
