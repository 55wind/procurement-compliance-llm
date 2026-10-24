# -*- coding: utf-8 -*-
"""외부 LLM(OpenAI 호환 API, 예: GPT-6-SOL)으로 자연 공고에 **24개 항목 라벨을 전부** 붙인다 — 자연 공고 검증셋 제작.

대회 규칙(라벨 생성 단계 외부 LLM 허용): 입력은 대회 제공 자료(공고 원문·메타·항목표·주최측 답변·법령)만이며, 웹 검색·외부 문서
결합 기능은 켜지 않는다. 이 파일이 생성 코드·프롬프트의 기록이고, 실행 로그(`_run.log`)에 모델명·시각을 남긴다.
라벨은 제출 코드에 들어가지 않고 **변형 비교·규칙 결함 탐색**에만 쓴다(정답이 아니므로 절대값이 아니라 상대 비교).

    python scripts/label_llm_full.py --backend codex --groups G1 --limit 1     # codex CLI(ChatGPT 구독) 시험 1건
    python scripts/label_llm_full.py --backend claude --groups G5 --limit 1    # Claude Opus 5.5(별도 계정 설정 폴더 ~/.claude-sswind)
    set LLM_BASE_URL=https://.../v1        (--backend api 일 때. OpenAI 호환, 끝에 /v1 까지)
    set LLM_API_KEY=...
    set LLM_MODEL=gpt-6-sol
    python scripts/label_llm_full.py --groups G1,G2,G3,G4,G5,G6,G7,G8 --workers 4
    python scripts/label_llm_full.py --dry --groups G1        # API 호출 없이 프롬프트만 확인

입력: data/interim/full_label/G<n>/<id>.txt (메타 + 전체 문서). 출력: data/interim/full_label/out_G<n>.jsonl
(공고당 한 줄, scripts/score_full_label.py 가 읽는 형식). 이미 쓴 id 는 건너뛴다(재개 가능).
"""
import shutil
import threading
import argparse, concurrent.futures as cf, datetime, glob, io, json, os, re, subprocess, sys, tempfile, time
try:
    import requests
except Exception:          # codex 경로만 쓸 때는 필요 없다
    requests = None

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(ROOT, "data", "interim", "full_label")
ITEMS = [f"v{i}" for i in range(1, 25)]
ABSENCE = {"v10", "v11", "v16", "v18", "v20"}
MAX_CHARS = 60000     # 공고 본문 상한(문자). 그 이상은 앞부분 우선(공고문 → 첨부 순으로 이미 정렬돼 있다)


def item_table() -> str:
    t = json.load(io.open(os.path.join(ROOT, "data", "raw", "data", "항목표.json"), encoding="utf-8"))
    lines = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, dict) and "항목명" in v:
                    lines.append(f"- {k} {v['항목명']} | 부재탐지={v.get('부재탐지')} | 국가: {v.get('국가계약법','')} | 지방: {v.get('지방계약법','')}"
                                 + (f" | 비고: {v['비고']}" if v.get("비고") else ""))
                else:
                    walk(v)
        elif isinstance(o, list):
            for x in o:
                walk(x)
    walk(t)
    return "\n".join(lines)


