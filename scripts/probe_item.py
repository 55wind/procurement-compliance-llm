# -*- coding: utf-8 -*-
"""한 항목을 층화 표본에 돌려 **작동점**을 관측한다 — 과다 발사인가 과소 발사인가.

## 왜 이걸 재는가

리더보드 지표는 항목별 양성 클래스 F1의 평균이고 `F1 = 2T/(K+P)`다. 여기서 K(우리가 1을
찍은 수)가 어디쯤인지를 우리는 한 번도 관측한 적이 없다. 남발 중이면 정밀도를 올려야 하고
과소 발사 중이면 재현율을 밀어야 하는데, 두 처방은 정반대다. 지금까지는 "리더보드로만
관측된다"고 적어 왔지만, **한 항목이면 로컬에서도 관측된다.**

dev 200건 전체는 불가능하다(공고 1건 18호출이 55분). 그러나 한 항목만 고르면 공고당
호출이 1회다. 양성 전건 + 음성 표본으로 30~40건이면 그 항목의 TP/FP/FN이 나온다.

두 변형을 같은 표본에 돌리면 **few-shot 예시가 실제로 도움이 되는지**도 같이 나온다.
이것이 제출 슬롯을 쓰지 않고 답할 수 있는 가장 값진 질문이다.

## 이 결과를 어디까지 믿을 것인가

- 로컬은 QAT q4_0, 평가 서버는 int8이다. 절대 수치는 양자화 노이즈를 탄다.
- 항목 하나이고 양성이 5~8건이라 F1 자체는 신뢰구간이 넓다.
- **방향**(8건 중 7건을 쏘는가 1건을 쏘는가, 음성 24건 중 몇 건에 쏘는가)은 견고하다.
  그 방향이 이 스크립트가 답하려는 것이다.

    python scripts/probe_item.py --item v3 --neg 24 --scripts variants/fast/script.py variants/fewshot/script.py
"""
import argparse
import csv
import gzip
import importlib.util
import io
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")


def log(msg):
    print(f"[probe] {msg}", file=sys.stderr, flush=True)


def load(path):
    spec = importlib.util.spec_from_file_location("variant_" + os.path.basename(os.path.dirname(path)), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def call(model, messages, schema, num_predict, num_ctx, num_gpu=None, timeout=3600):
    opts = {"temperature": 0.0, "seed": 0, "top_p": 1.0,
            "num_predict": num_predict, "num_ctx": num_ctx}
    # num_gpu = GPU에 올릴 레이어 수. 줄이면 VRAM도 전력도 같이 내려간다(그만큼 느려진다).
    # 이 기계의 RTX 3080은 2026-08-27~30 나흘간 여섯 번 전원이 끊겼다(Kernel-Power 41,
    # BugcheckCode=0). 전력 제한은 관리자 권한이 필요해 여기서 못 건다. 대신 GPU가 하는
    # 일을 줄여 피크를 낮춘다.
    if num_gpu is not None:
        opts["num_gpu"] = num_gpu
    payload = {
        "model": model, "stream": False, "keep_alive": "120m", "messages": messages,
        "format": schema, "think": False, "options": opts,
    }
    req = urllib.request.Request(
        f"{HOST}/api/chat", method="POST",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:400]}") from None


def preflight(timeout=10):
    """서버가 살아 있는지 **일을 시작하기 전에** 확인한다.

    2026-08-29: ollama가 죽은 채로 24항목 스윕이 통째로 돌았다. 호출 672개가 전부
    연결 거부로 떨어졌는데 결과는 "F1 0.000"으로 나왔고, 낮에 1.000이 나왔던 v3까지
    0이었다. 측정 실패와 '전부 놓쳤다'가 같은 숫자로 보이면 안 된다.
    """
    try:
        with urllib.request.urlopen(f"{HOST}/api/tags", timeout=timeout) as r:
            json.loads(r.read().decode("utf-8"))
        return True
    except Exception as e:
        raise SystemExit(
            f"[probe] {HOST} 에 연결할 수 없다 ({type(e).__name__}: {e}). "
            f"`ollama serve`를 먼저 띄울 것 — 서버 없이 돌리면 모든 호출이 실패하는데 "
            f"그 결과가 0점처럼 보인다.")


