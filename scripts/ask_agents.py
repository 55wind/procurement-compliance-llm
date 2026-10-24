# -*- coding: utf-8 -*-
"""외부 자문 — 같은 브리핑을 서로 다른 관점의 새 에이전트 5명에게 주고 해결책을 따로 받는다(9/25 밤).

계정은 wf_runner 와 같다: sswind(Opus 5.5) 먼저, 한도에 걸리면 현재 계정. 결과는 scratchpad/advice/<관점>.json(.md).
    python scripts/ask_agents.py [--workers 5]
"""
import argparse, concurrent.futures as cf, io, json, os, sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wf_runner as W  # noqa: E402

OUT = W.S + "/advice"
BRIEF = OUT + "/brief.md"
W.STATE = OUT

COMMON = f"""먼저 브리핑 {BRIEF} 를 끝까지 읽어라. 필요하면 저장소의 코드·문서·게시판 답변을 읽고 가벼운 분석을 해도 된다(파일 수정 금지, GPU 금지,
각 분석 1~3분 이내, 전체 40분 이내). 브리핑 4절(이미 닫은 것)과 겹치는 제안은 하지 마라 — 비슷하면 새 기제를 분명히 적어라.

산출(한국어, 1,200단어 이내, 마크다운):
1. **우리가 놓친 정보·관점** — 브리핑이나 자료에서 당신이 보기에 우리가 간과한 사실(근거 파일·줄·수치와 함께).
2. **제안 상위 5개**(기대 효과 × 3일 안 실현 가능성 순). 각각: 무엇을 · 왜 이 대회에서 먹힐지(근거) · 우리가 안 해 본 점 ·
   검증 방법과 소요 시간(GPU 필요 여부) · 위험 · 예상 LB 효과(범위).
3. **하지 말아야 할 것** 1~3개(있다면).
모르는 것은 모른다고 적어라. 추측과 확인한 사실을 구분하라."""

