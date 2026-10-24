"""제출 파일 계약 검증 — 리더보드에 태우기 전에 돌린다.

평가 탭에 명시된 요건을 그대로 검사한다.
  - 49열 정확히: id, v1~v24, e1~e24
  - v열 값은 0 또는 1만 (확률·True/False·Y/N 불가), 빈 값 불가
  - id 중복 불가, 입력 데이터의 id 누락 불가
  - UTF-8 BOM 없음
근거 문구(e열)를 원문과 대조하려면 --records 로 jsonl(.gz)을 넘긴다.
부재탐지형 항목(10·11·16·18·20)은 인용할 원문이 없어 정성평가 제외 → 비어 있어야 한다.

    python scripts/validate_submission.py output/submission.csv \
        --records data/raw/dev.jsonl.gz
"""

import argparse
import gzip
import io
import json
import sys
import unicodedata

import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

V_COLS = [f"v{i}" for i in range(1, 25)]
E_COLS = [f"e{i}" for i in range(1, 25)]
EXPECTED = ["id", *V_COLS, *E_COLS]
ABSENCE_ITEMS = {10, 11, 16, 18, 20}


def open_maybe_gz(path: str):
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding="utf-8")
    return open(path, encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("submission")
    ap.add_argument("--records", help="입력 jsonl(.gz) — id 대조와 근거 문구 원문 대조에 사용")
    args = ap.parse_args()

    errors: list[str] = []
    warnings: list[str] = []

    with open(args.submission, "rb") as fh:
        head = fh.read(3)
    if head == b"\xef\xbb\xbf":
        errors.append("UTF-8 BOM이 붙어 있다. BOM 없이 저장할 것.")

    df = pd.read_csv(args.submission, dtype=str, keep_default_na=False)

    if list(df.columns) != EXPECTED:
        errors.append(f"열 구성 불일치 ({len(df.columns)}열). 기대: id, v1~v24, e1~e24")
        extra = [c for c in df.columns if c not in EXPECTED]
        missing = [c for c in EXPECTED if c not in df.columns]
        if missing:
            errors.append(f"  누락: {missing}")
        if extra:
            errors.append(f"  초과: {extra}")

    if "id" in df.columns and df["id"].duplicated().any():
        dupes = df.loc[df["id"].duplicated(), "id"].unique()[:5].tolist()
        errors.append(f"id 중복: {dupes}")

    for col in V_COLS:
        if col not in df.columns:
            continue
        bad = df.loc[~df[col].isin(["0", "1"]), col]
        if len(bad):
            sample = bad.unique()[:5].tolist()
            errors.append(f"{col}: 0/1 아닌 값 {len(bad)}건 (예: {sample})")

    records = {}
    if args.records:
        with open_maybe_gz(args.records) as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rec = json.loads(line)
                    records[str(rec["id"])] = rec

        sub_ids = set(df["id"]) if "id" in df.columns else set()
        missing_ids = set(records) - sub_ids
        extra_ids = sub_ids - set(records)
        if missing_ids:
            errors.append(f"id 누락 {len(missing_ids)}건 (예: {sorted(missing_ids)[:5]})")
        if extra_ids:
            errors.append(f"입력에 없는 id {len(extra_ids)}건 (예: {sorted(extra_ids)[:5]})")

        # 근거 문구 원문 대조. 대조 대상은 docs[].text 뿐 (meta 필드값은 대조 대상 아님).
        not_substring = 0
        absence_filled = 0
        for _, row in df.iterrows():
            rec = records.get(str(row.get("id", "")))
            if rec is None:
                continue
            corpus = "\n".join(unicodedata.normalize("NFC", d.get("text", "")) for d in rec.get("docs", []))
            for i, col in enumerate(E_COLS, start=1):
                quote = str(row.get(col, "")).strip()
                if not quote:
                    continue
                if i in ABSENCE_ITEMS:
                    absence_filled += 1
                if unicodedata.normalize("NFC", quote) not in corpus:
                    not_substring += 1
        if not_substring:
            errors.append(f"근거 문구가 원문 부분문자열이 아님: {not_substring}건 → 정성평가 자동 무효")
        if absence_filled:
            warnings.append(
                f"부재탐지형 항목({sorted(ABSENCE_ITEMS)})에 근거 문구가 채워짐: {absence_filled}건. "
                "정성평가 대상이 아니므로 비워두는 게 맞다."
            )

    for i, col in enumerate(V_COLS, start=1):
        if col not in df.columns:
            continue
        n_pos = int((df[col] == "1").sum())
        if n_pos == 0:
            warnings.append(f"{col}: 위반 예측이 하나도 없다 → 이 항목 F1 = 0 (Macro F1 -{1 / 24:.4f})")

    for w in warnings:
        print(f"[경고] {w}")
    for e in errors:
        print(f"[오류] {e}")

    if errors:
        sys.exit(1)
    print(f"\nOK — {len(df)}행 {len(df.columns)}열, 제출 계약 통과")


if __name__ == "__main__":
    main()
