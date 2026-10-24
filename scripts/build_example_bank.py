#!/usr/bin/env python
"""검색형 few-shot 사례집 — dev 200건의 라벨·근거 문장과 bge-m3 임베딩을 정적 자산으로 만든다.

규칙 근거(대회 규칙 탭): "dev 200건(라벨 포함)을 … 검색·후처리 등 어떤 용도로든 사용 가능",
"자가 라벨링 … 검색 사례집 … 자유롭게 활용", "그 자료를 바탕으로 만든 정적 자산(RAG 인덱스 등)은 제출물에 동봉 가능".

사용:
    python scripts/build_example_bank.py --dev data/raw/dev.jsonl.gz --labels data/raw/dev_labels.csv \
        --embed /path/to/bge-m3 --out variants/knn3/model

출력: <out>/example_bank.json  (id·공고문 머리·위반 항목·근거 문장)
      <out>/example_emb.npy    (N×1024 float16, 정규화됨 — 공고문 앞 HEAD_CHARS자 임베딩)
"""
import argparse, csv, gzip, io, json, os, sys

HEAD_CHARS = 1500
MAX_SEQ = 512


def load(dev, labels):
    recs = [json.loads(l) for l in gzip.open(dev, "rt", encoding="utf-8")]
    lab = {r["id"]: r for r in csv.DictReader(io.open(labels, encoding="utf-8-sig"))}
    bank = []
    for r in recs:
        notice = next((d["text"] for d in r["docs"] if d["type"] == "공고문"), r["docs"][0]["text"])
        L = lab[r["id"]]
        items = [f"v{i}" for i in range(1, 25) if L.get(f"v{i}") == "1"]
        evid = {f"v{i}": (L.get(f"e{i}") or "").strip() for i in range(1, 25) if L.get(f"v{i}") == "1" and (L.get(f"e{i}") or "").strip()}
        bank.append({"id": r["id"], "head": notice[:HEAD_CHARS], "items": items, "evid": evid,
                     "meta": {k: r["meta"].get(k) for k in ("적용계약법", "업무구분", "계약방법", "낙찰방법", "입찰추정가격")}})
    return bank


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dev", default="data/raw/dev.jsonl.gz")
    ap.add_argument("--labels", default="data/raw/dev_labels.csv")
    ap.add_argument("--embed", default=os.environ.get("PPS_EMBED_DIR", "BAAI/bge-m3"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default=None)
    a = ap.parse_args()
    bank = load(a.dev, a.labels)
    os.makedirs(a.out, exist_ok=True)
    with io.open(os.path.join(a.out, "example_bank.json"), "w", encoding="utf-8") as f:
        json.dump(bank, f, ensure_ascii=False)
    import numpy as np
    from sentence_transformers import SentenceTransformer
    m = SentenceTransformer(a.embed, device=a.device)
    m.max_seq_length = MAX_SEQ
    emb = m.encode([b["head"] for b in bank], batch_size=16, normalize_embeddings=True, show_progress_bar=False)
    np.save(os.path.join(a.out, "example_emb.npy"), emb.astype("float16"))
    print(f"bank {len(bank)}건 · emb {emb.shape} → {a.out}")


if __name__ == "__main__":
    main()