def f1(tp, fp, fn):
    return 0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--item", default="v3")
    ap.add_argument("--scripts", nargs="+",
                    default=["variants/fast/script.py", "variants/fewshot/script.py"])
    ap.add_argument("--model", default="pps-gemma4:latest")
    ap.add_argument("--neg", type=int, default=24, help="음성 표본 수")
    ap.add_argument("--max-chars", type=int, default=20000, help="변형 D와 같은 값이 기본")
    ap.add_argument("--num-ctx", type=int, default=24576)
    ap.add_argument("--num-gpu", type=int, default=None,
                    help="GPU에 올릴 레이어 수. 낮출수록 VRAM·전력이 내려가고 느려진다.")
    ap.add_argument("--pause", type=float, default=0.0,
                    help="호출 사이 쉬는 초. 지속 부하를 끊어 피크와 발열을 낮춘다.")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "interim", "probe_item.json"))
    ap.add_argument("--fresh", action="store_true",
                    help="기존 결과를 무시하고 처음부터. 기본은 이어서 한다 — 중간에 끊겨도 "
                         "호출을 다시 태우지 않는다(호출 하나가 수 분이다).")
    a = ap.parse_args()

    os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
    os.environ.setdefault("PPS_OUTPUT_DIR", os.path.join(ROOT, "data", "interim"))
    os.environ["PPS_TIME_LIMIT"] = "10000000"

    with gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8") as f:
        recs = {json.loads(l)["id"]: json.loads(l) for l in f}
    labels = {r["id"]: r for r in csv.DictReader(
        io.open(os.path.join(ROOT, "data", "raw", "dev_labels.csv"), encoding="utf-8-sig"))}

    preflight()

    v = a.item
    pos = [i for i in recs if str(labels[i][v]).strip() in ("1", "1.0")]
    negall = [i for i in recs if i not in pos]
    rng = random.Random(a.seed)
    rng.shuffle(negall)
    sample = pos + negall[:a.neg]
    # 양성을 앞에 몰아 두면 **중간에 끊겼을 때 정밀도가 통째로 비어 버린다.**
    # 실제로 그렇게 잃었다(8/28 CUDA 오류, 9/56에서 사망 — 양성 8건만 남고 음성 0건).
    # 섞어 두면 어디서 끊겨도 부분 표본이 양·음을 같은 비율로 담는다. 이어하기는
    # (변형, id)로 맞추므로 순서가 바뀌어도 안전하다.
    rng.shuffle(sample)
    truth = {i: (1 if i in pos else 0) for i in sample}
    log(f"{v}: 양성 {len(pos)}건 전건 + 음성 {min(a.neg, len(negall))}건 = {len(sample)}호출/변형 (섞음)")

    # 이어하기 — (변형, id)가 이미 있으면 건너뛴다.
    results, per_call = {}, []
    done = {}
    if not a.fresh and os.path.exists(a.out):
        try:
            prev = json.load(io.open(a.out, encoding="utf-8"))
            if prev.get("항목") == v:
                per_call = prev.get("호출별", [])
                results = {k: x for k, x in (prev.get("결과") or {}).items()}
                done = {(c["변형"], c["id"]): c for c in per_call if "오류" not in c}
                log(f"이어하기: 이미 끝난 호출 {len(done)}건")
        except Exception as e:
            log(f"기존 결과 읽기 실패 → 처음부터: {type(e).__name__}: {e}")
    for spath in a.scripts:
        name = os.path.basename(os.path.dirname(spath))
        m = load(os.path.join(ROOT, spath) if not os.path.isabs(spath) else spath)
        tbl = m.item_table(os.environ["PPS_DATA_DIR"])
        schema = m.group_schema([v])
        cap = m.group_max_tokens(1)
        tp = fp = fn = tn = 0
        gated = errs = n_pos = 0   # n_pos = 실제로 판정까지 간 양성 수(재현율 분모)
        t0 = time.time()
        for n, rid in enumerate(sample, 1):
            rec = recs[rid]
            meta = rec.get("meta") or {}
            prev_c = done.get((name, rid))
            if prev_c is not None:
                pred = prev_c["예측"]
            elif not m.gate_passes(v, meta):
                pred = 0
                gated += 1
                per_call.append({"변형": name, "id": rid, "정답": truth[rid], "예측": 0,
                                 "게이트차단": True, "검토": ""})
                done[(name, rid)] = per_call[-1]
            else:
                msgs = m.build_messages(m.build_prefix(rec, a.max_chars),
                                        m.build_question(f"{v} 단독", [v], tbl, meta, None))
                try:
                    r = call(a.model, msgs, schema, cap, a.num_ctx, a.num_gpu)
                    if a.pause:
                        time.sleep(a.pause)
                    txt = (r.get("message") or {}).get("content", "") or ""
                    cell = (json.loads(txt) or {}).get(v) or {}
                    pred = 1 if cell.get("위반여부") == 1 else 0
                    per_call.append({"변형": name, "id": rid, "정답": truth[rid], "예측": pred,
                                     "게이트차단": False, "검토": (cell.get("검토") or "")[:300],
                                     "근거문구": (cell.get("근거문구") or "")[:200],
                                     "디코드": r.get("eval_count"), "프롬프트": r.get("prompt_eval_count")})
                    done[(name, rid)] = per_call[-1]
                except Exception as e:
                    errs += 1
                    # 호출 실패는 **판정이 아니다.** 예전에는 여기서 0으로 떨어뜨려
                    # 혼동행렬에 넣었는데, 그러면 서버가 죽은 것이 "음성으로 맞혔다"로
                    # 둔갑해 TN·FN을 부풀린다. 지표에서 아예 빼고 errs로만 센다.
                    pred = None
                    per_call.append({"변형": name, "id": rid, "정답": truth[rid],
                                     "오류": f"{type(e).__name__}: {str(e)[:150]}"})
            if pred is not None:
                t = truth[rid]
                if t == 1: n_pos += 1
                if t == 1 and pred == 1: tp += 1
                elif t == 0 and pred == 1: fp += 1
                elif t == 1 and pred == 0: fn += 1
                else: tn += 1
            if n % 5 == 0 or n == len(sample):
                log(f"  {name} {n}/{len(sample)} · TP{tp} FP{fp} FN{fn} TN{tn} "
                    f"· {time.time()-t0:.0f}s")
            io.open(a.out, "w", encoding="utf-8").write(json.dumps(
                {"항목": v, "표본": {"양성": len(pos), "음성": len(sample)-len(pos)},
                 "결과": results, "진행중": name, "호출별": per_call},
                ensure_ascii=False, indent=1))
        K = tp + fp
        judged = tp + fp + fn + tn
        # 판정까지 간 호출이 없거나 양성을 하나도 못 돌렸으면 **측정이 아니다.**
        # F1 0.0으로 적으면 "전부 놓쳤다"와 구별이 안 된다 — 실제로 그렇게 24항목을
        # 통째로 잘못 읽을 뻔했다.
        invalid = judged == 0 or n_pos == 0 or errs > judged
        results[name] = {
            "TP": tp, "FP": fp, "FN": fn, "TN": tn,
            "예측한_양성수_K": K, "정답_양성수_P": n_pos, "표본_양성수": len(pos),
            "정밀도": round(tp / K, 3) if K else None,
            "재현율": round(tp / n_pos, 3) if n_pos else None,
            "F1": None if invalid else round(f1(tp, fp, fn), 4),
            "게이트차단": gated, "호출오류": errs, "소요_s": round(time.time() - t0),
        }
        if invalid:
            results[name]["무효"] = (f"판정 {judged}건 · 오류 {errs}건 · 양성 판정 {n_pos}건"
                                    f" — 측정으로 쓸 수 없다")
        log(f"{name} → {json.dumps(results[name], ensure_ascii=False)}")

    io.open(a.out, "w", encoding="utf-8").write(json.dumps(
        {"항목": v, "표본": {"양성": len(pos), "음성": len(sample)-len(pos)},
         "결과": results, "호출별": per_call}, ensure_ascii=False, indent=1))
    log("결과 " + json.dumps(results, ensure_ascii=False))
    log(a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
