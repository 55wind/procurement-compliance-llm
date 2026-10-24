# -*- coding: utf-8 -*-
"""제출 zip 규칙 감사. 모든 판정을 파일로 쓴다 (콘솔 cp949 회피)."""
import io, os, re, sys, ast, csv, json, gzip, zipfile
ROOT = r"D:\ORCA\Market_Model"
import argparse
_ap = argparse.ArgumentParser(description="제출 zip 규칙 감사")
_ap.add_argument("zip", nargs="?", default=os.path.join(ROOT, "submit_fast.zip"))
_ap.add_argument("--sub", default=None, help="제출 계약을 검사할 목 실행 산출물 submission.csv")
_ap.add_argument("--out", default=None, help="판정 결과를 쓸 파일 (기본 = <zip>.audit.txt)")
_a = _ap.parse_args()
ZIP = _a.zip
OUT = _a.out or (os.path.splitext(ZIP)[0] + ".audit.txt")
z = zipfile.ZipFile(ZIP)
names = z.namelist()
src = z.read("script.py").decode("utf-8")
tree = ast.parse(src)
R = []
def chk(name, ok, note=""):
    R.append((("PASS" if ok else "FAIL"), name, note))

# 1 구조
chk("script.py가 zip 최상위", "script.py" in names, ", ".join(names))
# 2 실행 가드
guard = any(isinstance(n, ast.If) and ast.unparse(n.test) == "__name__ == '__main__'" for n in tree.body)
chk("실행 코드가 __main__ 가드 아래", guard)
toplevel_llm = [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.If))
                and "LLM(" in ast.unparse(n)]
chk("모듈 최상위에 LLM(...) 없음", not toplevel_llm, str(toplevel_llm)[:80])
# 3 고정 모델
models = set(re.findall(r'["\']([\w\-./]*(?:gemma|llama|qwen|mistral|gpt|claude|bge|e5)[\w\-./]*)["\']', src, re.I))
# 고정 모델의 배포 경로. 주최측 베이스라인(data/raw/baseline/script.py:37)과 같은 줄이고
# PPS_MODEL_DIR가 우선한다.
FIXED = {"/opt/models/gemma-4-26B-A4B-it", "gemma-4-26B-A4B-it", "google/gemma-4-26B-A4B-it",
         "gemma4"}   # vLLM reasoning parser 이름 — 고정 모델의 추론 채널 파서이지 다른 모델이 아니다
chk("고정 모델 외 모델명 없음", not (models - FIXED), str(sorted(models - FIXED)))
chk("고정 모델 폴백이 베이스라인과 동일",
    'os.environ.get("PPS_MODEL_DIR", "/opt/models/gemma-4-26B-A4B-it")' in src)
# 4 학습 가중치 / 파인튜닝
bad = [w for w in ("LoraConfig", "peft", "get_peft", "torch.load", "state_dict", "sklearn",
                   "xgboost", "lightgbm", "SentenceTransformer", "AutoModelForSequence",
                   "joblib", "pickle.load", ".fit(", ".train(") if w in src]
chk("학습 가중치·파인튜닝 흔적 없음", not bad, str(bad))
# 5 외부 호출
mods = set()
for n in ast.walk(tree):
    if isinstance(n, ast.Import): mods |= {a.name.split(".")[0] for a in n.names}
    elif isinstance(n, ast.ImportFrom) and n.module: mods.add(n.module.split(".")[0])
net = mods & {"requests", "urllib", "urllib3", "httpx", "aiohttp", "socket", "http",
              "openai", "anthropic", "google", "boto3", "ftplib", "telnetlib", "smtplib"}
chk("네트워크·외부 API 모듈 import 없음", not net, str(sorted(net)))
chk("URL 리터럴 없음", not re.findall(r'["\']https?://', src),
    str(re.findall(r'["\']https?://[^"\']{0,50}', src))[:100])
# 6 경로
qc = chr(34); esc = chr(92)
abs_lit = [s for s in re.findall(r'["\']([^"\'\n]{3,120})["\']', src)
           if re.match(r'^[A-Za-z]:[/' + esc + esc + ']', s) or s.startswith("/mnt/") or s.startswith("/home/")]
chk("절대 경로 하드코딩 없음", not abs_lit, str(abs_lit)[:120])
envs = set(re.findall(r'environ(?:\.get)?\(?\[?["\'](\w+)["\']', src))
chk("경로는 PPS_* 환경변수로만", envs <= {"PPS_DATA_DIR","PPS_OUTPUT_DIR","PPS_MODEL_DIR","PPS_EMBED_DIR",
                                          "PPS_TIME_LIMIT","PPS_QUANT"}, str(sorted(envs)))
