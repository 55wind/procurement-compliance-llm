# -*- coding: utf-8 -*-
"""무라벨·dev 공고에 외부 LLM 으로 24항목 라벨을 붙인다 — **검증셋 생성 전용**(제출 추론 코드가 아니다).

대회 규칙: 라벨 생성 단계에 한해 상용 LLM 사용 허용. 입력은 대회 제공 자료로 한정하고 웹 검색·외부 문서
결합은 끈다. 생성 코드·프롬프트·모델 버전을 scripts/ 에 남긴다(2차 평가 재현 대상).

  프롬프트  scripts/label_guide.md  (조달청 사전설명회 2026-08-24 의 항목 기준을 옮긴 것)
  모델      codex CLI → gpt-6-astra (버전은 실행 로그 run_meta.json 에 기록)
  격리      --sandbox read-only · tools.web_search=false · 빈 작업 폴더 · --ephemeral
  출력      <out>/<id>.json  {"v1": {"위반": 0|1, "근거": str|null}, ...}  — 이어서 돌리기 가능

사용:
  python scripts/label_llm.py --input data/raw/dev.jsonl.gz --out data/labels/dev_astra --dry-run
  python scripts/label_llm.py --input data/raw/dev.jsonl.gz --out data/labels/dev_astra --workers 4
"""
import argparse, concurrent.futures as cf, datetime, gzip, io, json, os, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUIDE = os.path.join(ROOT, "scripts", "label_guide.md")
ITEMS = [f"v{i}" for i in range(1, 25)]
ABSENCE = {"v10", "v11", "v16", "v18", "v20"}
BOUNDARY = ("IMPORTANT: Do NOT read or execute any files under ~/.claude/, ~/.agents/, .claude/skills/, or agents/. "
            "Do not run shell commands or read any files at all. Do not browse the web. "
            "Answer only from the notice text included below.\n\n")


def schema() -> dict:
    cell = {"type": "object", "additionalProperties": False, "required": ["위반", "근거"],
            "properties": {"위반": {"type": "integer", "enum": [0, 1]},
                           "근거": {"type": ["string", "null"], "maxLength": 500}}}
    return {"type": "object", "additionalProperties": False, "required": ITEMS,
            "properties": {v: cell for v in ITEMS}}


def build_prompt(rec: dict, guide: str) -> str:
    meta = rec.get("meta") or {}
    docs = []
    for d in rec.get("docs") or []:
        docs.append(f"[문서: {d.get('type')} · {d.get('doc_id')}]\n{d.get('text') or ''}")
    return (BOUNDARY + guide
            + "\n\n## 나라장터 등록값(메타)\n" + json.dumps(meta, ensure_ascii=False, indent=1)
            + "\n\n## 공고 문서 (전문)\n" + "\n\n".join(docs)
            + "\n\n위 공고에 대해 v1~v24 판정 JSON 을 낸다.")


def run_one(rec: dict, guide: str, out_dir: str, model: str, effort: str, schema_path: str, timeout: int) -> str:
    rid = rec["id"]
    dst = os.path.join(out_dir, f"{rid}.json")
    if os.path.exists(dst):
        return f"{rid} skip"
    prompt = build_prompt(rec, guide)
    with tempfile.TemporaryDirectory() as work:
        last = os.path.join(work, "last.json")
        cmd = ["codex", "exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only",
               "-C", work, "-m", model, "-c", f'model_reasoning_effort="{effort}"',
               "-c", "tools.web_search=false", "--output-schema", schema_path, "-o", last, "-"]
        t0 = time.time()
        try:
            p = subprocess.run(cmd, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout,
                               shell=(os.name == "nt"))
        except subprocess.TimeoutExpired:
            return f"{rid} TIMEOUT"
        if not os.path.exists(last):
            err = (p.stderr or b"").decode("utf-8", "ignore")[-300:]
            return f"{rid} FAIL rc={p.returncode} {err!r}"
        raw = io.open(last, encoding="utf-8").read()
    try:
        obj = json.loads(raw)
        assert all(v in obj and obj[v].get("위반") in (0, 1) for v in ITEMS)
    except Exception as e:
        return f"{rid} BADJSON {type(e).__name__}"
    for v in ABSENCE:
        obj[v]["근거"] = None
    obj["_sec"] = round(time.time() - t0, 1)
    tmp = dst + ".tmp"
    io.open(tmp, "w", encoding="utf-8").write(json.dumps(obj, ensure_ascii=False))
    os.replace(tmp, dst)
    return f"{rid} ok {obj['_sec']}s"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", default="gpt-6-astra")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--dry-run", action="store_true", help="모델을 부르지 않고 프롬프트 파일만 쓴다")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    guide = io.open(GUIDE, encoding="utf-8").read()
    recs = [json.loads(l) for l in gzip.open(a.input, "rt", encoding="utf-8")]
    if a.limit:
        recs = recs[:a.limit]
    schema_path = os.path.join(a.out, "_schema.json")
    io.open(schema_path, "w", encoding="utf-8").write(json.dumps(schema(), ensure_ascii=False))
    if a.dry_run:
        pd = os.path.join(a.out, "_prompts")
        os.makedirs(pd, exist_ok=True)
        sizes = []
        for r in recs:
            s = build_prompt(r, guide)
            sizes.append(len(s))
            io.open(os.path.join(pd, r["id"] + ".txt"), "w", encoding="utf-8").write(s)
        sizes.sort()
        print(f"dry-run {len(recs)}건 · 프롬프트 글자 중앙 {sizes[len(sizes)//2]:,} · 최대 {sizes[-1]:,}")
        return 0
    meta = {"model": a.model, "effort": a.effort, "codex": subprocess.run("codex --version", shell=True,
            capture_output=True, text=True).stdout.strip(), "guide": "scripts/label_guide.md",
            "input": a.input, "started": datetime.datetime.now().isoformat(timespec="seconds"),
            "isolation": "sandbox=read-only, tools.web_search=false, empty cwd, ephemeral"}
    io.open(os.path.join(a.out, "run_meta.json"), "w", encoding="utf-8").write(json.dumps(meta, ensure_ascii=False, indent=1))
    todo = [r for r in recs if not os.path.exists(os.path.join(a.out, r["id"] + ".json"))]
    print(f"라벨 대상 {len(todo)}/{len(recs)}건 · workers {a.workers} · {a.model}/{a.effort}", flush=True)
    with cf.ThreadPoolExecutor(a.workers) as ex:
        futs = [ex.submit(run_one, r, guide, a.out, a.model, a.effort, schema_path, a.timeout) for r in todo]
        for i, f in enumerate(cf.as_completed(futs), 1):
            print(f"[{i}/{len(todo)}] {f.result()}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
