# -*- coding: utf-8 -*-
"""ec262 검수 워크플로(wf_80efda1a-8fa)를 계정을 골라 이어 돌리는 실행기(9/25).

워크플로 도구의 에이전트는 현재 대화 계정으로만 돈다 — 사용자 요청: **sswind 계정 Opus 5.5 를 먼저 쓰고, 한도에 걸리면 현재 계정으로**.
그래서 같은 지시문·스키마·판정 규칙(수정 제안마다 3관점 반박, 둘 이상이 반박 못 해야 생존)을 `claude -p`(헤드리스)로 돌린다.
- 이미 끝난 에이전트(워크플로 journal.jsonl 의 result)는 재사용한다.
- 에이전트마다 결과를 파일로 남긴다(state/<라벨>.json) — 멈춰도 다시 실행하면 이어서 한다.
- 계정 순서: sswind(CLAUDE_CONFIG_DIR=~/.claude-sswind) → 현재 계정(기본 설정). 한도 메시지를 보면 그 계정을 소진으로 표시하고 다음으로.
  둘 다 소진이면 멈추고 종료 코드 3.
    python scripts/wf_runner.py [--workers 4] [--start HH:MM]
"""
import argparse, concurrent.futures as cf, datetime, io, json, os, re, subprocess, sys, threading, time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.environ.get("WF_SCRATCH", os.path.join(ROOT, "scratchpad"))
BRIEF = S + "/ec262_audit_brief.md"
LOO = S + "/loo"
STATE = S + "/wf_runner"
JOURNAL = os.environ.get("WF_JOURNAL", os.path.join(S, "journal.jsonl"))
HOME = os.path.expanduser("~")
ACCOUNTS = [("sswind", os.path.join(HOME, ".claude-sswind")), ("main", None)]
EXHAUSTED = set()
LOCK = threading.Lock()
RX_LIMIT = re.compile(r"session limit|usage limit|hit your|limit reached|rate limit|Claude AI usage|quota", re.I)

PATCHES = [("a19_rule", "v19"), ("a23_late", "v23"), ("a234", "v2 v3 v4"), ("a5678", "v5 v6 v7 v8"), ("a9_12_13", "v9 v12 v13"),
           ("a14_18", "v14 v15 v16 v17 v18"), ("a24_title", "v24"), ("a_region_limit", "v5 v6 v7"), ("a_v9_equiv", "v9"),
           ("a_v9_definition", "v9"), ("a_v18_level", "v17 v18"), ("a_v15_gate_off", "v15"), ("a_v16_cert_off", "v16"),
           ("a_v1_sentence", "v1"), ("a_v1_noqualblock", "v1"), ("a_v9_specblock", "v9")]
PROMPT_PATCHES = {"a_v1_noqualblock", "a_v9_specblock"}
FAMILIES = [
    ("fam_v1", "v1", "417321 417633 417746 417940(질문 6) 417272"),
    ("fam_v2_v8", "v2 v3 v4 v5 v6 v7 v8", "417853 417908 417633 417272(Q3) 417262 417699"),
    ("fam_v9", "v9", "417272(Q2) 417706 417745"),
    ("fam_v10_v13", "v10 v11 v12 v13", "417282 417272(Q1) 417746 417849 417705"),
    ("fam_v14_v18", "v14 v15 v16 v17 v18", "417698 417700 417705 417746 417633 417706"),
    ("fam_v19_v21", "v19 v20 v21", "417940(질문 2·3) 417849 417746 417282"),
    ("fam_v22_v24", "v22 v23 v24", "417940(질문 1·4·5) 417699 417272(Q3) 417706 417745"),
    ("fam_common", "공통(근거 문구·출력·부재탐지·라벨 0 의미·평가셋 설계)", "417195 417197 417239 417245 417766 417940(질문 7)"),
]