# 7 샘플 간 결합
chk("판정이 공고 단위로 독립 (judgments가 id 키)", "judgments[rid]" in src or "judgments[rec" in src)
# 8 ABLATE
ab = [n for n in tree.body if isinstance(n, ast.Assign) and
      any(getattr(t, "id", "") == "ABLATE" for t in n.targets)]
chk("ABLATE 비어 있음", (not ab) or ast.literal_eval(ab[0].value) in ([], (), set(), None),
    ast.unparse(ab[0]) if ab else "없음")
# 9 dev 라벨 근거 문구가 코드에 박혀 있지 않은가
lab = os.path.join(ROOT, "data", "raw", "dev_labels.csv")
quotes = []
for row in csv.DictReader(io.open(lab, encoding="utf-8-sig")):
    for i in range(1, 25):
        q = (row.get(f"e{i}") or "").strip()
        if len(q) >= 20: quotes.append(q)
# few-shot을 쓰면 dev 근거 문구가 코드에 들어온다. 규칙상 허용이지만(허용 조항
# "대회 제공 데이터 자유 활용" + "자가 라벨링 전면 허용"; 금지 조항은 추론 시점의
# 샘플 간 결합이다) **EXAMPLES 블록 밖에는 새어 나오면 안 된다** — 다른 곳에 박히면
# 재현 경로를 벗어나고 규칙 설명도 불가능해진다.
ex_node = [n for n in tree.body if isinstance(n, ast.AnnAssign) and
           getattr(n.target, "id", "") == "EXAMPLES"] +           [n for n in tree.body if isinstance(n, ast.Assign) and
           any(getattr(t, "id", "") == "EXAMPLES" for t in n.targets)]
# ast.unparse는 원본과 다르게 재렌더링하므로 문자열 치환으로는 정확히 못 잘라낸다.
# 노드의 줄 범위로 원본에서 그대로 도려낸다.
_lines = src.splitlines(True)
if ex_node:
    _a0, _b0 = ex_node[0].lineno - 1, ex_node[0].end_lineno
    ex_src = "".join(_lines[_a0:_b0])
    rest = "".join(_lines[:_a0] + _lines[_b0:])
else:
    ex_src, rest = "", src
leak = [q for q in quotes if q[:40] in rest]
if ex_node:
    inside = [q for q in quotes if q[:40] in ex_src]
    chk(f"dev 근거 문구가 EXAMPLES 블록 밖에 없음 (안: {len(inside)}개)", not leak, str(leak[:1])[:80])
    chk("예시 추출 코드가 저장소에 있음 (2차 재현 대상)",
        os.path.exists(os.path.join(ROOT, "scripts", "build_examples.py")))
else:
    chk(f"dev 근거 문구({len(quotes)}개) 코드에 없음", not leak, str(leak[:1])[:80])
# 10 제출 계약 (목 실행 산출물)
sub = _a.sub or ""
if os.path.exists(sub):
    raw = io.open(sub, "rb").read()
    rows = list(csv.reader(io.open(sub, encoding="utf-8")))
    hdr = ["id"] + [f"v{i}" for i in range(1,25)] + [f"e{i}" for i in range(1,25)]
    chk("헤더 49열·순서 일치", rows[0] == hdr, str(rows[0][:3]))
    chk("UTF-8 BOM 없음", raw[:3] != b"\xef\xbb\xbf")
    vals = {r[i] for r in rows[1:] for i in range(1,25)}
    chk("v열이 0/1 정수 문자열만", vals <= {"0","1"}, str(sorted(vals))[:60])
    ids = [r[0] for r in rows[1:]]
    devids = [json.loads(l)["id"] for l in gzip.open(os.path.join(ROOT,"data","raw","dev.jsonl.gz"),"rt",encoding="utf-8")]
    chk("id가 입력과 동일·순서 유지", ids == devids)
    absent = {10,11,16,18,20}
    chk("부재탐지형 e열 항상 빈칸", all(not r[24+i] for r in rows[1:] for i in absent))
else:
    chk("제출 계약 검증 (목 실행 산출물)", False, "submission.csv 없음")
# 11 예산 상수
chk("근거문구 스키마 상한 <= 500 (제출 규격)", '"maxLength": 400' in src)
chk("중간 저장 존재", "flush_csv" in src and "FLUSH_EVERY" in src)
chk("축소 사다리가 접미·디코드를 직접 줄임", "set_level" in src and "THINK_MAX" in src)

with io.open(OUT, "w", encoding="utf-8") as f:
    nf = sum(1 for s,_,_ in R if s == "FAIL")
    f.write(f"감사 대상: {ZIP}\n항목 {len(R)}개 · FAIL {nf}\n\n")
    for s, name, note in R:
        f.write(f"[{s}] {name}" + (f"   -- {note}" if note and s == "FAIL" else "") + "\n")
print("written", OUT)
