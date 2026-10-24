# -*- coding: utf-8 -*-
"""외부 자문 2 — "상위 팀(0.76~0.78)은 무엇을 다르게 했을까" 를 관점 10개로 묻는다(9/26 새벽).

계정은 wf_runner 와 같다: sswind(Opus 5.5) 먼저, 한도에 걸리면 현재 계정. 결과는 scratchpad/advice/top_<관점>.md.
    python scripts/ask_top.py [--workers 10]
"""
import argparse, concurrent.futures as cf, io, os, sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wf_runner as W  # noqa: E402

OUT = W.S + "/advice"
BRIEF = OUT + "/brief_0926.md"
W.STATE = OUT

COMMON = f"""먼저 브리핑 {BRIEF} 를 끝까지 읽어라. 필요하면 저장소의 코드·문서·게시판 답변·베이스라인을 읽고 가벼운 분석을 해도 된다
(파일 수정·생성 금지, GPU 금지, 각 분석 1~3분 이내, 전체 45분 이내). 브리핑 6절(이미 닫은 것)과 겹치는 제안은 하지 마라 — 비슷하면 새 기제를 분명히 적어라.
리더보드 점수로 평가셋 구성을 역산하는 제안은 금지다.

산출(한국어, 1,300단어 이내, 마크다운):
1. **상위 팀이 우리와 다르게 했을 가능성이 큰 것** 2~4개 — 각각 근거(베이스라인·주최측 답변·데이터에서 확인한 사실, 파일·줄·수치)와 확신도.
   확인한 사실과 추측을 구분하라.
2. **남은 제출 3번(9/27·9/28·9/29) 안에 할 수 있는 제안 상위 3개**(0.76 도달 확률 기여 순). 각각: 무엇을 · 왜 먹힐지 · 우리가 안 해 본 점 ·
   LB 없이 검증하는 방법과 소요 시간(GPU 필요 여부·850건 실행 횟수) · 위험 · 예상 LB 효과 범위 · 구현 규모(몇 줄/몇 시간).
3. **0.76 도달 가능성에 대한 당신의 솔직한 판단**(퍼센트)과 그 이유.
모르는 것은 모른다고 적어라."""

