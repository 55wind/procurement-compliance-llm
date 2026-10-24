# -*- coding: utf-8 -*-
"""고정 모델을 실제로 한 번씩 불러 **실제 디코드 길이**를 잰다.

시간 모델에 비어 있던 값이 이것 하나다. 스키마의 max_tokens는 상한일 뿐이고, 실행 시간을
정하는 것은 모델이 실제로 뱉는 토큰 수다. dev 전건을 로컬에서 도는 것은 불가능하지만
(RTX 3080에서 1.17 tok/s), 호출 몇 개면 이 숫자는 나온다.

같이 확인하는 것:
  - 새 스키마(검토 100자 우선 / 근거문구 400자)로 JSON이 정상적으로 닫히는가
  - 구조화 디코딩이 필드 선언 순서를 강제하는가 ("검토"가 "위반여부"보다 먼저 나오는가)
  - 상한(num_predict)에 걸려 잘리는 호출이 있는가

    python scripts/probe_decode.py --script variants/fast/script.py --items v3 v5 v22 v10

주의: 이 파일은 제출 zip에 들어가지 않는다. 평가 서버 코드에 외부 엔드포인트가 생기지 않는다.
"""
import argparse
import gzip
import importlib.util
import io
import json
import os
import statistics as st
import sys
import time
import urllib.error
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")


def load(path):
    spec = importlib.util.spec_from_file_location("variant", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def call(model, messages, schema, num_predict, num_ctx, timeout=1800):
    payload = {
        "model": model, "stream": False, "keep_alive": "60m", "messages": messages,
        "format": schema,
        "options": {"temperature": 0.0, "seed": 0, "top_p": 1.0,
                    "num_predict": num_predict, "num_ctx": num_ctx},
    }
    req = urllib.request.Request(
        f"{HOST}/api/chat", method="POST",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:600]
        raise RuntimeError(f"HTTP {e.code}: {body}") from None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default="variants/fast/script.py")
    ap.add_argument("--model", default="pps-gemma4:latest")
    ap.add_argument("--items", nargs="+", default=["v3", "v5", "v22", "v10"])
    ap.add_argument("--record", type=int, default=0, help="dev의 몇 번째 공고인가")
    ap.add_argument("--max-chars", type=int, default=6000)
    ap.add_argument("--num-ctx", type=int, default=8192)
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "interim", "probe_decode.json"))
    a = ap.parse_args()

    os.environ.setdefault("PPS_DATA_DIR", os.path.join(ROOT, "data", "raw", "data"))
    os.environ.setdefault("PPS_OUTPUT_DIR", os.path.join(ROOT, "data", "interim"))
    os.environ.setdefault("PPS_TIME_LIMIT", "10000000")

    m = load(os.path.join(ROOT, a.script) if not os.path.isabs(a.script) else a.script)
    tbl = m.item_table(os.environ["PPS_DATA_DIR"])
    with gzip.open(os.path.join(ROOT, "data", "raw", "dev.jsonl.gz"), "rt", encoding="utf-8") as f:
        recs = [json.loads(l) for l in f]
    rec = recs[a.record]
    meta = rec.get("meta") or {}
    prefix = m.build_prefix(rec, a.max_chars)

    rows = []
    for v in a.items:
        q = m.build_question(f"{v} 단독", [v], tbl, meta, None)
        msgs = m.build_messages(prefix, q)
        schema = m.group_schema([v])
        cap = m.group_max_tokens(1)
        t0 = time.time()
        r = call(a.model, msgs, schema, cap, a.num_ctx)
        wall = time.time() - t0
        txt = (r.get("message") or {}).get("content", "") or ""
        parsed, order_ok, err = None, None, ""
        try:
            parsed = json.loads(txt)
            keys = list((parsed.get(v) or {}).keys())
            order_ok = keys[:1] == ["검토"] if keys else False
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        rows.append({
            "항목": v,
            "프롬프트_토큰": r.get("prompt_eval_count", 0),
            "디코드_토큰": r.get("eval_count", 0),
            "상한": cap,
            "상한도달": r.get("eval_count", 0) >= cap,
            "프리필_s": round(r.get("prompt_eval_duration", 0) / 1e9, 1),
            "디코드_s": round(r.get("eval_duration", 0) / 1e9, 1),
            "벽시계_s": round(wall, 1),
            "JSON_파싱": err or "OK",
            "검토_먼저": order_ok,
            "출력": txt,
        })
        d = rows[-1]
        print(f"{v:>4}  프롬프트 {d['프롬프트_토큰']:>6,}  디코드 {d['디코드_토큰']:>4}/{cap}"
              f"  {d['벽시계_s']:>6.1f}s  JSON {d['JSON_파싱']}  검토먼저 {order_ok}")

    dec = [r["디코드_토큰"] for r in rows]
    summary = {
        "호출수": len(rows),
        "디코드_토큰_중앙": st.median(dec), "디코드_토큰_평균": round(st.mean(dec), 1),
        "디코드_토큰_최대": max(dec), "상한": rows[0]["상한"],
        "상한도달": sum(1 for r in rows if r["상한도달"]),
        "JSON_실패": sum(1 for r in rows if r["JSON_파싱"] != "OK"),
        "검토_먼저_아님": sum(1 for r in rows if r["검토_먼저"] is False),
        "프리필_tok_s": round(sum(r["프롬프트_토큰"] for r in rows)
                              / max(sum(r["프리필_s"] for r in rows), 1e-9), 1),
        "디코드_tok_s": round(sum(dec) / max(sum(r["디코드_s"] for r in rows), 1e-9), 2),
    }
    io.open(a.out, "w", encoding="utf-8").write(
        json.dumps({"요약": summary, "호출별": rows}, ensure_ascii=False, indent=1))
    print("\n요약 " + json.dumps(summary, ensure_ascii=False))
    print(a.out)


if __name__ == "__main__":
    raise SystemExit(main())