FINDINGS = {"type": "object", "properties": {
    "unit": {"type": "string"}, "summary": {"type": "string"},
    "findings": {"type": "array", "items": {"type": "object", "properties": {
        "title": {"type": "string"}, "item": {"type": "string"},
        "kind": {"type": "string", "enum": ["remove_patch", "modify_rule", "add_rule", "keep", "note"]},
        "organizer_evidence": {"type": "string"}, "data_evidence": {"type": "string"}, "proposed_change": {"type": "string"},
        "expected_effect": {"type": "string"}, "confidence": {"type": "string", "enum": ["high", "medium", "low"]}},
        "required": ["title", "item", "kind", "organizer_evidence", "data_evidence", "proposed_change", "expected_effect", "confidence"]}}},
    "required": ["unit", "summary", "findings"]}
VERDICT = {"type": "object", "properties": {"refuted": {"type": "boolean"}, "reason": {"type": "string"}, "measured": {"type": "string"}},
           "required": ["refuted", "reason", "measured"]}

COMMON = f"""먼저 검수 안내서 {BRIEF} 를 끝까지 읽어라(작업 폴더·금지 사항·LB 이력·교훈·검증셋 신뢰도·자료 위치·도구가 있다).
코드와 기존 파일을 고치지 마라. 시험용 판·패치가 필요하면 안내서의 이름 규칙(audit_<라벨>_*)을 지키고, 무거운 재생은 nice -n 10 으로 한 번에 하나만.
판단 원칙: (1) 주최측 답변·설명회 자막이 명시적으로 지지/반대하면 그것이 최우선(dev 라벨보다 우선 — 주최측이 dev 라벨 노이즈를 인정했고 평가셋은 별도 다층 검증),
(2) 답변이 없으면 dev 주최측 라벨, 검증셋(신뢰 항목만 신뢰), LB 이력 순으로 본다, (3) 효과가 0칸이면 keep/note.
인용은 글번호와 원문 문장으로 정확히. 모르는 것은 모른다고 적어라. 한국어로 답하라."""

LENSES = [
    ("answers", "주최측 답변 충실성 관점에서 이 제안을 반박하라. 게시판 원문·설명회 자막·항목표를 직접 열어 확인하라. 제안이 답변을 잘못 인용했거나, 답변과 반대 방향이거나, 답변이 다루지 않는 것을 답변이 지지한다고 과장했으면 refuted=true. 답변이 제안을 명확히 지지하면 refuted=false. 확실하지 않으면 refuted=true."),
    ("data", "데이터 관점에서 이 제안을 반박하라. 제안의 예상 효과를 측정으로 확인하라 — 필요하면 audit_<라벨> 이름으로 판을 만들어 scripts/loo_eval.py 로 재라(nice -n 10, 한 번만). 바뀌는 칸을 직접 읽어 주최측 기준으로 맞는지 판정하라. 효과가 재현되지 않거나, 0칸이거나, 잃는 정답이 더 많으면 refuted=true. measured 에 측정 결과를 적어라."),
    ("risk", "LB 위험 관점에서 이 제안을 반박하라. 안내서의 LB 이력과 교훈을 보라: dev 를 크게 올리는 억제형 변경(fast113·ec244)은 LB 를 떨어뜨렸고, 주최측 답변에 근거한 해석 규칙을 담은 ec251 이 최고였다. 이 제안이 과거에 LB 를 떨어뜨린 유형(dev 표본 맞춤 억제, 저신뢰 라벨 기반 절단, 주최측 답변 반대 방향, dev 노이즈 라벨 추종)에 해당하면 refuted=true. 평가셋이 주최측 답변 기준으로 다층 검증됐다는 점을 감안하라."),
]


