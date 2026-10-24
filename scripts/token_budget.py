"""고정 모델 토크나이저로 프롬프트 토큰 예산을 실측한다.

베이스라인의 `MockRunner.count_tokens`는 `글자수 // 2`라는 가짜 추정치라 실제 예산 설계에
쓸 수 없다. 이 스크립트는 `google/gemma-4-26B-A4B-it`의 tokenizer.json을 그대로 써서
베이스라인과 동일한 프롬프트를 만들고 실제 토큰 수를 센다.

토크나이저 파일은 저장소에 담지 않는다. 없으면 아래로 받는다(수 MB, 가중치 아님):

    python -c "from huggingface_hub import hf_hub_download as d; \
        [d('google/gemma-4-26B-A4B-it', f, local_dir='models/gemma-4-tok') \
         for f in ['tokenizer.json','tokenizer_config.json','config.json','chat_template.jinja']]"

    python scripts/token_budget.py
    python scripts/token_budget.py --caps 4000,12000,20000,28000 --max-model-len 32768
"""

import argparse
import os
import gzip
import importlib.util
import json
import sys
from pathlib import Path

from tokenizers import Tokenizer

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

TOK_DIR = Path("models/gemma-4-tok")
BASELINE = Path(os.environ.get("PPS_SCRIPT", "submit/script.py"))
MAX_TOKENS_OUT = 1536  # 베이스라인의 구조화 출력 토큰 예산


def load_baseline():
    """submit/script.py를 모듈로 읽어 프롬프트 구성 함수를 그대로 쓴다 (vllm은 지연 import라 안전)."""
    spec = importlib.util.spec_from_file_location("baseline", BASELINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def chat_overhead(tok: Tokenizer) -> int:
    """chat template이 씌우는 고정 토큰 수.

    템플릿을 실제로 렌더링해서 재고, 본문 토큰 수를 빼서 순수 오버헤드만 남긴다.
    (템플릿 원문의 리터럴을 세는 방식은 tool-calling 매크로 소스까지 세어 크게 틀린다.)
    """
    tpl = TOK_DIR / "chat_template.jinja"
    if not tpl.exists():
        return 16
    try:
        import jinja2
    except ImportError:
        return 16

    probe_sys, probe_user = "SYSPROBE", "USERPROBE"
    env = jinja2.Environment(trim_blocks=True, lstrip_blocks=True)
    env.policies["json.dumps_kwargs"] = {"ensure_ascii": False}
    try:
        rendered = env.from_string(tpl.read_text(encoding="utf-8")).render(
            messages=[
                {"role": "system", "content": probe_sys},
                {"role": "user", "content": probe_user},
            ],
            add_generation_prompt=True,
            bos_token="<bos>",
        )
    except jinja2.TemplateError:
        return 16

    total = len(tok.encode(rendered, add_special_tokens=False).ids)
    body = sum(len(tok.encode(p, add_special_tokens=False).ids) for p in (probe_sys, probe_user))
    return max(0, total - body)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="data/raw/dev.jsonl.gz")
    ap.add_argument("--data-dir", default="data/raw/data")
    ap.add_argument("--caps", default="4000,8000,12000,16000,20000,24000,28000,32000")
    ap.add_argument("--max-model-len", type=int, default=16384)
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()

    tok_path = TOK_DIR / "tokenizer.json"
    if not tok_path.exists():
        sys.exit(f"{tok_path} 가 없다. 모듈 docstring의 다운로드 명령을 먼저 실행할 것.")
    tok = Tokenizer.from_file(str(tok_path))
    bl = load_baseline()

    with gzip.open(args.input, "rt", encoding="utf-8") as fh:
        recs = [bl.normalize(json.loads(l)) for l in fh if l.strip()]
    if args.limit:
        recs = recs[: args.limit]

    tbl = bl.item_table(args.data_dir)
    system_prompt = bl.build_system_prompt(tbl)
    # 변형에 따라 항목 목록이 사용자 메시지로 내려가 있다. 그 경우 항목표를 넘겨야
    # 실제 프롬프트와 같아진다 — 안 넘기면 조문이 통째로 빠진 채로 재게 된다.
    import inspect
    wants_tbl = "tbl" in inspect.signature(bl.build_user_prompt).parameters
    user_prompt = (lambda r, cap: bl.build_user_prompt(r, cap, tbl)) if wants_tbl else bl.build_user_prompt
    n_sys = len(tok.encode(system_prompt, add_special_tokens=False).ids)
    n_over = chat_overhead(tok)
    budget = args.max_model_len - MAX_TOKENS_OUT

    print(f"{args.input} — {len(recs)}건")
    print(f"시스템 프롬프트 {n_sys:,} 토큰 · chat template 오버헤드 ~{n_over} 토큰")
    print(f"프롬프트 예산 {budget:,} 토큰 (max_model_len {args.max_model_len:,} − 출력 {MAX_TOKENS_OUT:,})")

    # 한국어 글자당 토큰 비율 — 문서 원문 기준
    raw = [d["text"] for r in recs for d in r["docs"]]
    sample = raw[:400]
    n_chars = sum(len(t) for t in sample)
    n_toks = sum(len(e.ids) for e in tok.encode_batch(sample, add_special_tokens=False))
    print(f"\n문서 원문 {n_chars:,}자 → {n_toks:,} 토큰  ({n_chars / n_toks:.2f} 글자/토큰)")

    print(f"\n{'max_chars':>10} {'p50':>8} {'p90':>8} {'max':>8}  {'예산초과':>7}  {'전문수용':>7}")
    for cap in (int(c) for c in args.caps.split(",")):
        counts = []
        full = 0
        for r in recs:
            user = user_prompt(r, cap)
            counts.append(n_sys + n_over + len(tok.encode(user, add_special_tokens=False).ids))
            full += int(sum(len(d["text"]) for d in r["docs"]) <= cap)
        counts.sort()
        over = sum(1 for c in counts if c > budget)
        p = lambda f: counts[min(int(len(counts) * f), len(counts) - 1)]
        print(
            f"{cap:>10,} {p(0.5):>8,} {p(0.9):>8,} {counts[-1]:>8,}"
            f"  {over / len(counts):>6.1%}  {full / len(recs):>6.1%}"
        )


if __name__ == "__main__":
    main()