LENSES = [
    ("baseline", "공식 베이스라인 분석가", """관점: **대부분 팀의 출발점인 공식 베이스라인**(`data/raw/baseline/script.py`, 게시판 글 원문 `data/raw/baseline/14154`·`14155`)을
끝까지 읽고, 베이스라인에서 0.76~0.78 로 가는 가장 자연스러운 개선 경로를 추정하라. 그리고 우리 파이프라인(`variants/ec268/script.py`)이 베이스라인에서
**버리거나 바꾼 것 중 되살릴 가치가 있는 것**(예: 한 번에 24항목을 묻는 방식, 법령 RAG, 정답 스키마 디코딩, 근거 요구 방식, 프롬프트 문구)을 찾아라."""),
    ("llmcentric", "LLM 판정 중심 설계자", """관점: 우리는 24항목 중 20개를 **코드 결정표**가 판정하고 LLM 은 사실만 뽑는다. 상위 팀은 LLM 이 항목 정의·법령 기준을 보고
**직접 판정**하게 했을 수 있다. 2시간 안에서 LLM 직접 판정을 어느 항목에 어떻게 섞으면(예: 코드 판정과 OR/AND, 불일치 공고만 재질의) 재현율 제약을 풀 수 있는지,
9/25 의 '출력 형식 변경 → 결합 붕괴' 문제를 피하는 **덧셈형** 설계로 제안하라. `variants/ec268/script.py` 의 fact_decide·qual_decide·finalize·group_schema 를 읽어라."""),
    ("selflabel", "자가 라벨링·보정 전문가", """관점: 주최측은 "자가 라벨링까지가 과제"라 했다. 상위 팀은 무라벨 2만 건 일부에 강한 외부 LLM 으로 라벨을 만들어
**항목별 판정 문턱·프롬프트·라우팅을 평가셋과 비슷한 분포에서** 골랐을 가능성이 크다. 우리 라벨러(GPT·Claude)는 v9·v17·v19·v24 에서 주최측보다 과다,
v10·v11 에서 과소다(브리핑 4절). 라벨러를 주최측 관행에 맞춰 보정하는 법, 그 라벨로 무엇을 정해야 하는지(허용: logprob 항목별 임계 417745), 남은 이틀에
가능한 규모를 구체적으로 제안하라. 라벨 파일: `data/interim/valset_labels.json`, 원본 `data/interim/full_label*/`, dev 교정 `scripts/calib_dev.py`."""),
    ("throughput", "vLLM 처리량 엔지니어", """관점: 서버 여유 약 30분, KV 캐시 7만 토큰·동시 8~9건. 상위 팀은 처리량을 더 짜내 **공고당 더 많은 호출이나 추론 채널**을 썼을 수 있다.
vLLM 0.26 에서 가능한 설정(max_num_seqs·max_num_batched_tokens·gpu_memory_utilization·prefix caching·chunked prefill·KV 양자화 fp8 등 — 가중치 양자화 외)과
프롬프트 길이 조정으로 얻을 시간, 그 시간을 **어느 항목의 어떤 추가 판정**에 써야 이득인지 수치로 제안하라. 러너는 `variants/ec268/script.py` 의 VLLMRunner·run()."""),
    ("legal", "공공조달 검토 실무자", """관점: 평가셋은 "dev 와 별도의 다층 검증"을 거친 라벨이다 — 사람이 항목표와 법령으로 붙였을 것이다. 당신이 그 검토자라면 어떤 문형을
위반으로 표시했을지, 우리 코드 규칙(게이트·억제·결정표)이 **체계적으로 다르게** 판정하는 곳을 찾아라. 항목표, 설명회 자막, 게시판 답변, `variants/ec268/script.py`
의 CRITERIA·GATES·finalize·SOLE_SOURCE_EXEMPT·_is_small_local 을 대조하라. 특히 칸 수가 많은 항목(v9·v10·v18·v20·v24·v1·v16·v11)을 우선하라."""),
    ("metric", "Macro F1 전략가", """관점: 0.76 = +0.026 = 24항목 F1 합 +0.62. **어느 항목들에서 그만큼이 나올 수 있는지**를 항목별 예측 수·추정 정밀도/재현율로 분해하라.
평가셋 구성은 LB 로 역산하지 말고 주최측 공개 발언(24항목 모두 양성, dev 와 다른 분포)과 dev·무라벨 풀 측정만 써라. 남은 3번 제출을 **기대 점수가 아니라
0.76 도달 확률** 기준으로 어떻게 써야 하는지(LB 는 최고점만 남는다) 구체적인 배분안을 내라."""),
    ("grandmaster", "경진대회 그랜드마스터", """관점: LLM 판정형·코드 제출형 대회에서 막판 3일에 순위를 크게 올린 팀들이 실제로 한 일. 이 대회 규칙 안에서
0.734 → 0.76 을 노리는 **구체적 행동 계획**(오늘 밤 포드로 무엇을 돌리고, 9/27·28·29 에 무엇을 낼지)을 우리 자원(L40S 포드, 외부 LLM 라벨, 재생기)에 맞춰 짜라.
일반론이 아니라 브리핑의 수치에 근거하라."""),
    ("redteam", "레드팀(설계 비판)", """관점: 우리 설계가 상위 팀보다 **구조적으로 불리한 이유**를 찾아라. 예: 코드 결정표 의존, dev 사례 규칙 누적, 10,000자 초점 문맥,
항목 묶음 방식, 억제 후처리, 라벨러 신뢰 판단. 각 가설마다 자료에서 확인할 수 있는 반대·지지 증거를 직접 찾아 제시하고, 남은 기간에 되돌릴 수 있는 것과 없는 것을 가르라.
좋은 점은 칭찬하지 말고 구멍만 찾아라."""),
    ("prompt", "Gemma 프롬프트 엔지니어", """관점: 같은 모델이라도 프롬프트·스키마·시스템 지시가 항목별 판정률을 크게 바꾼다. 상위 팀이 했을 법한 **프롬프트 수준 변경**
(항목 정의 원문 제시 방식, 법령 조문 발췌, 한국어/영어 지시, 판정 기준 문구 길이, 스키마 필드 순서·enum, '확실할 때만' 류 지시 제거)을 찾아라.
`variants/ec268/script.py` 의 system_prompt·CRITERIA·FACT_QUESTION·QUAL_QUESTION·스키마와 베이스라인 프롬프트(`data/raw/baseline/script.py`)를 비교하라.
출력 형식을 바꾸지 않아 판정 규칙과의 결합을 깨지 않는 변경을 우선하라."""),
    ("evalset", "평가셋 구성 분석가(LB 미사용)", """관점: 주최측 공개 발언(24항목 모두 양성이 있도록 설계, dev 와 다른 분포, 다층 검증)과 dev 의 층 구조(PPS-DEV-033~080 골라 넣은 자연 위반,
131~141 끼워 넣은 문장, 109건 전부 0)·테스트 표본 10건(`data/raw/data/test.jsonl.gz`)만으로 평가셋의 양성이 **어떻게 만들어졌을지** 추정하고, 그 구조에서
우리 파이프라인이 놓칠 만한 유형(예: 끼워 넣은 위반 문장이 초점 문맥 밖에 놓임, 첨부에만 있는 위반)을 dev·무라벨 데이터로 점검하라. **리더보드 점수는 쓰지 마라.**"""),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=10)
    ap.add_argument("--only", default="", help="쉼표로 관점 키 지정")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    lenses = [x for x in LENSES if not a.only or x[0] in a.only.split(",")]
    W.log("상위팀 자문 시작 — 계정 순서 " + " → ".join(x for x, _ in W.ACCOUNTS) + f" · {len(lenses)}명")

    def one(lens):
        key, name, body = lens
        prompt = f"당신의 역할: {name}.\n{body}\n\n{COMMON}"
        try:
            res = W.run_agent(prompt, None, f"top:{key}")
        except W.AllExhausted:
            W.log(f"두 계정 모두 한도 — {key} 못 함")
            return key, None
        if res:
            io.open(os.path.join(OUT, f"top_{key}.md"), "w", encoding="utf-8").write(f"# {name}\n\n{res}\n")
        return key, res

    with cf.ThreadPoolExecutor(a.workers) as ex:
        for key, res in ex.map(one, lenses):
            W.log(f"{key}: {'완료' if res else '결과 없음'}")
    W.summarize_cost()
    W.log("상위팀 자문 끝")


if __name__ == "__main__":
    main()