def audit_prompt(name, items, threads=None):
    if name.startswith("fam_"):
        return f"""{COMMON}

당신은 ec262 의 '주최측 답변 준수' 검수자다. 항목군: {items}. 관련 게시판 스레드: {threads} (다른 스레드에도 관련 답이 있으면 함께 본다).
1) 해당 스레드 원문의 질문과 주최측 답변, docs/briefing_transcript.md(사전설명회 자막), data/raw/data/항목표.json 비고, docs/competition.md 요약에서
   이 항목군에 대해 주최측이 밝힌 판정 규칙을 빠짐없이 목록화하라.
2) 규칙마다 variants/ec262/script.py 에서 해당 처리(GATES, fact_decide, qual_decide, finalize, evidence_contradicts, 인라인 패치 _PATCH_SRC_*,
   CRITERIA 문구, FACT_QUESTION·QUAL 질문 문구, 코드 정규식)를 추적해 준수/위반/불명을 판정하라.
3) 위반이면 finding(kind=modify_rule 또는 add_rule 또는 remove_patch)에 구체적 수정안과 영향 추정을 넣어라. 가능하면 err_list.py·cell_diff.py 로 칸 수를 재라.
   준수한 규칙은 kind=note 로 짧게(규칙·코드 위치). dev 라벨과 답변이 부딪히는 곳은 반드시 적어라.
unit 필드에는 "{name}" 을 넣어라."""
    if name in PROMPT_PATCHES:
        data = ("이 패치는 프롬프트를 바꾼다. 효과 측정은 docs/valset_2026-09-24.md 의 'v1 실행 결함'·'ec251'·'ec253' 기록과 LB(ec251 0.7343)를 보라."
                if name == "a_v1_noqualblock" else
                f"이 패치는 프롬프트를 바꾼다. 효과 측정은 {LOO}/a_v9_specblock.txt (ec253 블록 없음 → ec262 블록 있음, GPU 덤프 두 개 비교 — 다른 항목의 변화는 GPU 재실행 흔들림)와 docs/valset_2026-09-24.md 의 ec258 기록을 보라.")
    else:
        data = f"하나씩 빼기 측정 {LOO}/{name}.txt (패치를 뺀 판 → 넣은 판: dev 주최측 라벨·검증셋·풀 효과, 바뀐 칸 목록)를 읽어라."
    return f"""{COMMON}

당신은 ec262 의 패치 검수자다. 대상 패치: scripts/patches/{name}.py (대상 항목 {items}).
1) 패치 파일 전체와 머리 주석(도입 이유)을 읽고, ec262 안에서 무엇을 어떻게 바꾸는지 variants/ec262/script.py 의 관련 함수로 확인하라.
2) {data}
3) 게시판 원문·설명회 자막·항목표에서 대상 항목에 관한 주최측 답변을 모두 찾아, 패치가 답변과 일치하는지 충돌하는지 판정하라.
4) 결론을 findings 로: 유지(keep) / 제거(remove_patch) / 수정(modify_rule — 구체적 수정 내용). 패치 안의 여러 하위 규칙 중 일부만 문제면 그 부분만 modify_rule 로.
   바뀐 칸을 직접 읽고(근거 문구) 주최측 기준으로 맞는 칸인지 틀린 칸인지 세어 data_evidence 에 적어라.
unit 필드에는 "{name}" 을 넣어라."""


def verify_prompt(f, unit, lens_text):
    return f"""{COMMON}

아래는 ec262 검수({unit})가 낸 수정 제안이다. 당신의 역할은 반박자다.
{lens_text}

[제안]
- 제목: {f.get('title')}
- 항목: {f.get('item')} / 종류: {f.get('kind')} / 확신: {f.get('confidence')}
- 주최측 근거: {f.get('organizer_evidence')}
- 데이터 근거: {f.get('data_evidence')}
- 수정안: {f.get('proposed_change')}
- 예상 효과: {f.get('expected_effect')}"""


