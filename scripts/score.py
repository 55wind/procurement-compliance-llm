"""로컬 채점 — 대회 리더보드와 같은 Macro F1.

24개 항목 각각에 대해 위반(=1) 클래스의 F1을 구하고 24개를 단순 평균한다.
근거 문구(e1~e24)는 리더보드 채점 대상이 아니므로 여기서는 검증만 한다.

    python scripts/score.py output/submission.csv data/raw/dev_labels.csv
    python scripts/score.py output/submission.csv data/raw/dev_labels.csv --per-item
"""

import argparse
import sys

import pandas as pd

V_COLS = [f"v{i}" for i in range(1, 25)]


def load(path: str, name: str) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"id": str})
    missing = [c for c in ["id", *V_COLS] if c not in df.columns]
    if missing:
        sys.exit(f"{name}: 열 누락 {missing}")
    if df["id"].duplicated().any():
        dupes = df.loc[df["id"].duplicated(), "id"].unique()[:5].tolist()
        sys.exit(f"{name}: id 중복 {dupes}")
    return df.set_index("id")


def f1_positive(y_true: pd.Series, y_pred: pd.Series) -> float:
    """위반(=1) 클래스 F1. 예측·정답 모두 양성이 없으면 NaN(정의 불가)."""
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())
    if tp == 0 and fp == 0 and fn == 0:
        return float("nan")
    denom = 2 * tp + fp + fn
    return 0.0 if denom == 0 else 2 * tp / denom


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("submission")
    ap.add_argument("labels")
    ap.add_argument("--per-item", action="store_true", help="항목별 F1·TP/FP/FN 출력")
    ap.add_argument("--subset", action="store_true",
                    help="submission에 있는 id만 채점한다. 로컬에서 --limit N으로 돌린 "
                         "부분 실행을 볼 때 쓴다. 표본이 줄면 희소 항목의 F1이 크게 흔들리므로 "
                         "변형 간 비교는 같은 id 집합에서만 할 것.")
    args = ap.parse_args()

    sub = load(args.submission, "submission")
    ans = load(args.labels, "labels")

    if args.subset:
        unknown = sub.index.difference(ans.index)
        if len(unknown):
            sys.exit(f"submission: 정답에 없는 id {len(unknown)}건 (예: {unknown[:5].tolist()})")
        ans = ans.loc[sub.index]
    else:
        missing_ids = ans.index.difference(sub.index)
        if len(missing_ids):
            sys.exit(f"submission: id {len(missing_ids)}건 누락 (예: {missing_ids[:5].tolist()}). "
                     "부분 실행을 채점하려면 --subset")
    sub = sub.loc[ans.index]

    bad = {c for c in V_COLS if not sub[c].isin([0, 1]).all()}
    if bad:
        sys.exit(f"submission: v열 값이 0/1이 아님 → {sorted(bad)}")

    rows = []
    for i, col in enumerate(V_COLS, start=1):
        y_true = ans[col].astype(int)
        y_pred = sub[col].astype(int)
        rows.append(
            {
                "item": i,
                "f1": f1_positive(y_true, y_pred),
                "n_pos_true": int((y_true == 1).sum()),
                "n_pos_pred": int((y_pred == 1).sum()),
                "tp": int(((y_true == 1) & (y_pred == 1)).sum()),
                "fp": int(((y_true == 0) & (y_pred == 1)).sum()),
                "fn": int(((y_true == 1) & (y_pred == 0)).sum()),
            }
        )
    per_item = pd.DataFrame(rows)

    undefined = per_item["f1"].isna().sum()
    macro = per_item["f1"].fillna(0.0).mean()

    if args.per_item:
        print(per_item.to_string(index=False, float_format=lambda x: f"{x:.4f}"))
        print()

    zeros = per_item.loc[per_item["f1"].fillna(0.0) == 0.0, "item"].tolist()
    print(f"Macro F1 : {macro:.4f}   ({len(ans)}건)")
    if zeros:
        print(f"F1=0 항목 : {zeros}  ← 항목당 {1 / 24:.4f}점씩 손실")
    if undefined:
        print(f"주의: 정답에 위반이 없어 F1이 정의되지 않는 항목 {undefined}개를 0으로 계산했다.")
        print("      실제 평가 데이터는 24개 항목 모두 위반 사례를 포함한다.")


if __name__ == "__main__":
    main()
