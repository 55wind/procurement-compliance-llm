# -*- coding: utf-8 -*-
"""평가 규모(1,853건)에서 제출 계약과 항목별 예측률을 확인한다.

`scripts/audit_zip.py` 는 dev 200건 산출물만 본다. 규모에서 형식이 깨지거나 특정 항목이
과다·과소로 치우치는 것은 그걸로 안 잡힌다. 이 스크립트가 그 자리를 메운다.

  python scripts/audit_scale.py --variant fast101
  python scripts/audit_scale.py --variant fast101 --skip-mock     # 이미 돌린 산출물만 검사

하는 일
  1. 시뮬레이션 대상 1,853건(= data/interim/dumps/fast95_sim1853_raw.jsonl 의 id)을
     train_unlabeled 에서 뽑아 입력 파일로 만든다(캐시).
  2. 변형을 `--mock` 으로 그 입력에 돌린다 (LLM 없이 형식만 확인).
  3. 제출 계약을 검사한다 — 행 수 · 49열 순서 · id 순서 · v열 0/1 · BOM · 개행 · 근거 500자.
  4. 재생기로 같은 1,853건의 항목별 예측률을 내고 dev 정답률과 견준다.
     과다 예측(배수 1.5 이상) 항목이 규모에서만 드러나는 결함의 단서였다 — v9·v1·v24 가 그랬다.
"""
import argparse
import csv
import gzip
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DUMP = os.path.join(ROOT, "data", "interim", "dumps", "fast95_sim1853_raw.jsonl")
HDR = ["id"] + [f"v{i}" for i in range(1, 25)] + [f"e{i}" for i in range(1, 25)]


def build_input(cache: str) -> list:
    ids = [json.loads(l)["id"] for l in io.open(DUMP, encoding="utf-8")]
    if os.path.exists(cache):
        return ids
    want, got = set(ids), {}
    src = os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz")
    for line in gzip.open(src, "rt", encoding="utf-8"):
        r = json.loads(line)
        if r["id"] in want:
            got[r["id"]] = line
            if len(got) == len(want):
                break
    with gzip.open(cache, "wt", encoding="utf-8") as f:
        for i in ids:
            f.write(got[i])
    return ids


def check_contract(sub: str, ids: list) -> int:
    raw = io.open(sub, "rb").read()
    rows = list(csv.reader(io.open(sub, encoding="utf-8")))
    vals = {r[i] for r in rows[1:] for i in range(1, 25)}
    long_ev = sum(1 for r in rows[1:] for k in range(25, 49) if len(r[k]) > 500)
    checks = [
        ("행 수 = 입력 건수", len(rows) - 1 == len(ids), f"{len(rows)-1} / {len(ids)}"),
        ("49열·순서 일치", rows[0] == HDR, str(rows[0][:3])),
        ("id 가 입력 순서 그대로", [r[0] for r in rows[1:]] == ids, ""),
        ("v열이 0/1 문자열만", vals <= {"0", "1"}, str(sorted(vals))[:40]),
        ("UTF-8 BOM 없음", raw[:3] != b"\xef\xbb\xbf", ""),
        ("개행 LF", b"\r\n" not in raw, ""),
        ("근거 500자 초과 없음", long_ev == 0, str(long_ev)),
    ]
    bad = 0
    for name, ok, note in checks:
        bad += 0 if ok else 1
        print(f"  [{'PASS' if ok else 'FAIL'}] {name} {note}")
    return bad


def rates(variant: str, ids: list) -> None:
    spec = importlib.util.spec_from_file_location("replay", os.path.join(ROOT, "scripts", "replay.py"))
    rp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rp)
    recs, want = {}, set(ids)
    for line in gzip.open(os.path.join(ROOT, "data", "raw", "train_unlabeled.jsonl.gz"), "rt", encoding="utf-8"):
        r = json.loads(line)
        if r["id"] in want:
            recs[r["id"]] = r
            if len(recs) == len(want):
                break
    pred = rp.replay(rp.load_module(variant), DUMP, recs, use_raw=True)
    lab = list(csv.DictReader(io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8")))
    n = len(recs)
    print(f"\n항목별 예측률 ({n}건) — dev 정답률과 견준다")
    print(f"  {'항목':5s} {'dev':>7s} {'예측':>7s} {'배수':>6s}")
    for k in range(1, 25):
        v = f"v{k}"
        d = sum(1 for r in lab if r[v] == "1") / len(lab)
        p = sum(1 for i in recs if pred[i][v]["위반여부"] == 1) / n
        flag = "  ← 과다" if d and p > d * 1.5 else ("  ← 과소" if d and p < d * 0.4 else "")
        print(f"  {v:5s} {d:7.1%} {p:7.1%} {(p/d if d else 0):6.2f}{flag}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", required=True)
    ap.add_argument("--skip-mock", action="store_true")
    ap.add_argument("--cache", default=os.path.join(tempfile.gettempdir(), "pps_sim1853.jsonl.gz"))
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "pps_scale_out"))
    a = ap.parse_args()

    ids = build_input(a.cache)
    print(f"입력 {len(ids)}건 → {a.cache}")
    os.makedirs(a.out, exist_ok=True)
    sub = os.path.join(a.out, "submission.csv")
    if not a.skip_mock:
        env = dict(os.environ)
        env.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
        env["PPS_OUTPUT_DIR"] = a.out
        env["PYTHONIOENCODING"] = "utf-8"
        script = os.path.join(ROOT, "variants", a.variant, "script.py")
        r = subprocess.run([sys.executable, script, "--mock", "--input", a.cache],
                           env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        tail = [l for l in (r.stderr or "").splitlines() if l.startswith("[J] {")]
        if tail:
            rep = json.loads(tail[-1][4:])
            print(f"목 실행 — 건수 {rep['건수']} · 건당호출 {rep['건당호출']} · 파싱누락 {rep['파싱누락_항목']} · 자가검증 {rep['자가검증']}")
        if r.returncode != 0:
            print("목 실행 실패:", (r.stderr or "")[-500:])
            return 1

    print("\n제출 계약")
    bad = check_contract(sub, ids)
    rates(a.variant, ids)
    print(f"\nFAIL {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
