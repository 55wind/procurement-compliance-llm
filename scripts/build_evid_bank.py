#!/usr/bin/env python
"""항목별 근거 문장 사례집 — dev 200건 라벨의 e열(위반 근거 문장)을 항목별로 모아 bge-m3 임베딩과 함께 정적 자산으로 만든다.

규칙 근거(대회 규칙 탭): dev 라벨은 검색·후처리 등 어떤 용도로든 사용 가능, 정적 자산(RAG 인덱스 등) 동봉 가능.
변형 hint 가 쓴다: 평가 공고의 문장 중 이 사례 문장과 비슷한 것을 항목별 '참고 문장'으로 LLM에 건넨다.

사용:
    python scripts/build_evid_bank.py --labels data/raw/dev_labels.csv --embed /path/to/bge-m3 --out variants/hint/model

출력: <out>/evid_bank.json  [{id, item, text}]
      <out>/evid_emb.npy    (N×1024 float16, 정규화됨)
"""
import argparse, csv, io, json, os

MAX_SEQ = 256


def load(labels):
    rows = list(csv.DictReader(io.open(labels, encoding="utf-8-sig")))
    bank = []
    for L in rows:
        for i in range(1, 25):
            e = (L.get(f"e{i}") or "").strip()
            if L.get(f"v{i}") == "1" and len(e) >= 6:
                bank.append({"id": L["id"], "item": f"v{i}", "text": e[:400]})
    return bank


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default="data/raw/dev_labels.csv")
    ap.add_argument("--embed", default=os.environ.get("PPS_EMBED_DIR", "BAAI/bge-m3"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default=None)
    a = ap.parse_args()
    bank = load(a.labels)
    os.makedirs(a.out, exist_ok=True)
    with io.open(os.path.join(a.out, "evid_bank.json"), "w", encoding="utf-8") as f:
        json.dump(bank, f, ensure_ascii=False)
    import numpy as np
    from sentence_transformers import SentenceTransformer
    m = SentenceTransformer(a.embed, device=a.device)
    m.max_seq_length = MAX_SEQ
    emb = m.encode([b["text"] for b in bank], batch_size=32, normalize_embeddings=True, show_progress_bar=False)
    np.save(os.path.join(a.out, "evid_emb.npy"), emb.astype("float16"))
    from collections import Counter
    print(f"근거 문장 {len(bank)}건 · emb {emb.shape} → {a.out}")
    print(dict(sorted(Counter(b["item"] for b in bank).items(), key=lambda kv: int(kv[0][1:]))))


if __name__ == "__main__":
    main()