RULES = """[판정 원칙 — 주최측 항목표·공식 답변·설명회 기준]
- 항목표 정의 그대로 판정한다. 근거 없이 추정하지 않는다. 확신이 없으면 0.
- 금액 구간은 메타 입찰추정가격(없으면 배정예산금액) 기준. 고시금액 = 2.3억(국가계약법). 1억 미만 / 1억~고시금액 미만 / 고시금액 이상.
- v1 참가자격 특정기관 제한: 기관 명칭·종류 지정에 한정되지 않는다. 법령상 근거 없이 특정 시설을 두었거나 일정 규모 이상의 인력·시설을
  보유한 자만 참가하게 한 경우도 v1. 다만 계약방식(국가 시행령 제21조·지방 시행령 제20조)이 허용하는 제한과 과업상 필요성·관련성이
  확인되는 요건은 v1 이 아니다. 소액수의 견적에서 과업에 필요한 장비 보유 제한은 허용.
- v2 고시금액 미만 실적제한 / v3 실적 요구 금액이 사업예산(기초금액·추정가격)의 1배 이상 / v4 고시금액 이상에서 특정기관 발주 실적만 인정
  (민간·다른 기관 실적 불인정). 제출서류 목록·평가자료의 실적증명서는 참가자격 제한이 아니다(참가자격 조항으로 요구해야 제한).
- v5 고시금액 이상 지역제한(국가 2.3억, 광역 3.5억, 기초·교육청·학교·지방공기업 5억 초과에서 지역제한) / v6 고시금액 미만에서 시·군·구
  단위 지역제한 / v7 지역제한을 인접 시·도로 확대 / v8 실적제한과 지역제한 중복. v6·v7·v8 의 예외는 **지방계약 소액수의견적**뿐이다.
- v9 과업지시서·규격서·시방서에 특정 제조사·모델명 명시(성분·상표로 품목이 정해지는 약품·소모품, 기존 장비 유지보수·라이선스, 여러 제조사
  나열, '동등 이상' 문구만으로는 판단하지 않는다).
- v10 중기간 경쟁제품 입찰인데 직접생산확인 요건 없음 / v11 경쟁제품 입찰인데 중소기업자 제한 없음 / v12 경쟁제품이 아닌데 직접생산확인
  요구 / v13 경쟁제품인데 소기업·소상공인으로 제한(중소기업자 간 경쟁이어야 함). 경쟁제품 여부는 첨부 고시 목록(세부품명) 기준.
- v14 고시금액 이상에 중소기업 제한 / v15 1억~고시금액 미만에 소기업·소상공인 제한 / v16 1억~고시금액 미만인데 중소기업 제한 없음 /
  v17 1억 미만에 중소기업 제한(소기업·소상공인이어야) / v18 1억 미만인데 소기업·소상공인 제한 없음. 판로지원 예외를 **공고에 명시**한 경우
  제한이 없어도 위반이 아니다(용역 성격만으로 예외를 추정하지 말 것). 비경쟁(수의계약) 용역도 포함한다.
- v19 물품공급·기술지원 확약서를 입찰 단계(입찰 전·입찰 시·입찰서 제출 마감 전까지 보유/제출)에 요구. '제출 가능한 업체'는 아님.
- v20 소프트웨어사업인데 사업금액 구간별 대기업 참여제한(SW진흥법 제48조·중소 SW사업자 지침 별표1) 기재 없음. SW사업이 아니면 0.
- v21 공동수급 최소지분율을 기준(국가 공동이행 10%·주계약자 5%, 지방 5%) 미만으로 요구하거나 구성원 수 상한 5인 초과.
- v22 협상에 의한 계약에서 현장(사업)설명회 참석을 입찰참가자격으로 제한 / v23 협상+지방계약법에서 제안요청서 설명회를 제안서 마감
  전 기준일(10억 이상 40일·1억~10억 20일·1억 미만 10일) 안에 열거나 설명회 7일 전에 공고하지 않음.
- v24 공고서와 나라장터 입력값(메타) 상이: 예산·계약방법·지역제한·업종 네 축에서 공고문 내용과 메타가 다르면 1.
- 부재탐지형(v10·v11·v16·v18·v20)은 전제(경쟁제품·금액 구간·SW사업)가 성립할 때만, 공고 전체(첨부 포함)에 요구 문장이 없을 때 1.
  입찰방법 표시·제출서류 목록·제재 안내는 참가자격 요구가 아니다.
"""


def compet_names() -> str:
    """중기부고시 중소기업자간 경쟁제품 세부품명 목록(대회 배포 자료) — v10~v13 판정의 전제."""
    import csv, glob
    p = glob.glob(os.path.join(ROOT, "data", "raw", "data", "법령패키지", "중기부고시", "*.csv"))[0]
    rows = list(csv.DictReader(io.open(p, encoding="utf-8-sig")))
    return ", ".join(sorted({(r.get("세부품명") or "").strip() for r in rows} - {""}))