def log(msg):
    line = f"{datetime.datetime.now():%H:%M:%S} {msg}"
    with LOCK:
        print(line, flush=True)
        with io.open(os.path.join(STATE, "_run.log"), "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def safe(label):
    return re.sub(r"[^0-9A-Za-z_#:.-]", "_", label).replace(":", "__").replace("#", "_")


class AllExhausted(Exception):
    pass


def run_agent(prompt, schema, label):
    path = os.path.join(STATE, safe(label) + ".json")
    if os.path.exists(path):
        return json.load(io.open(path, encoding="utf-8"))["result"]
    for acct, cfg in ACCOUNTS:
        if acct in EXHAUSTED:
            continue
        for attempt in range(3):
            env = dict(os.environ)
            if cfg:
                env["CLAUDE_CONFIG_DIR"] = cfg
            else:
                env.pop("CLAUDE_CONFIG_DIR", None)
            cmd = ["claude", "-p", "--safe-mode", "--model", "claude-opus-5-5", "--dangerously-skip-permissions",
                   "--allowedTools", "Bash,Read,Grep,Glob", "--output-format", "json"]
            if schema:
                cmd += ["--json-schema", json.dumps(schema, ensure_ascii=False)]
            t0 = time.time()
            p = None
            try:
                p = subprocess.run(cmd, input=prompt.encode("utf-8"), capture_output=True, timeout=5400, cwd=ROOT, env=env,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                raw = (p.stdout or b"").decode("utf-8", "ignore")
                top = json.loads(raw) if raw.strip().startswith("{") else {}
            except Exception as e:
                top, raw = {}, f"{type(e).__name__}: {e}"
            err = (p.stderr or b"").decode("utf-8", "ignore")[-400:] if p is not None else ""
            msg = str(top.get("result") or "") + " " + raw[-400:] + " " + err
            if top and not top.get("is_error") and (not schema or isinstance(top.get("structured_output"), dict)):
                res = top.get("structured_output") if schema else top.get("result")
                rec = {"label": label, "account": acct, "cost_usd": top.get("total_cost_usd"), "usage": top.get("usage"),
                       "turns": top.get("num_turns"), "sec": round(time.time() - t0), "result": res}
                json.dump(rec, io.open(path, "w", encoding="utf-8"), ensure_ascii=False)
                log(f"끝 {label} [{acct}] ${top.get('total_cost_usd', 0):.2f} {rec['sec']}s")
                return res
            if RX_LIMIT.search(msg):
                with LOCK:
                    EXHAUSTED.add(acct)
                log(f"한도 — {acct} 계정 소진, 다음 계정으로 ({label})")
                break
            log(f"실패 {label} [{acct}] 시도 {attempt + 1}: {msg.strip()[:200]}")
            time.sleep(10)
    if all(a in EXHAUSTED for a, _ in ACCOUNTS):
        raise AllExhausted()
    return None


def load_journal():
    lab, out = {}, {}
    if not os.path.exists(JOURNAL):
        return out
    for l in io.open(JOURNAL, encoding="utf-8"):
        d = json.loads(l)
        if d.get("type") == "started":
            lab[d["key"]] = d.get("label")
        if d.get("type") == "result" and lab.get(d.get("key")) and d.get("result") is not None:
            out[lab[d["key"]]] = d["result"]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--start", default="")
    ap.add_argument("--dry", action="store_true", help="에이전트를 부르지 않고 재사용·실행 계획만")
    a = ap.parse_args()
    os.makedirs(STATE, exist_ok=True)
    if a.start:
        now = datetime.datetime.now()
        t = datetime.datetime.combine(now.date(), datetime.time.fromisoformat(a.start))
        if t < now:
            t += datetime.timedelta(days=1)
        log(f"{a.start} 까지 대기")
        time.sleep((t - now).total_seconds())
    # 워크플로 1차 실행에서 끝난 결과를 상태 파일로 옮긴다(재사용)
    for label, res in load_journal().items():
        p = os.path.join(STATE, safe(label) + ".json")
        if not os.path.exists(p):
            json.dump({"label": label, "account": "workflow", "cost_usd": None, "result": res}, io.open(p, "w", encoding="utf-8"), ensure_ascii=False)
    units = [(n, it, None) for n, it in PATCHES] + list(FAMILIES)
    if a.dry:
        have = lambda lab: os.path.exists(os.path.join(STATE, safe(lab) + ".json"))
        todo_a = [n for n, _, _ in units if not have(f"audit:{n}")]
        n_v_done = n_v_todo = 0
        for n, _, _ in units:
            if not have(f"audit:{n}"):
                continue
            au = json.load(io.open(os.path.join(STATE, safe(f"audit:{n}") + ".json"), encoding="utf-8"))["result"]
            act = [f for f in (au.get("findings") or []) if f.get("kind") in ("remove_patch", "modify_rule", "add_rule")]
            for k in range(len(act)):
                for key, _ in LENSES:
                    if have(f"verify:{n}#{k}:{key}"):
                        n_v_done += 1
                    else:
                        n_v_todo += 1
        print(f"재사용 검수 {len(units) - len(todo_a)} · 남은 검수 {len(todo_a)} {todo_a}")
        print(f"끝난 검수의 반박: 재사용 {n_v_done} · 남음 {n_v_todo} (남은 검수 9개의 반박은 그 결과에 따라 추가)")
        return
    log("시작 — 계정 순서 " + " → ".join(x for x, _ in ACCOUNTS))
    results = {}

    def do_unit(u):
        name, items, threads = u
        audit = run_agent(audit_prompt(name, items, threads), FINDINGS, f"audit:{name}")
        if not audit:
            return name, None, []
        act = [f for f in (audit.get("findings") or []) if f.get("kind") in ("remove_patch", "modify_rule", "add_rule")]
        verified = []
        with cf.ThreadPoolExecutor(3) as ex:
            futs = []
            for k, f in enumerate(act):
                for key, text in LENSES:
                    futs.append((k, key, ex.submit(run_agent, verify_prompt(f, name, text), VERDICT, f"verify:{name}#{k}:{key}")))
            votes = {}
            for k, key, fu in futs:
                v = fu.result()
                if v:
                    votes.setdefault(k, []).append({"lens": key, **v})
        for k, f in enumerate(act):
            vs = votes.get(k, [])
            verified.append({**f, "unit": name, "votes": vs, "survives": sum(1 for v in vs if not v.get("refuted")) >= 2})
        return name, audit, verified

    try:
        with cf.ThreadPoolExecutor(a.workers) as ex:
            for name, audit, verified in ex.map(do_unit, units):
                results[name] = {"unit": name, "audit": audit, "verified": verified}
    except AllExhausted:
        log("두 계정 모두 한도 — 멈춘다. 초기화 후 다시 실행하면 이어서 한다.")
        summarize_cost()
        sys.exit(3)
    done = [results[n] for n, _, _ in units if n in results]
    n_act = sum(len(r["verified"]) for r in done)
    n_surv = sum(1 for r in done for f in r["verified"] if f["survives"])
    log(f"검수 {len(done)}/{len(units)} · 수정 제안 {n_act} · 생존 {n_surv}")
    synth = f"""{COMMON}

당신은 ec262 검수의 종합자다. 아래 JSON 은 패치 16개·답변 준수 8개 항목군의 검수 결과와, 수정 제안마다 3관점(answers·data·risk) 반박 결과다
(survives=true 는 셋 중 둘 이상이 반박하지 못한 것). 이것을 바탕으로 한국어 마크다운 보고서를 써라:
1. ec262 에서 확인된 문제점(살아남은 제안) — 항목·근거(글번호)·수정안·예상 효과, 확신 순
2. 기각된 제안과 기각 이유(어느 관점이 왜 반박했는지)
3. 주최측 답변 준수표 — 항목별 규칙 → ec262 상태(준수/위반/불명)
4. 권고하는 다음 판 ec263 구성: ec262 대비 넣고 뺄 패치·규칙(구체적으로), 모델 입력 변경 여부(GPU 필요 여부 표시), 제출 우선순위
5. 위험과 불확실성(특히 dev 라벨 vs 주최측 답변 충돌, 검증셋으로 못 재는 항목)
보고서 외 설명은 붙이지 마라.

{json.dumps(done, ensure_ascii=False)}"""
    try:
        report = run_agent(synth, None, "synthesize")
    except AllExhausted:
        log("종합 단계에서 두 계정 모두 한도 — 초기화 후 다시 실행하면 종합만 돈다.")
        summarize_cost()
        sys.exit(3)
    io.open(os.path.join(STATE, "report.md"), "w", encoding="utf-8").write(str(report or ""))
    json.dump(done, io.open(os.path.join(STATE, "results.json"), "w", encoding="utf-8"), ensure_ascii=False)
    log("완료 — report.md · results.json")
    summarize_cost()


def summarize_cost():
    import glob, collections
    c = collections.Counter(); n = collections.Counter()
    for p in glob.glob(os.path.join(STATE, "*.json")):
        try:
            d = json.load(io.open(p, encoding="utf-8"))
        except Exception:
            continue
        if isinstance(d, dict) and d.get("cost_usd") is not None:
            c[d.get("account")] += d["cost_usd"]; n[d.get("account")] += 1
    log("계정별 에이전트 수 · API 환산 비용: " + " · ".join(f"{k} {n[k]}개 ${v:.1f}" for k, v in c.items()))


if __name__ == "__main__":
    main()