LENSES = [
    ("throughput", "추론·처리량 엔지니어", """당신은 vLLM·MoE 모델 서빙 전문가다. 관점: 같은 고정 모델·L40S 1장·2시간 안에서 **추론 채널(thinking)이나 추가 호출을
쓸 시간 여유를 만드는 법**과 그것을 **어느 항목에 써야 이득인지**. 브리핑 3절의 KV 캐시 7만 토큰·동시 8~9건 병목, 공고당 3.4호출·92분을 출발점으로,
구체적인 vLLM 설정(버전 0.26)·스케줄링·프롬프트 길이·선택적 추론 설계를 수치로 제안하라. 규칙 위반(다른 모델로 판정 등)이 되는 기법은 빼라.
스크립트의 러너·청크 구조는 `variants/ec265/script.py` 의 VLLMRunner·run_chunk·run() 에 있다."""),
    ("metric", "지표·제출 전략가", """당신은 평가 지표와 의사결정 전문가다. 관점: **24항목 Macro F1 의 구조**(항목별 예측 수·정밀도·재현율과 F1 의 민감도),
재현율 제약 항목과 정밀도 제약 항목의 구분, GPU 흔들림(±0.002~0.003) 아래에서 **남은 4번 제출을 어떻게 배분해야 최종 점수 기대값이 최대인지**.
리더보드 역산(평가셋 구성 추정 후 상수 튜닝)은 금지다 — 그것 없이 할 수 있는 전략만. 브리핑 5절 표를 근거로 항목별로 '예측을 늘릴 곳 / 줄일 곳'을
수치로 따져라."""),
    ("legal", "공공조달 법령 전문가", """당신은 국가계약법·지방계약법·판로지원법·소프트웨어진흥법에 밝은 공공조달 실무 전문가다. 관점: 자연 공고에서 F1 이 낮은
항목(v1·v4·v9·v11·v12·v17·v19·v24)의 **판정 기준이 주최측 관행·법령과 어긋나는 곳**. 항목표(`data/raw/data/항목표.json`), 사전설명회 자막
(`docs/briefing_transcript.md`), 게시판 답변(브리핑 1절 경로), 우리 판정 기준 문구(`variants/ec265/script.py` 의 CRITERIA)와 코드 규칙을 대조해,
주최측이 볼 법한 위반인데 우리가 구조적으로 놓치거나 과하게 켜는 문형을 찾아라. dev 라벨(`data/raw/dev_labels.csv`, 근거는 e열)과 모순되면 적어라."""),
    ("architect", "새 눈의 파이프라인 설계자", """당신은 LLM 정보추출 파이프라인 설계자이고 이 코드를 처음 본다. 관점: **구조의 사각지대**. dev 0.89 → 자연 공고 0.70 → LB 0.73 인
이 파이프라인에서 일반화를 깨는 설계상 원인, 그리고 상위 팀(0.76~0.78)이 했을 법한 다른 설계. 단, 9/25 실험이 보여 준 '출력 형식을 바꾸면 그에 맞춘
판정 규칙이 어긋난다'는 결합 문제를 피하는 **덧셈형·국소형** 개선을 우선하라. `variants/ec265/script.py`(fact_decide·qual_decide·finalize·GATES·
build_prefix·CRITERIA)를 직접 읽고 판단하라."""),
    ("data", "데이터·검증 전문가", """당신은 라벨 없는 데이터로 모델을 평가하는 전문가다. 관점: **믿을 수 없는 항목(v9·v10·v11·v18·v19·v24 등)을 3일 안에 믿을 만하게
재는 법**과, 2만 건 무라벨 풀·dev·메타 21필드·문서 종류에서 **우리가 아직 쓰지 않은 신호**. 데이터 위치: dev `data/raw/dev.jsonl.gz`, 라벨
`data/raw/dev_labels.csv`, 무라벨 `data/raw/train_unlabeled.jsonl.gz`, 검증셋 라벨 `data/interim/valset_labels.json`, GPU 덤프 `data/interim/dumps/*_raw.jsonl`
(ec258_dev_raw·ec258_nat650_raw 가 현재 프롬프트). 실제로 데이터를 조금 들여다보고(가벼운 Python) 수치로 말하라."""),
]