def build_messages(text: str):
    system = ("당신은 대한민국 공공조달 입찰공고의 법령 위반 여부를 판정하는 심사관이다. 아래 24개 항목표와 판정 원칙에 따라 "
              "공고 하나를 읽고 항목별로 위반(1)/비위반(0)을 판정한다. 출력은 JSON 하나만.\n\n[항목표]\n" + item_table() + "\n\n" + RULES +
              "\n[중소기업자간 경쟁제품 세부품명(중기부 고시) — v10~v13 의 '경쟁제품' 판단은 이 목록 기준]\n" + compet_names() + "\n"
              "\n[출력 형식] {\"labels\":{\"v1\":0,...,\"v24\":0},\"evidence\":{\"v2\":\"원문 부분문자열\"},\"conf\":{\"v2\":\"high|mid|low\"},"
              "\"note\":\"한 줄\"} — labels 는 24개 키 전부, evidence 는 위반 항목에만 **원문을 글자 그대로** 복사(부재탐지형은 빈 값).")
    user = "다음 공고를 판정하라.\n\n" + text[:MAX_CHARS]
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def call(messages, model, base, key, timeout=180):
    r = requests.post(f"{base.rstrip('/')}/chat/completions", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                      json={"model": model, "messages": messages, "temperature": 0, "response_format": {"type": "json_object"}}, timeout=timeout)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def parse(txt: str):
    s = txt.strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    d = json.loads(s)
    L = d.get("labels") or {}
    labels = {v: int(L.get(v, 0) or 0) for v in ITEMS}
    ev = {v: str((d.get("evidence") or {}).get(v) or "") for v in ITEMS if labels[v] == 1 and v not in ABSENCE}
    return {"labels": labels, "evidence": ev, "conf": d.get("conf") or {}, "note": str(d.get("note") or "")[:200]}


BOUNDARY = ("IMPORTANT: Do NOT read or execute any files. Do not run shell commands. Do not browse the web. "
            "Answer only from the notice text included below." + chr(10) + chr(10))


def codex_schema() -> dict:
    cell = {"type": "object", "additionalProperties": False, "required": ["위반", "근거", "확신"],
            "properties": {"위반": {"type": "integer", "enum": [0, 1]},
                           "근거": {"type": ["string", "null"], "maxLength": 500},
                           "확신": {"type": "string", "enum": ["high", "mid", "low"]}}}
    return {"type": "object", "additionalProperties": False, "required": ITEMS + ["note"],
            "properties": {**{v: cell for v in ITEMS}, "note": {"type": "string", "maxLength": 200}}}


def call_codex(messages, model, effort, timeout=900):
    """codex CLI(ChatGPT 구독) — 격리: read-only 샌드박스 · 빈 작업 폴더 · --ephemeral · 웹 검색 끔."""
    nl2 = chr(10) + chr(10)
    prompt = (BOUNDARY + messages[0]["content"] + nl2 + messages[1]["content"] + nl2
              + "위 공고에 대해 v1~v24 판정 JSON 을 낸다(항목별 위반·근거·확신, note 한 줄).")
    with tempfile.TemporaryDirectory() as work:
        sp = os.path.join(work, "schema.json"); last = os.path.join(work, "last.json")
        io.open(sp, "w", encoding="utf-8").write(json.dumps(codex_schema(), ensure_ascii=False))
        cmd = ["codex", "exec", "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only",
               "-C", work, "-m", model, "-c", f'model_reasoning_effort="{effort}"',
               "-c", "tools.web_search=false", "--output-schema", sp, "-o", last, "-"]
        p = subprocess.run(cmd, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout, shell=(os.name == "nt"))
        if not os.path.exists(last):
            err = (p.stderr or b"").decode("utf-8", "ignore") + (p.stdout or b"").decode("utf-8", "ignore")
            if re.search(r"usage limit|session limit|hit your", err, re.I):
                STOP["hit"] = True
            raise RuntimeError(f"codex rc={p.returncode} {err[-300:]}")
        obj = json.loads(io.open(last, encoding="utf-8").read())
    return json.dumps({"labels": {v: obj[v]["위반"] for v in ITEMS},
                       "evidence": {v: obj[v]["근거"] for v in ITEMS if obj[v]["위반"] == 1 and obj[v]["근거"]},
                       "conf": {v: obj[v]["확신"] for v in ITEMS if obj[v]["위반"] == 1},
                       "note": obj.get("note", "")}, ensure_ascii=False)


