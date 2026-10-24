"""로컬 GPU(RTX 3080 10GB)로 dev를 채점하기 위한 러너.

제출이 하루 1회로 바뀌어 남은 정보 예산이 33회뿐이다(docs/findings.md §16). 구조 실험을
제출로 재는 건 너무 비싸다. 이 파일은 변형 스크립트의 `runner_cls` 자리에 ollama 러너를
끼워 dev를 로컬에서 돌린다.

**제출 코드는 한 줄도 건드리지 않는다.** 변형 모듈을 import해서 그 `run()`에 러너 클래스만
바꿔 넘긴다. 제출 zip에는 이 파일이 들어가지 않으므로 평가 서버 코드에 외부 엔드포인트가
생기지 않는다.

주의: RTX 3080(10GB)에서 이 모델은 디코드 1.17 tok/s다(51% CPU 오프로드). dev 200건
1회가 약 132시간이라 실용적이지 않다. 이 파일은 GPU를 빌렸을 때 쓰기 위한 것이고,
배선 자체는 작은 모델로 검증했다. docs/findings.md §24.

    python scripts/local_runner.py --script variants/peritem/script.py --limit 20
    python scripts/score.py out/local/peritem/submission.csv data/raw/dev_labels.csv --per-item

## 이 결과를 어디까지 믿을 것인가

- 모델은 `google/gemma-4-26B-A4B-it-qat-q4_0`(공식 QAT 4비트)이고 평가 서버는 int8이다.
  QAT는 4비트로 눌릴 것을 전제로 학습한 버전이라 후처리 Q4보다 원본에 가깝지만 같지는 않다.
- 구조화 출력 구현이 다르다 (ollama의 JSON schema 강제 vs vLLM xgrammar).
- **큰 효과(분할 6->24 같은 0.05 이상)의 방향을 보는 데 쓴다. 0.02 수준의 차이는 양자화
  노이즈와 구분되지 않으므로 제출로 확인한다.**
- **실행 시간은 프록시가 아니다.** ollama는 슬롯별 KV 캐시라 공고 내 접두 재사용이 vLLM만큼
  되지 않는다. 로컬이 느린 것과 평가 서버가 느린 것은 다른 얘기다. 그래서 기본값은 시간
  가드를 사실상 끄고 돌린다.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent
TOK_DIR = ROOT / "models" / "gemma-4-tok"
DEFAULT_MODEL = "hf.co/google/gemma-4-26B-A4B-it-qat-q4_0-gguf:latest"
DEFAULT_HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")


def log(msg):
    print(f"[local] {msg}", file=sys.stderr, flush=True)


class OllamaRunner:
    """변형 스크립트의 러너 계약을 그대로 구현한다: sampling / count_tokens / chat."""

    def __init__(self, schema=None, *, model=DEFAULT_MODEL, host=DEFAULT_HOST, seed=0,
                 num_ctx=16384, concurrency=4, timeout=900, **_ignored):
        t0 = time.time()
        self.model = model
        self.host = host.rstrip("/")
        self.seed = seed
        self.num_ctx = num_ctx
        self.concurrency = concurrency
        self.timeout = timeout
        # 호출별 계측. 평가 서버 시간 모델에 비어 있던 값이 여기서 나온다:
        # 실제 디코드 토큰 수(스키마 상한이 아니라)와 프리필 재사용률.
        self.stats: List[Dict[str, Any]] = []

        # 토큰 수는 평가 서버와 같아야 프롬프트 예산 로직이 같은 판단을 한다.
        # 고정 모델의 tokenizer.json + chat_template.jinja를 그대로 쓴다 (가중치 아님).
        from tokenizers import Tokenizer
        self.tok = Tokenizer.from_file(str(TOK_DIR / "tokenizer.json"))
        self._tpl = None
        tpl = TOK_DIR / "chat_template.jinja"
        if tpl.exists():
            try:
                import jinja2
                env = jinja2.Environment(trim_blocks=True, lstrip_blocks=True)
                env.policies["json.dumps_kwargs"] = {"ensure_ascii": False}
                self._tpl = env.from_string(tpl.read_text(encoding="utf-8"))
            except ImportError:
                pass

        self._warm()
        OllamaRunner._last_stats = self.stats
        self.load_seconds = time.time() - t0
        log(f"모델 {model} 준비 {self.load_seconds:.1f}s / num_ctx={num_ctx} / 동시 {concurrency}")

    # --- 러너 계약 ---
    def sampling(self, schema, max_tokens):
        return {"schema": schema, "max_tokens": max_tokens}

    def count_tokens(self, messages):
        if self._tpl is not None:
            try:
                text = self._tpl.render(messages=messages, add_generation_prompt=True,
                                        bos_token="<bos>")
                return len(self.tok.encode(text, add_special_tokens=False).ids)
            except Exception:
                pass
        body = "\n".join(m["content"] for m in messages)
        return len(self.tok.encode(body, add_special_tokens=False).ids) + 18

    def chat(self, batch, params):
        n = max(1, min(self.concurrency, len(batch)))
        with ThreadPoolExecutor(max_workers=n) as ex:
            return list(ex.map(lambda a: self._one(*a), zip(batch, params)))

    # --- 내부 ---
    def _post(self, path, payload, timeout):
        req = urllib.request.Request(
            f"{self.host}{path}", method="POST",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def _warm(self):
        """모델을 미리 올려 둔다 — 첫 호출에서 로드 시간이 튀지 않게."""
        self._post("/api/chat", {
            "model": self.model, "stream": False, "keep_alive": "60m",
            "messages": [{"role": "user", "content": "ok"}],
            "options": {"temperature": 0, "num_predict": 1, "num_ctx": self.num_ctx},
        }, timeout=self.timeout)

    def _one(self, messages, p):
        payload = {
            "model": self.model, "stream": False, "keep_alive": "60m",
            "messages": messages,
            "format": p["schema"],
            "options": {
                "temperature": 0.0, "seed": self.seed, "top_p": 1.0,
                "num_predict": p["max_tokens"], "num_ctx": self.num_ctx,
            },
        }
        for attempt in (1, 2):
            try:
                r = self._post("/api/chat", payload, self.timeout)
                self.stats.append({
                    "prompt_tokens": r.get("prompt_eval_count", 0),
                    "decode_tokens": r.get("eval_count", 0),
                    "prompt_s": r.get("prompt_eval_duration", 0) / 1e9,
                    "decode_s": r.get("eval_duration", 0) / 1e9,
                    "cap": p["max_tokens"],
                })
                return (r.get("message") or {}).get("content", "") or ""
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempt == 2:
                    log(f"  ! 호출 실패 -> 빈 출력: {type(e).__name__}: {str(e)[:120]}")
                    return ""
                time.sleep(2.0)
        return ""


def load_variant(path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("variant", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default="variants/peritem/script.py")
    ap.add_argument("--input", default="data/raw/dev.jsonl.gz")
    ap.add_argument("--data-dir", default="data/raw/data")
    ap.add_argument("--out", default=None, help="기본 = out/local/<변형이름>/")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--chunk", type=int, default=4)
    ap.add_argument("--max-chars", type=int, default=None)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--num-ctx", type=int, default=16384)
    ap.add_argument("--time-limit", type=float, default=None,
                    help="시간 가드 상한(초). 기본은 사실상 무제한 — 로컬이 느린 것과 "
                         "평가 서버가 느린 것은 다른 얘기라 계획 강등이 일어나면 안 된다.")
    a = ap.parse_args()

    if not (TOK_DIR / "tokenizer.json").exists():
        sys.exit(f"{TOK_DIR}/tokenizer.json 이 없다. scripts/token_budget.py 상단의 "
                 "hf_hub_download 명령으로 먼저 받을 것.")

    # 변형 모듈은 import 시점에 DEADLINE을 굳히므로 그 전에 설정해야 한다.
    os.environ["PPS_TIME_LIMIT"] = str(a.time_limit if a.time_limit else 10 ** 7)
    name = Path(a.script).parent.name
    out_dir = Path(a.out) if a.out else (ROOT / "out" / "local" / name)
    out_dir.mkdir(parents=True, exist_ok=True)
    os.environ["PPS_OUTPUT_DIR"] = str(out_dir)
    os.environ["PPS_DATA_DIR"] = a.data_dir

    v = load_variant(a.script)
    runner_kw = dict(model=a.model, host=a.host, concurrency=a.concurrency,
                     num_ctx=a.num_ctx, seed=getattr(v, "SEED", 0))

    log(f"변형 {a.script} -> {out_dir}")
    t0 = time.time()
    report = v.run(
        a.input, str(out_dir / "submission.csv"), OllamaRunner,
        limit=a.limit, chunk=a.chunk,
        max_chars=a.max_chars if a.max_chars else v.DEFAULT_MAX_CHARS,
        data_dir=a.data_dir, **runner_kw
    )
    log(json.dumps(report, ensure_ascii=False))
    log(f"총 {time.time() - t0:.0f}s")

    # --- 계측 요약 ---
    st = getattr(OllamaRunner, "_last_stats", None) or []
    if st:
        import statistics as stt
        dec = [x["decode_tokens"] for x in st]
        pre = [x["prompt_tokens"] for x in st]
        hit = [x for x in st if x["prompt_s"] < 0.05]
        cap_hit = [x for x in st if x["decode_tokens"] >= x["cap"]]
        summary = {
            "호출수": len(st),
            "디코드_토큰_중앙": stt.median(dec), "디코드_토큰_평균": round(stt.mean(dec), 1),
            "디코드_토큰_최대": max(dec), "디코드_상한_도달": len(cap_hit),
            "프롬프트_토큰_중앙": stt.median(pre), "프롬프트_토큰_합": sum(pre),
            "접두캐시_적중_추정": len(hit),
            "프리필_tok_s": round(sum(pre) / max(sum(x["prompt_s"] for x in st), 1e-9), 1),
            "디코드_tok_s": round(sum(dec) / max(sum(x["decode_s"] for x in st), 1e-9), 2),
        }
        log("계측 " + json.dumps(summary, ensure_ascii=False))
        (out_dir / "stats.json").write_text(
            json.dumps({"요약": summary, "호출별": st}, ensure_ascii=False, indent=1),
            encoding="utf-8")
    print(out_dir / "submission.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