LENSES2 = [
    ("prompt", "프롬프트 엔지니어(Gemma 4·구조화 출력)", """당신은 Gemma 계열·한국어 프롬프트·JSON 스키마 강제 디코딩(xgrammar)에 밝은 프롬프트 엔지니어다. 관점:
**구조화 출력과 프롬프트가 만드는 체계적 편향** — 필드 순서, enum 선택지 순서, 불린 기본값, 질문 문구의 부정형·예외 나열, 판정 기준 문구 길이,
시스템 프롬프트의 '확실한 위반만 고르지 말라' 같은 지시가 항목별 예측률에 주는 영향. `variants/ec265/script.py` 의 SYSTEM·THINK_BLOCK·CRITERIA·
FACT_QUESTION·QUAL_QUESTION·FACT_SCHEMA·QUAL_SCHEMA·group_schema 를 직접 읽어라. 9/25 실험(검토 자리 확대 → 모델이 신중해져 양성 감소)을 해석하고,
출력 형식을 바꾸지 않고(판정 규칙과의 결합을 깨지 않고) 고칠 수 있는 곳을 찾아라."""),
    ("absence", "부재탐지 항목 전문가", """관점: **부재탐지 5항목(v10·v11·v16·v18·v20)** — 근거 문구가 빈칸이고 '있어야 할 요건이 없다'를 판정한다. 전체 점수의
5/24 다. 우리 예측: v10 66·v11 44·v16 41·v18 95·v20 57(옛 1,853 풀), dev F1 0.80·0.83·0.77·0.74·1.00, 자연650 0.58·0.40·0.76·0.78·0.57(라벨러 신뢰 낮음).
주최측 답변 417633·417698·417700·417705·417282·417849·417745 와 코드(fact_decide·_RX_ABS_REQ·_abs_req_present·a_v18_level·a_v1011_nocode 패치)를
대조해, 부재 판정에서 체계적으로 틀릴 만한 곳(적용 대상 판정, 요건 존재 확인 범위, 수의계약·판로지원 예외)을 찾아라."""),
    ("rare", "희소 항목 전문가", """관점: **자연 공고에서 드문 항목(v3·v5·v6·v8·v14·v15·v21·v22·v23)** — 옛 1,853 풀 예측 0~14칸. 주최측은 평가셋이
"24항목 모두 양성이 있도록 설계"라 했다. 양성이 몇 개뿐인 항목은 F1 이 1~2칸에 크게 흔들린다(1칸 = 항목 F1 수십 %). 이 항목들에서 우리가 **놓치는 정당한 양성
문형**이나 **켜는 오탐 문형**을 무라벨 2만 건(`data/raw/train_unlabeled.jsonl.gz`)·dev·게시판 답변으로 찾아라. 금액 구간·계약법·지역 단위 같은 결정 규칙은
`variants/ec265/script.py` 의 qual_decide·GATES·region_limit_lo 에 있다. 리더보드 역산은 금지."""),
    ("redteam", "레드팀(비판적 검토자)", """당신은 이 팀의 계획을 깨려는 비판적 검토자다. 관점: **우리가 틀렸을 가능성이 가장 큰 가정**. 예: 평가셋 분포 가정,
'재현율 제약 구간' 해석, ec265 의 v10·v11 게이트 해제 가설(dev 변화 0, 라벨러 신뢰 0.2), v9 정의 해석(417272), 검증셋 라벨의 쓸모, GPU 흔들림 추정,
9/26~29 제출 순서. 각 가정마다 반대 증거를 자료에서 찾아 제시하고, 그 가정이 틀렸을 때의 손실과 확인 방법을 적어라. 좋은 점은 칭찬하지 말고 구멍만 찾아라."""),
    ("grandmaster", "경진대회 그랜드마스터", """당신은 Kaggle·DACON 상위권 경험이 많은 경진대회 그랜드마스터다. 관점: **LLM 판정형·코드 제출형 대회에서 상위권을 가르는 실전 요령**을
이 대회 규칙(고정 모델·2시간·외부 데이터 금지·LB 역산 금지·하루 1회) 안에서. 남은 3.5일·4회 제출이라는 시간 압박 아래 우선순위, 마지막 날 전략, 재현 검증(2차)에서
감점당하지 않는 법, 근거 문구 정성평가 20% 대비까지. 일반론이 아니라 브리핑의 수치와 우리 자원(L40S 포드·외부 LLM·재생기)에 맞춘 구체적 행동 계획으로."""),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--set", type=int, default=1, help="1 = 첫 5관점, 2 = 추가 5관점")
    a = ap.parse_args()
    global LENSES
    if a.set == 2:
        LENSES = LENSES2
    os.makedirs(OUT, exist_ok=True)
    W.log("자문 시작 — 계정 순서 " + " → ".join(x for x, _ in W.ACCOUNTS))

    def one(lens):
        key, name, body = lens
        prompt = f"당신의 역할: {name}.\n{body}\n\n{COMMON}"
        try:
            res = W.run_agent(prompt, None, f"advice:{key}")
        except W.AllExhausted:
            W.log(f"두 계정 모두 한도 — {key} 못 함")
            return key, None
        if res:
            io.open(os.path.join(OUT, f"{key}.md"), "w", encoding="utf-8").write(f"# {name}\n\n{res}\n")
        return key, res

    with cf.ThreadPoolExecutor(a.workers) as ex:
        for key, res in ex.map(one, LENSES):
            W.log(f"{key}: {'완료' if res else '결과 없음'}")
    W.summarize_cost()
    W.log("자문 끝")


if __name__ == "__main__":
    main()