def call_claude(messages, model, config_dir, timeout=900):
    """Claude Code CLI 헤드리스(-p) — 별도 설정 폴더(CLAUDE_CONFIG_DIR)에 로그인한 계정으로 돈다.
    격리: --safe-mode(CLAUDE.md·훅·스킬·MCP 끔) · --tools ""(도구 전부 끔) · 세션 저장 안 함 · 빈 작업 폴더."""
    nl2 = chr(10) + chr(10)
    prompt = (messages[1]["content"] + nl2 + "위 공고에 대해 v1~v24 판정 JSON 을 낸다(항목별 위반·근거·확신, note 한 줄).")
    env = dict(os.environ)
    env["CLAUDE_CONFIG_DIR"] = config_dir
    with tempfile.TemporaryDirectory() as work:
        # 시스템 프롬프트(약 1.1만 자)는 파일로 넘기고 cmd.exe 를 거치지 않는다 — cmd 명령줄 상한 8,191자에 걸려 rc=1 로 죽었다.
        spf = os.path.join(work, "system.txt")
        io.open(spf, "w", encoding="utf-8").write(messages[0]["content"])
        exe = shutil.which("claude") or "claude"
        cmd = [exe, "-p", "--safe-mode", "--tools", "", "--no-session-persistence", "--model", model,
               "--output-format", "json", "--json-schema", json.dumps(codex_schema(), ensure_ascii=False),
               "--system-prompt-file", spf]
        p = subprocess.run(cmd, input=prompt.encode("utf-8"), capture_output=True, timeout=timeout, cwd=work, env=env,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    raw = (p.stdout or b"").decode("utf-8", "ignore")
    try:
        top = json.loads(raw)
    except Exception:
        raise RuntimeError(f"claude rc={p.returncode} {raw[-200:]} {(p.stderr or b'').decode('utf-8', 'ignore')[-200:]}")
    if top.get("is_error"):
        msg = str(top.get("result"))
        if re.search(r"usage limit|session limit|hit your|limit reached|rate limit|credit|quota", msg, re.I):
            STOP["hit"] = True
        raise RuntimeError(f"claude error: {msg[:200]}")
    obj = top.get("structured_output")
    if not isinstance(obj, dict):
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(top.get("result") or "").strip())
        obj = json.loads(txt)
    return json.dumps({"labels": {v: obj[v]["위반"] for v in ITEMS},
                       "evidence": {v: obj[v]["근거"] for v in ITEMS if obj[v]["위반"] == 1 and obj[v]["근거"]},
                       "conf": {v: obj[v]["확신"] for v in ITEMS if obj[v]["위반"] == 1},
                       "note": "CLAUDE " + str(obj.get("note", ""))}, ensure_ascii=False)


VERTEX = {"project": os.environ.get("VERTEX_PROJECT", ""), "location": "global", "thinking": "high"}
_VTOK = {"tok": "", "t": 0.0}
_VLOCK = threading.Lock()


def _vertex_token() -> str:
    """gcloud 액세스 토큰(1시간 유효) — 40분마다 새로 받는다."""
    with _VLOCK:
        if not _VTOK["tok"] or time.time() - _VTOK["t"] > 2400:
            p = subprocess.run(["gcloud.cmd" if os.name == "nt" else "gcloud", "auth", "application-default", "print-access-token"],
                               capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _VTOK["tok"], _VTOK["t"] = p.stdout.strip(), time.time()
        return _VTOK["tok"]


def vertex_schema() -> dict:
    """Vertex responseSchema(OpenAPI 부분집합) — codex_schema 와 같은 구조."""
    cell = {"type": "OBJECT", "required": ["위반", "근거", "확신"],
            "properties": {"위반": {"type": "INTEGER", "description": "1=위반, 0=비위반"},
                           "근거": {"type": "STRING", "nullable": True, "description": "위반이면 원문 부분문자열(500자 이하)"},
                           "확신": {"type": "STRING", "enum": ["high", "mid", "low"]}}}
    return {"type": "OBJECT", "required": ITEMS + ["note"], "propertyOrdering": ITEMS + ["note"],
            "properties": {**{v: cell for v in ITEMS}, "note": {"type": "STRING"}}}


def call_vertex(messages, model, timeout=600):
    """Vertex AI Gemini — 도구(검색 grounding) 없이 generateContent. 사용 토큰은 BASE/_usage.jsonl 에 남긴다."""
    import urllib.request, urllib.error
    url = (f"https://aiplatform.googleapis.com/v1/projects/{VERTEX['project']}/locations/{VERTEX['location']}"
           f"/publishers/google/models/{model}:generateContent")
    nl2 = chr(10) + chr(10)
    body = {"systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
            "contents": [{"role": "user", "parts": [{"text": messages[1]["content"] + nl2
                                                      + "위 공고에 대해 v1~v24 판정 JSON 을 낸다(항목별 위반·근거·확신, note 한 줄)."}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": vertex_schema(),
                                 "thinkingConfig": {"thinkingLevel": VERTEX["thinking"]}, "maxOutputTokens": 32768}}
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    for k in range(7):
        req = urllib.request.Request(url, data=data, headers={"Authorization": "Bearer " + _vertex_token(),
                                                              "Content-Type": "application/json"})
        try:
            resp = json.load(urllib.request.urlopen(req, timeout=timeout))
            break
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "ignore")[:300]
            if e.code in (429, 500, 503) and k < 6:
                time.sleep(min(90, 5 * 2 ** k))
                continue
            if e.code == 429 and re.search(r"billing|credit|quota exceeded for .*per day", msg, re.I):
                STOP["hit"] = True
            raise RuntimeError(f"vertex {e.code} {msg}")
    um = resp.get("usageMetadata") or {}
    with _VLOCK:
        with io.open(os.path.join(BASE, "_usage.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": time.time(), "model": model, **{k2: um.get(k2) for k2 in
                     ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount", "cachedContentTokenCount", "totalTokenCount")}}) + chr(10))
    parts = ((resp.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    txt = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    obj = json.loads(txt)
    return json.dumps({"labels": {v: int(obj[v]["위반"]) for v in ITEMS},
                       "evidence": {v: obj[v].get("근거") for v in ITEMS if int(obj[v]["위반"]) == 1 and obj[v].get("근거")},
                       "conf": {v: obj[v].get("확신") for v in ITEMS if int(obj[v]["위반"]) == 1},
                       "note": "GEMINI " + str(obj.get("note", ""))}, ensure_ascii=False)


BACKEND = {"name": "api", "effort": "medium", "claude_config": ""}
STOP = {"hit": False}      # 사용 한도에 걸리면 남은 건을 호출하지 않고 멈춘다(ERROR 줄은 다음 실행에서 다시 한다)
CAP = {"max": 0, "n": 0}   # --max-calls: 이 실행에서 부를 최대 건수(공유 계정 한도를 남겨 두려고)


def label_one(path, model, base, key, dry):
    text = io.open(path, encoding="utf-8").read()
    nid = os.path.basename(path)[:-4]
    msgs = build_messages(text)
    if dry:
        return nid, {"labels": {v: 0 for v in ITEMS}, "evidence": {}, "conf": {}, "note": "DRY"}, msgs
    with _VLOCK:
        if CAP["max"] and CAP["n"] >= CAP["max"]:
            STOP["hit"] = True
            return nid, {"labels": {v: 0 for v in ITEMS}, "evidence": {}, "conf": {}, "note": "ERROR cap reached"}, msgs
        CAP["n"] += 1
    for k in range(4):
        if STOP["hit"]:
            return nid, {"labels": {v: 0 for v in ITEMS}, "evidence": {}, "conf": {}, "note": "ERROR usage limit"}, msgs
        try:
            if BACKEND["name"] == "codex":
                txt = call_codex(msgs, model, BACKEND["effort"])
            elif BACKEND["name"] == "claude":
                txt = call_claude(msgs, model, BACKEND["claude_config"])
            elif BACKEND["name"] == "vertex":
                txt = call_vertex(msgs, model)
            else:
                txt = call(msgs, model, base, key)
            out = parse(txt)
            body = text.split("\n", 2)[2] if text.count("\n") >= 2 else text
            for v, e in list(out["evidence"].items()):
                if e and e not in body:
                    out.setdefault("conf", {})[v] = "low"
                    out["note"] += f" [{v} 근거 원문 불일치]"
            return nid, out, msgs
        except Exception as e:
            time.sleep(3 * (k + 1))
            err = e
    return nid, {"labels": {v: 0 for v in ITEMS}, "evidence": {}, "conf": {}, "note": f"ERROR {type(err).__name__}: {str(err)[:120]}"}, msgs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", default=",".join(f"G{i}" for i in range(1, 9)))
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--backend", default="codex", choices=["codex", "claude", "api", "vertex"], help="codex = codex CLI(ChatGPT 구독), claude = Claude Code CLI(-p), api = OpenAI 호환 HTTP")
    ap.add_argument("--claude-config", default=os.path.join(os.path.expanduser("~"), ".claude-sswind"),
                    help="claude 백엔드의 CLAUDE_CONFIG_DIR(그 폴더에 로그인한 계정으로 돈다)")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--limit", type=int, default=0, help="묶음당 최대 건수(시험용)")
    ap.add_argument("--max-calls", type=int, default=0, help="이 실행에서 부를 최대 건수(0=무제한)")
    ap.add_argument("--base", default="", help="입출력 폴더(기본 data/interim/full_label)")
    a = ap.parse_args()
    BACKEND["name"], BACKEND["effort"], BACKEND["claude_config"] = a.backend, a.effort, a.claude_config
    CAP["max"] = a.max_calls
    global BASE
    if a.base:
        BASE = os.path.join(ROOT, a.base) if not os.path.isabs(a.base) else a.base
    base, key, model = os.environ.get("LLM_BASE_URL", ""), os.environ.get("LLM_API_KEY", ""), os.environ.get("LLM_MODEL", "gpt-6-sol")
    if a.backend == "claude" and model.startswith("gpt"):
        model = "claude-opus-5-5"
    if a.backend == "vertex":
        model = os.environ.get("VERTEX_MODEL", "gemini-3.1-pro-preview")
        VERTEX["thinking"] = os.environ.get("VERTEX_THINKING", "high")
    if not a.dry and a.backend == "api" and not (base and key):
        sys.exit("LLM_BASE_URL / LLM_API_KEY 환경변수를 설정할 것")
    log = io.open(os.path.join(BASE, "_run.log"), "a", encoding="utf-8")
    log.write(f"{datetime.datetime.now().isoformat()} backend={a.backend} model={model} effort={a.effort} base={base} groups={a.groups} dry={a.dry}\n")
    for g in a.groups.split(","):
        files = sorted(glob.glob(os.path.join(BASE, g, "PPS-*.txt")))
        outp = os.path.join(BASE, f"out_{g}.jsonl")
        done = set()
        if os.path.exists(outp):
            for l in io.open(outp, encoding="utf-8"):
                try:
                    d = json.loads(l)
                    if not str(d.get("note", "")).startswith("ERROR"):
                        done.add(d["id"])
                except Exception:
                    pass
        todo = [f for f in files if os.path.basename(f)[:-4] not in done]
        if a.limit:
            todo = todo[:a.limit]
        print(f"{g}: {len(files)}건 중 {len(todo)}건 진행", flush=True)
        if a.dry and todo:
            nid, out, msgs = label_one(todo[0], model, base, key, True)
            print(f"--- 시스템 프롬프트 {len(msgs[0]['content']):,}자 / 사용자 프롬프트 {len(msgs[1]['content']):,}자 (예: {nid})")
            print(msgs[0]["content"][:1500] + "\n...")
            continue
        with io.open(outp, "a", encoding="utf-8") as fh, cf.ThreadPoolExecutor(a.workers) as ex:
            for nid, out, _ in ex.map(lambda f: label_one(f, model, base, key, False), todo):
                fh.write(json.dumps({"id": nid, **out}, ensure_ascii=False) + "\n"); fh.flush()
                n1 = sum(out["labels"].values())
                print(f"  {nid} 위반 {n1}개 {[v for v in ITEMS if out['labels'][v]]} {out['note'][:60]}", flush=True)
        if STOP["hit"]:
            print("사용 한도 도달 — 중단(다음 실행에서 이어서 한다)", flush=True)
            break
    log.close()


if __name__ == "__main__":
    main()
