"""나라장터 자체입찰 공고 법령 위반사항 모니터링 — 제출본 J.

바로 앞 제출본(I)이 **120분을 넘겨 실격**했다. 이 판은 그 원인을 실측으로 짚고,
증분 비용을 계산 가능한 것만 남긴 버전이다.

## 리더보드에서 검증된 구조

  A 24항목 1회 호출      0.2091  59분 27초
  B 6그룹 분할           0.3041  53분 25초   (+0.095)
  D 항목당 1회 호출      0.3318  40분 39초   (+0.028)
  I D + 조문본문 + 검토   실격    120분 초과

호출을 18.5배로 늘렸는데 실행 시간은 32% 줄었다. 접두 캐시가 공고당 프리필을 한 번만
계산하고, 짧은 시퀀스가 많을수록 vLLM 연속 배칭의 유효 배치가 커지기 때문이다.
**이 워크로드에서 호출 수는 비용이 아니다.** 그래서 항목당 1회를 기본 계획으로 둔다.

## I가 왜 시간을 넘겼나 (실측)

공고 1건당 토큰:

                 접두(캐시됨)   접미(호출마다)   디코드 상한
  D                    7,234          2,605         5,332
  I                   12,036         20,129        18,515
                       1.66x          7.73x         3.47x

접미가 7.7배로 뛴 것이 전부다. 항목당 조문 본문 1,400자 x 2건이 공고당 14,542 토큰을
혼자 먹었다. 접두는 24회 호출이 공유하지만 **접미는 호출마다 새로 프리필된다.**

그리고 시간 초과 감지 로직이 이 사태를 막지 못했다. 그 사다리의 유일한 레버가 그룹
병합이었는데, 조문·기준 본문은 호출이 아니라 **항목**에 붙으므로 24콜 -> 1콜로 합쳐도
접미가 20,129 -> 18,680(7%)밖에 안 줄었다. 게다가 병합은 항목당 호출이 벌어 준 병렬
디코드 이점을 없애므로 오히려 느려진다(A 1콜 59:27 > D 24콜 40:39).
**복구 장치가 사태를 악화시켰다.**

## 이 판의 예산 규율

D를 기준점으로 두고 증분을 유계로 묶는다. 비용 상한을 계산할 수 없는 축은 넣지 않는다.

  조문 본문     들어내다 (접미의 72%. 값은 아직 리더보드로 측정된 적이 없다)
  판정 기준     유지     (접미 2,605 -> 5,588, +2,983 토큰/공고. 유계)
  검토 필드     100자로  (I는 500자. 디코드가 호출당 27 -> 약 100 토큰)
  문서 상한     36,000자 (D의 20,000 대비 1.34배. 접두 7,234 -> 10,099)

공고당 프리필 15,687 = D의 1.59배. 실제 디코드 약 2,000 = D의 4배지만, 항목당 호출이
이것을 300개 가까운 시퀀스에 병렬로 흩뿌려 순차 경로를 짧게 유지한다.

## 쌓은 것 (각각의 근거)

1. **항목별 판정 기준 24개**
   그때까지 프롬프트는 항목의 *제목*만 줬다. v2/v3/v4가 같은 문장에 걸리고 v6/v7이
   정반대 신호를 보는데도 구별할 근거가 없었다. 법령 조문과 항목표 비고에서 항목마다
   "무엇을 보면 1인가"를 문장으로 뽑았다. dev의 근거 문구를 그대로 옮기지 않았다 —
   샘플 간 정보 결합 금지 해석에 걸리지 않도록 일반 규칙으로만 썼다.

2. **스키마 안의 추론 자리**
   chat_template.jinja는 enable_thinking이 거짓일 때(기본값) 빈 thought 채널을 강제로
   닫는다. 즉 기본 호출은 추론을 끈 상태다. enable_thinking=True는 xgrammar가 첫 토큰부터
   JSON을 강제하므로 충돌한다. 대신 스키마의 첫 필드를 "검토"로 두면 구조화 디코딩이
   선언 순서를 강제하므로 모델이 위반여부를 확정하기 전에 검토를 쓴다(실제 출력으로 확인).

3. **문서 36,000자**
   우리 상한 때문에 첨부 문서를 잃는 공고 수(dev 200건): 20,000 -> 63건 / 36,000 -> 25 /
   50,000 -> 1. 공고 중앙값이 12,944자라 대다수는 어느 쪽이든 통째로 들어간다. 나머지
   구간은 접두를 빠르게 부풀리므로 36,000에서 멈춘다.

4. **익명화 마커 문법 설명**
   dev 200건 중 136건(68%)에 `[지역:r1|단위=기초|광역=서울특별시]` 형태의 마커가
   1,545개 들어 있다. `단위` 값(광역>기초>읍면동>리>지번)이 곧 "어느 행정 계층까지 좁혀
   제한했는가"이고 이는 지역제한 항목(v5~v8, Macro F1의 4/24) 판정의 직접 신호다.

5. **출력 토큰 예산** — 베이스라인부터 있던 결함
   근거문구 스키마 상한이 2,000자(약 1,430 토큰)인데 출력 예산이 288뿐이었다. 긴 인용을
   뽑는 순간 JSON이 미완성으로 끝나 파싱에 실패하고 그 항목이 조용히 0이 된다.
   스키마를 검토 100자 / 근거문구 400자로 묶고 예산을 항목당 480으로 올렸다.
   상한은 비용이 아니다 — 모델이 JSON을 닫으면 거기서 멈춘다.

6. **재현율 지향 판정 기준**
   리더보드에서 +0.0162로 확인된 프롬프트 변경(A 0.2091 -> C 0.2253).
   "제한 자체가 문서에 없으면 0"이라는 반대쪽 울타리를 같이 넣어 남발을 막는다.
   dev의 기저확률(공고당 위반 0.77/24)은 프롬프트에 넣지 않는다 — 대회 안내가
   "실제 평가 데이터 구성비는 dev와 다르고 비공개"라고 못박는다.

7. **메타는 판정 근거가 아니라는 지시**
   `지역제한여부`로 v5를 게이팅해 보니 양성 7건 중 5건이 나라장터에 "제한 없음(N)"으로
   등록돼 있었다. 당연하다 — 위반 공고란 문서와 등록값이 어긋난 공고이고 그 어긋남 자체를
   잡는 항목이 v24다. 제한 선언 필드는 게이트로도, 판정 근거로도 쓸 수 없다.

8. **문서 제공 상태 노출 · meta의 null과 "미입력" 구별**
   부재탐지 5개 항목(v10·v11·v16·v18·v20)은 "기재가 없음"이 위반이므로 "문서가 없어서
   못 봤다"와 "봤는데 없었다"를 구별해야 한다. README가 못박은 null / "미입력"의 구별도
   그대로 옮긴다(베이스라인은 둘 다 "미기재"로 뭉갰다).

## 게이트 (전제조건)

금액 구간·낙찰방법·적용계약법 같은 **객관 필드**만 쓴다. dev 양성 전건이 해당 구간을
통과하는 것을 확인했다(금액 미상 0건). 제한 선언 필드는 위 7번 이유로 쓰지 않는다.

## 시간 가드 — 두 겹

1. **중간 저장.** 청크마다(최대 5분 간격) 지금까지의 판정으로 완전한 제출 파일을
   덮어쓴다. 아직 못 돈 공고는 전항목 0이라 파일은 항상 49열 x 전체 행이다.
   I는 시간 초과로 프로세스가 끊겨 결과 파일이 없었고, 그래서 통째로 실격됐다.
2. **실효 사다리.** 검토 필드 제거 -> 문서 24,000자 -> 판정 기준 제거 -> 그룹 병합 ->
   max_chars 축소. 앞의 세 단계가 접미와 디코드를 직접 줄인다. 병합은 그다음이다.
   공고당 최소 1회 호출은 제출 요건이므로 어떤 경우에도 레코드를 건너뛰지 않는다.

조문 본문은 코드에 남아 있고 `LAW_MAX_PER_ITEM`을 올리고 `model/law_index.json`을
넣으면 켜진다. 이 판의 시간이 확인된 뒤에 그 축만 따로 측정한다.

평가 서버는 이 파일을 `python script.py`로 그대로 실행한다.
  입력   $PPS_DATA_DIR/test.jsonl.gz (+ 항목표.json · 정답스키마_디코딩.json)
  출력   $PPS_OUTPUT_DIR/submission.csv  (49열 = id, v1..v24, e1..e24)

로컬 실행
  python script.py --mock          # 모델 없이 흐름 확인
  python script.py --limit 10
"""
from __future__ import annotations

# ===== 1. 상수·경로 =====
import argparse
import csv
import gzip
import io
import json
import os
import re
import sys
import time
import unicodedata
from collections import Counter
from typing import Any, Dict, Iterator, List, Optional, Tuple

DATA_DIR = os.environ.get("PPS_DATA_DIR", "./data")
OUTPUT_DIR = os.environ.get("PPS_OUTPUT_DIR", "./output")
MODEL_DIR = os.environ.get("PPS_MODEL_DIR", "/opt/models/gemma-4-26B-A4B-it")

ITEMS = [f"v{i}" for i in range(1, 25)]
EVID = [f"e{i}" for i in range(1, 25)]
COLUMNS = ["id"] + ITEMS + EVID
ABSENCE = ["v10", "v11", "v16", "v18", "v20"]

DOC_ORDER = ["공고문", "규격서", "과업지시서", "제안요청서", "예외공표서", "기타"]
META_FIELDS = [
    "적용계약법", "업무구분", "계약방법", "낙찰방법", "낙찰하한율",
    "배정예산금액", "입찰추정가격", "소관구분", "공동도급구성방식", "정보화사업여부",
    "세부품명번호목록", "제한지역코드목록", "지역제한여부", "면허업종제한목록", "업종제한여부",
    "조항호내용", "공고게시일자", "개찰예정일자", "긴급공고여부", "입찰방법", "조달방식",
]

SEED = 20260826
# 28672 -> **20480.** 컨텍스트를 크게 잡을수록 KV 캐시 예약이 커져 동시 배치가 줄고,
# 이 워크로드는 짧은 요청이 많을수록 빨라진다(§13: B가 A보다 6배 호출인데 6분 빨랐다).
#
# D와 같은 16384까지 내리려 했으나 **실측이 막았다.** 예산은 접두 하나가 아니라
# `MAX_MODEL_LEN - group_max_tokens(최대 그룹)`이고, fit_prefix는 여기에 접두 + 최장
# 질문을 다 넣어야 한다. 최대 그룹이 7항목이라 출력 예산만 3,480이다. 실제 토크나이저로
# dev 200건의 (접두 + 최장질문)을 세면:
#
#   MAX_MODEL_LEN   예산     접두 축소 발생 (J / K)
#     16,384       12,904      33건 / 46건   <- 6건 중 1건꼴로 문서를 도로 잃는다
#     18,432       14,952       5건 / 11건
#     20,480       17,000       0건 /  0건   <- 여기
#
# max_chars를 20,000으로 내린 이유가 문서를 지키는 것인데 16384면 그 자리에서 되돌려준다.
# D가 16384로 됐던 것은 D의 질문에 항목별 판정 기준이 없어 접미가 훨씬 짧았기 때문이다.
MAX_MODEL_LEN = 20480
EVIDENCE_MAX = 500
QUANT = "int8_per_channel_weight_only"

# **36,000에서 20,000(=D)으로 되돌린다.** 늘려서 사 오는 것이 거의 없다는 걸 쟀다.
#
# dev 200건의 정답 근거 문구 54건이 접두 안에 실제로 들어오는 비율:
#   4,000 -> 87.0% / 20,000 -> 98.1% / 24,000 -> 98.1% / 36,000 -> 100% / 50,000 -> 100%
# 20,000에서 36,000으로 올려 얻는 것은 **54건 중 딱 1건**이다. 근거가 접두 밖이면 그
# 항목은 볼 수가 없어 확정 FN이므로 이 비율이 문서 길이의 상한 효용이다.
#
# 비용은 두 갈래다. 프리필은 생각보다 작다 — 공고당 프리필 합 중앙값이 J 14,287 ->
# 13,131 토큰(8%)뿐이다(공고 중앙값이 12,944자라 대다수는 어느 쪽이든 통째로 들어간다).
# 큰 쪽은 컨텍스트다: 20,000이어야 MAX_MODEL_LEN을 16384로 되돌릴 수 있고, 그래야
# 배치가 D와 같아진다. 시간 초과로 한 번 실격당한 뒤라 이쪽을 산다.
DEFAULT_MAX_CHARS = 20000
MIN_MAX_CHARS = 2000

# 메타의 세부품명번호목록에서 10자리 코드를 뽑는다 — "잡지[5510150601]" 꼴이다.
_CODE_RE = re.compile(r"\[(\d{10})\]")

# 분할 계획 — 같은 법령·같은 판단축을 쓰는 항목끼리 묶는다.
#
# 계획이 세 단계인 이유: 그룹을 쪼갤수록 공고당 호출 수가 늘고, 평가 데이터 건수가
# 비공개라 그 비용을 미리 계산할 수 없다. 실행 중 속도를 재서 마감을 못 맞출 것 같으면
# 더 굵은 계획으로 내려간다. 마지막 단계는 24항목 1회 호출 — 제출본 A와 같은 형태다.
# 문서 길이를 깎기 전에 호출 수부터 줄인다. 호출 수가 더 큰 레버다.
PLAN_FINE: List[Tuple[str, List[str]]] = [
    ("자격제한(실적·지역·중복)", ["v2", "v3", "v4", "v5", "v6", "v7", "v8"]),
    ("참가자격·과업 특정", ["v1", "v9", "v19", "v21"]),
    ("중기간 경쟁제품·직접생산", ["v10", "v11", "v12", "v13"]),
    ("기업규모 제한(판로지원법)", ["v14", "v15", "v16", "v17", "v18"]),
    ("SW·현장설명회", ["v20", "v22", "v23"]),
    ("나라장터 등록값 대조", ["v24"]),
]
PLAN_COARSE: List[Tuple[str, List[str]]] = [
    ("자격·참가제한", ["v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8", "v9", "v19", "v21"]),
    ("중기간 경쟁제품·기업규모", ["v10", "v11", "v12", "v13", "v14", "v15", "v16", "v17", "v18"]),
    ("SW·현장설명회·등록값 대조", ["v20", "v22", "v23", "v24"]),
]
PLAN_SINGLE: List[Tuple[str, List[str]]] = [("전체", list(ITEMS))]
# 항목당 1회 호출. 변형 B(6그룹)가 A(1회)보다 점수는 +0.095 높으면서 실행 시간은 오히려
# 6분 짧았다 — 호출 수를 6배로 늘렸는데 더 빨라졌다. 접두 캐시가 프리필을 재사용하고,
# 짧은 요청이 많을수록 vLLM 배치가 커져 GPU 활용률이 올라가기 때문으로 보인다.
# 그 곡선이 24까지 이어지는지가 이 변형이 재는 것이다. docs/findings.md §13.
PLAN_ITEM: List[Tuple[str, List[str]]] = [(f"{v} 단독", [v]) for v in ITEMS]

PLANS = [PLAN_ITEM, PLAN_FINE, PLAN_COARSE, PLAN_SINGLE]

for _p in PLANS:
    _covered = sorted((v for _, vs in _p for v in vs), key=lambda v: int(v[1:]))
    assert _covered == ITEMS, "각 계획은 24개 항목을 정확히 한 번씩 덮어야 한다"


# 그룹별 출력 토큰 — 항목 수에 비례. 24항목을 한 번에 받을 때만 베이스라인과 같은 1,536.
def group_max_tokens(n_items: int) -> int:
    """출력 토큰 예산 — 스키마가 허용하는 최악의 길이가 들어가야 한다.

    여기서 잘리면 JSON이 미완성으로 끝나 파싱에 실패하고, 그 항목은 조용히 0이 된다.
    베이스라인과 변형 D는 근거문구 상한이 2,000자(약 1,230토큰)인데 예산이 288뿐이라
    긴 인용을 뽑는 순간 항목을 통째로 잃는 구조였다.

    상한은 비용이 아니라 안전장치다 — 모델이 JSON을 닫으면 거기서 멈추므로 남는 예산에
    시간을 쓰지 않는다. 실제 디코드 길이를 정하는 것은 스키마의 maxLength다.
    한국어를 넉넉히 1.4자/토큰으로 잡은 항목당 최악: 검토 100자(72) + 근거문구 400자(286)
    + JSON 뼈대(45) = 403. 여유를 두어 항목당 480으로 잡는다.

    '검토'가 디코드 비용을 지배한다 — D는 호출당 약 27토큰을 뱉었는데 여기서는 약 100이다.
    항목당 호출은 이 디코드를 296개 시퀀스에 병렬로 흩뿌려 순차 경로를 짧게 유지한다.
    그래도 이 축이 시간 위험의 대부분이라 100자로 묶었다. docs/findings.md §25.
    """
    return min(6144, 120 + 480 * n_items)


MAX_GROUP_TOKENS = group_max_tokens(len(ITEMS))


# ===== 축소 사다리 =====
# 각 단계는 '실제로' 비용을 줄여야 한다.
#
# 2026-08-28 제출본은 120분을 넘겨 통째로 실격됐다. 그 판의 사다리는 그룹 병합뿐이었는데,
# 조문·기준 본문이 호출이 아니라 **항목**에 붙어 있어서 24콜 → 1콜로 합쳐도 공고당 접미가
# 20,129 → 18,680 토큰(7%)밖에 안 줄었다. 유일한 레버가 무효였던 것이다. 게다가 병합은
# 항목당 호출이 벌어 준 병렬 디코드 이점을 없애므로 오히려 더 느려진다
# (변형 A 1콜 59:27  >  변형 D 24콜 40:39). 즉 복구 장치가 사태를 악화시켰다.
#
# 그래서 여기서는 접미(기준 본문)와 디코드(검토 필드)를 직접 끄는 단계를 앞에 둔다.
# 그룹 병합은 그 다음이고, 문서 축소가 마지막이다 — 문서를 깎으면 정보가 사라진다.
# 기본 max_chars가 20,000(=근거 포함률 98.1%의 무릎)이라 단계마다 문서를 깎지 않는다.
# 20,000 아래로 내려가면 근거가 사라지기 시작한다 — 그건 그룹 병합까지 다 쓴 뒤에
# 전용 분기(cur_chars)가 마지막으로 한다. 여기 세 단계는 전부 접미·디코드만 깎는다.
LEVELS: List[Dict[str, Any]] = [
    dict(think=100, crit=True,  law_n=0, chars=20000, 설명="기본"),
    dict(think=0,   crit=True,  law_n=0, chars=20000, 설명="검토 필드 제거"),
    dict(think=0,   crit=False, law_n=0, chars=20000, 설명="판정 기준 제거"),
]

THINK_MAX = LEVELS[0]["think"]      # "검토" 필드 글자 상한. 0이면 필드 자체를 뺀다.
USE_CRITERIA = LEVELS[0]["crit"]    # 항목별 판정 기준 포함 여부


def set_level(i: int) -> None:
    global THINK_MAX, USE_CRITERIA, LAW_MAX_PER_ITEM
    lv = LEVELS[i]
    THINK_MAX, USE_CRITERIA, LAW_MAX_PER_ITEM = lv["think"], lv["crit"], lv["law_n"]


FLUSH_EVERY = 300.0                 # 초 — 중간 저장 주기


T_START = time.time()
TIME_LIMIT = float(os.environ.get("PPS_TIME_LIMIT", 2 * 60 * 60))
# 0.80(96분)에서 0.75(90분)로 내린다. 실측 디코드가 호출당 83토큰으로 나와
# b/a(디코드/프리필 단가비)가 10이면 J 87분 · K 95분까지 갈 수 있다.
# 사다리가 90분에 걸리면 30분 안에 축소 구성으로 마무리할 여지가 남는다.
# 여유가 확인되면 사다리가 스스로 되돌린다(projected < left*0.5).
TIME_SAFETY = 0.75
DEADLINE = T_START + TIME_LIMIT * TIME_SAFETY


def log(msg: str) -> None:
    print(f"[J] {msg}", file=sys.stderr, flush=True)


# ===== 2. 데이터 로더 =====
def _open(path: str):
    if str(path).endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return io.open(path, "r", encoding="utf-8")


def validate_record(rec: Any) -> None:
    if not isinstance(rec, dict):
        raise ValueError(f"레코드가 object가 아니다: {type(rec).__name__}")
    for k in ("id", "docs", "meta"):
        if k not in rec:
            raise ValueError(f"필수 키 없음: {k}")
    if not isinstance(rec["id"], str) or not rec["id"]:
        raise ValueError("id가 비어 있다")
    docs = rec["docs"]
    if not isinstance(docs, list) or not docs:
        raise ValueError(f"docs가 비어 있다 (id={rec['id']})")
    for d in docs:
        if not isinstance(d, dict) or not all(k in d for k in ("doc_id", "type", "text")):
            raise ValueError(f"docs 원소 형식 오류 (id={rec['id']})")
        if not isinstance(d["text"], str):
            raise ValueError(f"docs.text가 문자열이 아니다 (id={rec['id']})")
    if not any(d["type"] == "공고문" for d in docs):
        raise ValueError(f"공고문이 없다 (id={rec['id']})")
    if not isinstance(rec["meta"], dict):
        raise ValueError(f"meta가 object가 아니다 (id={rec['id']})")


def normalize(rec: Dict[str, Any]) -> Dict[str, Any]:
    for d in rec.get("docs", []):
        d["text"] = unicodedata.normalize("NFC", d["text"])
        if isinstance(d.get("type"), str):
            d["type"] = unicodedata.normalize("NFC", d["type"])
    return rec


def iter_records(path: str, limit: Optional[int] = None) -> Iterator[Dict[str, Any]]:
    n = 0
    with _open(path) as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}:{lineno} JSON 파싱 실패: {e}") from e
            validate_record(rec)
            yield normalize(rec)
            n += 1
            if limit and n >= limit:
                return


def full_text(rec: Dict[str, Any]) -> str:
    return "\n".join(d["text"] for d in rec["docs"])


def build_context(rec: Dict[str, Any], max_chars: int) -> str:
    order = {t: i for i, t in enumerate(DOC_ORDER)}
    pool = sorted(rec["docs"], key=lambda d: (order.get(d["type"], len(DOC_ORDER)), d["doc_id"]))

    chunks, used, dropped, truncated = [], 0, Counter(), False
    for i, d in enumerate(pool):
        head = f"[{d['type']}:{d['doc_id']}]\n"
        body = d["text"]
        if used + len(head) + len(body) > max_chars:
            if i == 0:
                body = body[: max(0, max_chars - len(head))]
                truncated = True
            else:
                dropped[d["type"]] += 1
                continue
        chunks.append(head + body)
        used += len(head) + len(body)

    for t, n in (rec.get("dropped_doc_counts") or {}).items():
        dropped[t] += n

    text = "\n\n".join(chunks)
    if truncated:
        text += "\n\n[절단] 공고문 뒷부분이 길이 예산으로 잘렸다"
    if dropped:
        text += "\n\n[미수록 문서] " + ", ".join(f"{t} {n}건" for t, n in sorted(dropped.items()))
    return text


def format_meta(rec: Dict[str, Any]) -> str:
    """나라장터 메타를 그대로 옮긴다.

    README가 못박는다: "값이 없으면 null, 나라장터에 등록되지 않은 값은 "미입력"으로
    표시됩니다. 두 값은 서로 다르며 "해당 없음"을 의미하지 않습니다."
    베이스라인은 null을 "미기재"로 바꿔 써서 주최측이 구별하라고 한 것을 뭉갰다.
    """
    m = rec.get("meta", {})
    lines = []
    for k in META_FIELDS:
        if k not in m:
            continue
        v = m[k]
        lines.append(f"- {k}: {'null(값 없음)' if v is None else v}")
    return "\n".join(lines)


def format_completeness(rec: Dict[str, Any]) -> str:
    """부재탐지 항목은 '문서가 없어서 못 봤다'와 '봤는데 없었다'를 구별해야 한다.

    입력 길이 제한으로 탈락한 문서가 있으면 "기재가 없다"는 판단의 근거가 약해진다.
    """
    ic = rec.get("input_completeness") or {}
    dropped = rec.get("dropped_doc_counts") or {}
    if not ic and not dropped:
        return ""
    bits = []
    if dropped:
        bits.append("입력 길이 제한으로 제외된 문서: "
                    + ", ".join(f"{t} {n}건" for t, n in sorted(dropped.items())))
    if ic.get("완전관측") is False or dropped:
        bits.append("→ 제공되지 않은 문서가 있으므로, '기재가 없다'를 근거로 한 판정"
                    "(부재탐지 항목)은 특히 신중하게 한다.")
    elif ic.get("완전관측") is True:
        bits.append("모든 문서가 제공되었다(완전관측). "
                    "따라서 문서에 없는 기재는 실제로 없는 것으로 볼 수 있다.")
    return "\n".join(f"- {b}" for b in bits)


# ===== 3. 항목표·스키마 =====
def item_table(data_dir: str = DATA_DIR) -> Dict[str, Dict[str, Any]]:
    p = os.path.join(data_dir, "항목표.json")
    if not os.path.exists(p):
        raise FileNotFoundError(f"{p} 가 없다 — data/ 를 그대로 둔 채 실행할 것.")
    return json.load(io.open(p, encoding="utf-8"))["항목"]


# ===== 항목별 판정 기준 =====
# 항목표.json이 주는 것은 항목명·근거조문·비고뿐이라, "이 항목이 실제로 무엇을 찾는가"를
# 모델이 스스로 추론해야 했다. 여기서 그 판단 기준을 명시한다.
#
# 기준의 출처는 셋이다:
#   (1) 배포된 법령패키지의 근거 조문 본문
#   (2) 항목표.json의 항목명과 비고
#   (3) dev_labels의 위반 사례가 어떤 *종류*의 기재였는지
#
# (3)에 대해: dev의 근거 문구를 프롬프트로 옮겨 담지 않는다. 항목이 겨냥하는 위반의 형태를
# 파악하는 데만 썼고, 결과물은 특정 공고의 문구가 아니라 일반 규칙이다. 평가 공고를 판정할
# 때 다른 공고의 정보를 결합하지 않는다.
# (공개본: dev 근거 문구와 글자 그대로 겹치던 예시 문구·금액은 ○○ 자리표시로 일반화했다.)
#
# 항목당 1회 호출이므로 해당 항목의 기준만 프롬프트에 들어간다(약 150 토큰).

# ===== 남발 항목에만 거는 정밀도 압력 =====
#
# 2026-08-31. L(정밀도 SYSTEM)과 N(기저율+인용요구+근거 후처리)을 각각 24항목·17항목
# 재고 나서 나온 결론이다. 게이트 항목(v10·v11 — M이 이미 갖고 있다)을 빼고 보면:
#
#     J(=M의 나머지) 0.5651   L 0.5533   N 0.5521
#
# **둘 다 M보다 못하다.** 그런데 항목별로 보면 방향이 뚜렷하게 갈린다. J에서
# FP > FN이던 항목(남발)에서는 N이 7항목 중 6개를 올렸고(v7 0.592->1.000,
# v2·v5 0.420->0.521), FP <= FN이던 항목에서는 4개를 내렸다
# (v20 1.000->0.506, v21 1.000->0.800, v4 0.667->0.490, v3 1.000->0.833).
#
# 지표가 항목별 F1의 평균이라 **처방이 항목마다 반대**인데 전역 프롬프트는 하나뿐이다.
# 그래서 서로 상쇄돼 순증이 0 근처가 됐다. 분할 기준은 N을 재기 전에 J의 FP/FN
# 패턴에서 독립적으로 나온 진단이므로(scripts/sweep_report.py) 사후 고르기가 아니다.
#
# 아래 항목만 "원문 인용을 못 대면 0" 규칙을 받는다. 나머지는 M 그대로 둔다.
STRICT = ["v2", "v5", "v6", "v7", "v8", "v12", "v13", "v17", "v19", "v22", "v24"]

# 항목 판정 기준 뒤에 붙는다. SYSTEM에 넣으면 한 호출에 묶인 다른 항목까지 조인다.
STRICT_NOTE = """
[이 항목은 특히 엄격하게 본다]
- 이 항목은 1을 남발하기 쉬운 항목이다. **위반에 해당하는 문장을 원문에서 그대로
  인용할 수 있을 때만 1이다.** 인용할 문장이 떠오르지 않는데 위반 같다는 느낌만
  있으면 그건 0이다.
- 요약하거나 재구성한 문장은 근거가 아니다. 원문에 그대로 있어야 한다.
- 표현이 비슷하다는 이유로 1을 주지 않는다. 이 항목이 겨냥하는 제한과 성격이 같아야 한다."""

CRITERIA = {
    "v1": """이 항목이 찾는 것: 참가자격을 **특정 기관·단체의 소속이나 지위**로 좁힌 경우.
- "○○법에 따른 대학 또는 산학협력단만 참여 가능", "○○협회 회원사", "○○에 등록된 기관"처럼
  법인 유형·소속을 특정해 그 밖의 경쟁자를 배제하면 위반이다.
- 법령이 요구하는 허가·인가·면허·등록·신고(시행령 제12조/제13조 제1항 제2호)는 정당한
  자격요건이므로 위반이 아니다. 법정 자격이 아닌 소속·지위 제한이 위반이다.""",

    "v2": """이 항목이 찾는 것: **추정가격이 고시금액(물품·용역 2억 3천만원) 미만**인데
**이행실적으로 참가자격을 제한**한 경우.
- 고시금액 미만의 제조·용역계약에서는 실적으로 자격을 제한할 수 없다.
- "최근 N년 이내 ○○원 이상 실적", "동종 실적 보유 업체" 같은 기재가 참가자격란에 있으면
  실적제한이다. 금액 구간이 맞으면 1이다.
- 실적을 가점 등 평가요소로만 쓰고 참가자격으로 걸지 않았다면 위반이 아니다.""",

    "v3": """이 항목이 찾는 것: 실적제한을 걸되 **요구 실적금액이 해당 계약 규모(추정가격·
사업예산)의 1배를 넘는** 경우.
- 계약담당자는 계약목적물의 최대 1배까지만 실적을 요구할 수 있다.
- 문서에서 요구 실적금액(예: "단일 건 3억원 이상")을 찾아 메타의 입찰추정가격·배정예산금액과
  비교한다. 요구액이 그 금액 이상이면 1이다.
- "기초금액의 ○○% 이상"(100% 초과)처럼 배수를 직접 밝힌 기재는 그 자체로 1이다.""",

    "v4": """이 항목이 찾는 것: **추정가격이 고시금액 이상**인데 **발주처를 특정한 실적**이나
**특정 기관 납품·수행 실적**을 요구한 경우.
- "국가기관이 발주한", "공공기관에서 발주한", "대학병원에 납품한", "정부투자기관이 시행한"처럼
  실적의 **발주처·납품처를 한정**하면 위반이다. 발주처를 한정하지 않은 단순 동종 실적 요구와
  구별한다.
- 표현이 다양하다: 특정 기관명, 기관 유형, "공공" 한정이 모두 해당한다.""",

    "v5": """이 항목이 찾는 것: **추정가격이 고시금액(2억 3천만원) 이상**인데 **지역제한**을 건 경우.
- 고시금액 이상 계약은 개방 대상이므로 소재지 제한을 둘 수 없다. 지역 단위가 광역이든
  기초든 상관없이 지역제한이 있으면 1이다.
- "본사(주된 영업소)의 소재지가 ○○에 있는 업체", "관할구역 안에 있어야" 같은 기재를 찾는다.
- 나라장터 메타의 지역제한여부가 N이어도 문서에 제한이 있으면 1이다. 판정은 문서로 한다.""",

    "v6": """이 항목이 찾는 것: 고시금액 미만 계약에서 지역제한을 **시·군·구(기초자치단체) 단위로**
좁힌 경우.
- 지역제한은 시·도(광역) 관할구역 단위까지만 허용된다. 그보다 좁히면 위반이다.
- 익명화 표기가 결정적이다: `[지역:r1|단위=기초|광역=서울특별시]`처럼 `단위`가 **기초·읍면동·
  리·지번**이면 광역보다 좁은 행정구역을 특정한 것이다. "서울특별시 [지역:…|단위=기초|…]"는
  서울특별시 안의 특정 구를 뜻하므로 1이다.
- 반대로 "경기도", "부산광역시"처럼 광역 이름만 적혀 있으면 이 항목은 0이다.""",

    "v7": """이 항목이 찾는 것: 고시금액 미만 계약에서 지역제한을 **해당 지자체 관할구역을 넘어
인접 시·도까지 확대**한 경우.
- 발주기관의 관할 시·도 하나로 제한하는 것은 정당하다. **둘 이상의 시·도를 나열**하면 확대다.
- "○○광역시, △△도", "○○도 또는 △△특별시", "○○도 또는 △△도 또는 □□도"처럼
  시·도가 2개 이상 열거되면 1이다.
- 시·도 하나만 적혀 있으면 이 항목은 0이다(그 경우는 v6에서 따진다).""",

    "v8": """이 항목이 찾는 것: **지역제한과 실적제한을 동시에** 건 경우(중복 제한).
- 두 종류의 제한을 겹쳐 걸면 경쟁이 과도하게 좁아진다.
- 참가자격란에 소재지 요건과 이행실적 요건이 **함께** 있으면 1이다. 둘 중 하나만 있으면 0이다.
- 실적이 별도 항목(각 호)으로 나뉘어 있어도 같은 참가자격 안에 있으면 중복이다.""",

    "v9": """이 항목이 찾는 것: 과업지시서·규격서에 **특정 제조사·브랜드·모델명**을 지정한 경우.
- "제조사·모델명: ○○(○○)", 특정 칩셋명, 특정 제품 시리즈명처럼 상표·제품명 같은 고유명사가
  규격으로 적혀 있으면 1이다.
- 성능·규격을 수치로 서술한 것은 위반이 아니다. **대체 불가능한 고유명사**가 기준이다.
- "○○ 동등 이상"처럼 동등품을 허용한 표현도 특정 제품을 기준으로 삼은 것이므로 함께 살핀다.""",

    "v10": """이 항목이 찾는 것: 중소기업자간 경쟁제품을 조달하면서 **직접생산 확인을 요구하지
않은** 경우. **기재가 없는 것이 위반이다.**
- 먼저 이 공고의 대상이 중기간 경쟁제품에 해당하는지 본다(품명·규격·조항호내용을 살핀다).
- 해당한다면 참가자격에 "직접생산확인증명서" 요구가 있어야 한다. 없으면 1이다.
- 중기간 경쟁제품이 아니면 0이다. 인용할 원문이 없으므로 근거문구는 null로 둔다.""",

    "v11": """이 항목이 찾는 것: 중소기업자간 경쟁제품을 조달하면서 **중소기업자로 참가자격을
제한하지 않은** 경우. **기재가 없는 것이 위반이다.**
- 중기간 경쟁제품 조달은 중소기업자만 참가할 수 있게 해야 한다.
- 대상이 중기간 경쟁제품인데 참가자격에 중소기업 제한이 없으면 1이다. 근거문구는 null.""",

    "v12": """이 항목이 찾는 것: **중기간 경쟁제품이 아닌 일반 제품**인데 **직접생산확인증명서**를
요구한 경우.
- 직접생산 확인은 중기간 경쟁제품에만 요구할 수 있다. 일반 제품에 요구하면 과도한 제한이다.
- "본 입찰 대상 물품에 대한 직접생산확인증명서를 보유한 자" 같은 기재를 찾고, 그 품목이
  중기간 경쟁제품 지정 품목인지 따진다. 지정 품목이 아니면 1이다.""",

    "v13": """이 항목이 찾는 것: **중기간 경쟁제품** 조달에서 참가자격을 **소기업·소상공인으로**
좁힌 경우.
- 중기간 경쟁제품은 중소기업자 전체가 참가할 수 있어야 한다. 소기업·소상공인으로 더 좁히면
  위반이다.
- "소기업·소상공인 확인서를 소지한 업체", "소기업자로서 …확인서" 같은 기재가 있고 대상이
  중기간 경쟁제품이면 1이다.""",

    "v14": """이 항목이 찾는 것: **추정가격이 고시금액(2억 3천만원) 이상**인데 참가자격을
**중소기업자로 제한**한 경우.
- 고시금액 이상 계약은 개방 대상이므로 기업 규모로 참가자격을 제한할 수 없다.
- "「중소기업기본법」제2조에 따른 중소기업자", "중소기업확인서를 소지한 업체" 같은 기재가
  참가자격에 있으면 1이다.""",

    "v15": """이 항목이 찾는 것: **추정가격 1억원 이상 ~ 고시금액 미만** 구간에서 참가자격을
**소기업·소상공인으로** 좁힌 경우.
- 이 구간은 중소기업자까지 제한할 수 있고, 소기업·소상공인으로 더 좁히면 위반이다.
- "소기업·소상공인 확인서", "소기업·소상공인만 참가" 같은 기재를 찾는다.
- 판로지원법의 예외를 문서가 명시한 경우에는 위반이 아닐 수 있으므로 그 기재도 살핀다.""",

    "v16": """이 항목이 찾는 것: **추정가격 1억원 이상 ~ 고시금액 미만** 구간인데 **중소기업자
제한을 두지 않은** 경우. **기재가 없는 것이 위반이다.**
- 이 구간의 물품·용역은 중소기업자로 참가자격을 제한해야 한다.
- 참가자격에 중소기업(또는 소기업·소상공인) 관련 제한이 전혀 없으면 1이다.
- 판로지원법 예외를 문서가 명시했다면 제한이 없어도 위반이 아니다. 근거문구는 null.""",

    "v17": """이 항목이 찾는 것: **추정가격 1억원 미만** 물품·용역인데 참가자격을 **중소기업자로**
제한한 경우.
- 1억원 미만 구간은 소기업·소상공인(및 벤처·창업자)으로 제한해야 하는 구간이다. 중소기업
  전체로 열어 두면 소기업 보호 취지에 어긋난다.
- "중소기업기본법 제2조에 따른 중소기업" 기재가 참가자격에 있고 금액이 1억원 미만이면 1이다.""",

    "v18": """이 항목이 찾는 것: **추정가격 1억원 미만** 물품·용역인데 **소기업·소상공인 제한을
두지 않은** 경우. **기재가 없는 것이 위반이다.**
- 이 구간은 소기업·소상공인으로 참가자격을 제한해야 한다.
- 참가자격에 소기업·소상공인 관련 제한이 전혀 없으면 1이다.
- 판로지원법 예외를 문서가 명시했다면 위반이 아니다. 근거문구는 null.""",

    "v19": """이 항목이 찾는 것: 물품공급·기술지원 **확약서를 입찰 단계에서 요구**한 경우.
- 확약서는 계약 체결 시 제출하게 해야 하고, 입찰 참가 요건으로 삼으면 진입장벽이 된다.
- "입찰서 제출 마감일 전까지 보유하여야", "입찰 시 제출", "입찰 전 발급" 같은 기재가 있으면
  1이다. "계약 시 제출"만 요구하면 0이다.
- 표현이 다양하므로 확약서·협약서·동의서 등 명칭에 얽매이지 말고 **요구 시점**을 본다.""",

    "v20": """이 항목이 찾는 것: 소프트웨어 사업인데 **사업금액 구간에 맞는 중소 소프트웨어사업자
참여 제한을 기재하지 않은** 경우. **기재가 없는 것이 위반이다.**
- 사업금액 구간별로 참여 가능한 사업자 범위가 다르다: 20억원 미만 / 40억원 미만 /
  80억원 미만 / 80억원 이상.
- 먼저 이 공고가 소프트웨어 사업인지 판단한다. 이 판단이 이 항목의 거의 전부다 —
  소프트웨어 사업이 아니면 0이다. 판단 재료: 과업 내용(정보시스템 구축·유지관리,
  홈페이지·앱 개발, SW 도입), 메타의 정보화사업여부, 그리고 문서에 "소프트웨어사업자"·
  "SW사업"·"소프트웨어 기술자" 같은 표현이 나오는지.
- 소프트웨어 사업이면, 참가자격에 사업금액 구간에 맞는 중소 소프트웨어사업자 참여
  범위가 적혀 있어야 한다. 없으면 1이다. 근거문구는 null.""",

    "v21": """이 항목이 찾는 것: 공동수급체 구성원의 **최소 지분율을 법정 기준보다 낮게** 정한 경우.
- 공동이행방식은 구성원당 10% 이상, 주계약자관리방식은 5% 이상이어야 한다.
- "최소 지분율 ○% 이상"처럼 기준 미만의 지분율이 적혀 있으면 1이다.
- 공동도급을 허용하지 않는 공고이면 0이다.""",

    "v22": """이 항목이 찾는 것: **현장설명회·사업설명회 참석을 입찰 참가자격으로** 삼은 경우.
- 설명회 참석을 자격 요건으로 삼는 근거 조문은 삭제되었다. 참석 여부로 참가를 제한할 수 없다.
- 설명회 참석을 입찰 참가 요건으로 적었거나, 미참석·불참 업체의 입찰 참가나 제안서 제출을
  허용하지 않는다는 기재가 있으면 1이다.
- 설명회를 열되 "참석 여부와 관계없이 응찰 가능"이라고 밝혔으면 0이다.
- 이 항목은 계약방법이 협상에 의한 계약인 경우에만 적용한다.""",

    "v23": """이 항목이 찾는 것: 협상에 의한 계약(지방계약법 적용)에서 **설명회 일정과 공고기간**이
법정 기준에 어긋나는 경우.
- 공고기간은 입찰서 제출 마감일 전까지 법정 일수를 확보해야 하고, 제안요청 설명회는 그
  기간 안에서 업체가 준비할 수 있도록 잡혀야 한다.
- 문서에서 공고기간(공고일~마감일)과 설명회 일시를 찾아, 기간이 법정 일수에 못 미치거나
  설명회가 마감에 임박해 열리면 1이다.
- 이 항목은 계약방법이 협상에 의한 계약이고 적용계약법이 지방계약법인 경우에만 적용한다.""",

    "v24": """이 항목이 찾는 것: **공고서 본문의 내용과 나라장터 등록 메타가 서로 다른** 경우.
- 이 항목만은 메타와 문서를 **대조**하는 것이 판정이다. 다른 항목과 달리 메타가 비교 대상이다.
- 대조할 값: 예산·추정가격, 계약방법, 낙찰방법, 지역제한 여부와 제한 지역, 업종제한 여부와
  면허업종, 공고게시일자·개찰예정일자.
- 예: 본문의 추정가격이 50,000,000원인데 메타 입찰추정가격이 55,000,000이면 1이다.
  본문에 지역제한이 있는데 메타 지역제한여부가 N이어도 1이다.
- 금액·수량·날짜·품명은 익명화 대상이 아니므로 본문 값을 그대로 읽어 비교할 수 있다.""",
}


# 조문 본문은 공고당 접미 20,129 토큰 중 14,542(72%)를 혼자 먹었고, 그것이 120분 초과의
# 주범이다. 값은 아직 리더보드로 측정된 적이 없다. 항목표가 주는 '근거 조문 이름'과
# 아래 CRITERIA가 이미 판정 규칙을 문장으로 담고 있으므로 본문 없이 먼저 시간을 되찾고,
# 점수가 확인된 뒤에 LAW_MAX_PER_ITEM만 올려서 이 축을 따로 측정한다.
LAW_MAX_CHARS = 700           # 조문 1건당 본문 상한
LAW_MAX_PER_ITEM = 0          # 항목당 조문 수 상한 (0 = 본문 미사용)


def law_index() -> Dict[str, Any]:
    """model/law_index.json — 배포된 법령패키지에서 항목별 근거 조문을 미리 뽑아 둔 인덱스.

    항목표가 "항목→조문은 판정기준상 고정 매핑"이라고 못박으므로 검색이 아니라 조회다.
    BM25·임베딩 RAG는 검색 오차만 얹는다. scripts/build_law_index.py가 만든다.
    없으면 조용히 비활성화하고 조문 '이름'만 주던 이전 동작으로 돌아간다.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (MODEL_DIR, os.path.join(here, "model"), "model"):
        if not base:
            continue
        p = os.path.join(base, "law_index.json")
        if os.path.exists(p):
            try:
                idx = json.load(io.open(p, encoding="utf-8"))
                log(f"법령 인덱스 {p} ({len(idx)}항목)")
                return idx
            except Exception as e:
                log(f"법령 인덱스 로드 실패 {p}: {type(e).__name__}: {e}")
    log("법령 인덱스 없음 — 조문 이름만 제시한다")
    return {}


def law_text(idx: Dict[str, Any], v: str, law_key: str) -> str:
    """항목 v의 근거 조문 본문."""
    arts = ((idx.get(v) or {}).get(law_key)) or []
    out = []
    for a in arts[:LAW_MAX_PER_ITEM]:
        body = (a.get("본문") or "").strip()
        # 법제처 XML에서 온 CDATA 잔재. 조문 본문에 그대로 남으면 잡음이다.
        body = body.replace("]]>", "").replace("<![CDATA[", "")
        if not body:
            continue
        if len(body) > LAW_MAX_CHARS:
            body = body[:LAW_MAX_CHARS] + " …(이하 생략)"
        out.append(body)
    return "\n\n".join(out)


def group_schema(items: List[str]) -> Dict[str, Any]:
    """그룹에 속한 항목만 요구하는 JSON Schema. 배포 스키마와 같은 모양을 유지한다."""
    # "검토"를 required·properties 양쪽에서 맨 앞에 둔다. 구조화 디코딩은 선언 순서대로
    # 토큰을 강제하므로, 모델은 위반여부를 확정하기 전에 검토를 먼저 써야 한다.
    # 고정 모델의 chat_template은 enable_thinking이 기본 false이고 그때 빈 thought 채널을
    # 강제로 닫아 버린다(384~385줄). 즉 지금까지 우리는 추론 자리를 아예 안 준 셈이다.
    # 템플릿 인자를 건드리는 대신 스키마 안에 추론 자리를 만드는 쪽이 구조화 출력과
    # 충돌하지 않는다. docs/findings.md §21.
    think = THINK_MAX
    props = {
        v: {
            "type": "object",
            "additionalProperties": False,
            "required": (["검토"] if think else []) + ["위반여부", "근거문구"],
            "properties": {
                **({"검토": {"type": "string", "maxLength": think}} if think else {}),
                "위반여부": {"type": "integer", "enum": [0, 1]},
                # 배포 스키마는 2,000자를 허용하지만 제출은 500자 상한이고, 대회 안내도
                # "위반 부분만 좁게 인용하는 게 유리"라고 적는다. 출력 예산 안에 들어오도록
                # 스키마 단계에서 600자로 묶는다 — 잘린 JSON은 항목을 통째로 잃는다.
                # 배포 스키마는 2,000자를 허용하지만 제출은 500자 상한이고, 대회 안내도
                # "위반 부분만 좁게 인용하는 게 유리"라고 적는다. 출력 예산 안에 확실히
                # 들어오도록 400자로 묶는다 — 잘린 JSON은 그 항목을 통째로 잃는다.
                "근거문구": ({"type": "null"} if v in ABSENCE
                           else {"type": ["string", "null"], "maxLength": 400}),
            },
        }
        for v in items
    }
    return {"type": "object", "additionalProperties": False, "required": list(items), "properties": props}


# ===== 4. 프롬프트 =====
# 접두 캐시를 살리려면 공고마다 동일한 부분이 앞에 와야 한다.
# system(고정) → user[문서·메타](공고마다 고정) → user 끝[그룹 질문](그룹마다 다름)
SYSTEM = """당신은 공공 입찰공고의 법령 위반 여부를 점검한다.
주어진 공고문·첨부 문서와 나라장터 등록 메타를 읽고, 마지막에 지정된 항목들만 판정한다.

판정 기준
- 이 점검의 목적은 위반 소지가 있는 공고를 걸러서 담당자에게 넘기는 것이다. 확실한 위반만
  고르는 일이 아니다. 해당 항목이 다루는 종류의 제한이 문서에 나타나 있고 그것이 근거 조문과
  어긋날 여지가 있으면 1로 판정한다.
- 반대로 그 항목이 다루는 제한 자체가 문서에 없으면 0이다. 막연하게 1을 찍지는 않는다.
- 위반이 첨부 문서(과업지시서·규격서·제안요청서)에만 나타나는 항목이 있다. 공고문만 읽고
  없다고 넘기지 않는다.
- 나라장터 등록 메타는 참고 정보이지 판정 근거가 아니다. 등록값과 문서가 어긋나는 것이
  위반의 흔한 형태이므로("지역제한 없음"으로 등록됐는데 문서에는 지역제한이 있는 등),
  메타에 제한이 없다는 이유로 0을 주지 않는다. 판정은 문서를 보고 한다.

지켜야 할 것
1. 지정된 항목 전부에 답한다. 빈칸으로 두지 않는다.
2. 근거 문구는 반드시 주어진 문서에 그대로 있는 문장을 옮긴다. 요약하거나 고쳐 쓰지 않는다.
   원문에 없는 문구는 근거로 인정되지 않는다. 400자를 넘기지 않는다.
   위반에 해당하는 부분만 짧게 인용한다 — 한두 문장이면 충분하다.
3. '근거 없음' 표시가 붙은 항목은 있어야 할 기재가 없는 것이 위반이다. 인용할 원문이
   존재하지 않으므로 근거문구를 null로 둔다.
4. 지정되지 않은 항목은 출력하지 않는다.

문서의 익명화 표기 — 이 표기 자체가 판정 정보다
- `[지역:r1|단위=기초|광역=서울특별시]` 는 원문의 행정구역 이름을 가린 자리다.
  `단위`는 그 이름이 어느 행정 계층이었는지를 알려준다: 광역(시·도) > 기초(시·군·구) >
  읍면동 > 리 > 지번. 같은 문서의 r1, r2는 서로 다른 지역이다.
  따라서 "서울특별시 [지역:r1|단위=기초|광역=서울특별시] 내에 소재"는 서울특별시 안의
  특정 시·군·구를 뜻하며, 광역시·도가 아니라 기초자치단체 단위로 좁혀 제한한 것이다.
  반대로 "경기도 또는 서울특별시"처럼 광역 이름이 그대로 적혀 있으면 광역 단위 제한이다.
- `[수요기관(기초자치단체)|지역=...]`, `[수요기관(공공기관)]`, `[수요기관(국가기관)]` 등은
  발주기관의 종류를 뜻한다.
- 근거 문구로 인용할 때 이 표기를 풀어 쓰거나 지우지 말고 **원문 그대로** 옮긴다.
  고쳐 쓰면 원문 대조에 실패해 근거가 무효가 된다.

출력은 JSON 하나로만 낸다. 설명이나 머리말을 덧붙이지 않는다."""

# "검토" 필드를 쓸 때만 붙이는 지시. 축소 사다리가 이 필드를 끄면 이 문단도 사라져야
# 스키마와 지시가 어긋나지 않는다.
THINK_BLOCK = """

각 항목의 JSON은 "검토" → "위반여부" → "근거문구" 순서로 쓴다.
"검토"에는 결론을 내기 전에 확인한 것을 적는다 ({n}자 이내): 이 항목이 요구하는 조건은 무엇인지,
문서에서 그에 해당하는 기재를 찾았는지, 금액 구간·계약법·계약방법이 이 항목의 적용 대상인지.
여기서 따져 본 뒤에 "위반여부"를 정한다. 짧게 요점만 적는다."""


def system_prompt() -> str:
    return SYSTEM + (THINK_BLOCK.format(n=THINK_MAX) if THINK_MAX else "")


def build_prefix(rec: Dict[str, Any], max_chars: int) -> str:
    """공고마다 고정인 부분 — 6개 그룹 호출이 이 접두를 공유한다."""
    comp = format_completeness(rec)
    comp_block = f"[문서 제공 상태]\n{comp}\n\n" if comp else ""
    return (
        f"[공고 ID] {rec['id']}\n\n"
        f"[나라장터 입력 메타]\n{format_meta(rec)}\n\n"
        f"{comp_block}"
        f"[문서]\n{build_context(rec, max_chars)}\n"
    )


def build_question(name: str, items: List[str], tbl: Dict[str, Dict[str, Any]],
                   meta: Dict[str, Any], idx: Optional[Dict[str, Any]] = None) -> str:
    """그룹별 질문 — 항목 정의와 근거 조문 본문을 함께 준다.

    근거 조문은 공고의 적용계약법에 맞는 쪽만 넣는다. 항목당 1회 호출이므로 그 항목치
    조문 본문(1,400자 × 2건)만 들어가면 되고, 실측 프롬프트 중앙값이 9,800 토큰이라
    예산 36,864에 여유가 크다. 24항목을 한꺼번에 물던 시절에는 조문 본문 전체가
    22,000 토큰이라 넣을 수 없었다 — 분할이 이 축을 열었다. docs/findings.md §17.
    """
    law_key = "지방계약법" if meta.get("적용계약법") == "지방계약법" else "국가계약법"
    lines, bodies, crits = [], [], []
    for v in items:
        it = tbl[v]
        tag = "  [근거 없음 — 근거문구 null]" if it["부재탐지"] else ""
        note = f"\n    비고: {it['비고']}" if it.get("비고") else ""
        law = it.get(law_key) or ""
        law_line = f"\n    근거 조문({law_key}): {law}" if law else ""
        lines.append(f"- {v}: {it['항목명']}{tag}{law_line}{note}")
        crit = CRITERIA.get(v) if USE_CRITERIA else None
        if crit:
            # 남발 항목에만 정밀도 압력을 건다. 강한 항목(v3·v14·v20·v21)에 같이 걸면
            # 재현율이 깎여 순증이 사라진다 — N에서 실측했다.
            extra = STRICT_NOTE if v in STRICT else ""
            crits.append(f"[{v} 판정 기준]\n{crit}{extra}")
        body = law_text(idx, v, law_key) if idx else ""
        if body:
            bodies.append(f"[{v}의 근거 조문 본문]\n{body}")

    keys = ", ".join(f'"{v}"' for v in items)
    crit_block = ("\n\n" + "\n\n".join(crits)) if crits else ""
    law_block = ""
    if bodies:
        law_block = "\n\n[근거 조문 전문 — 판정 기준은 이 조문이다]\n" + "\n\n".join(bodies)
    return (
        f"\n[이번에 판정할 항목 — {name}]\n"
        + "\n".join(lines)
        + crit_block
        + law_block
        + f"\n\n위 {len(items)}개 항목만 판정한다. JSON 키는 {keys}이고, "
        + '각 값은 {"검토": 문자열, "위반여부": 0 또는 1, "근거문구": 문자열 또는 null}이다.\n'
    )


def build_messages(prefix: str, question: str) -> List[Dict[str, str]]:
    return [{"role": "system", "content": system_prompt()},
            {"role": "user", "content": prefix + question}]


# ===== 5. 러너 =====
class VLLMRunner:
    def __init__(self, model_dir: str = MODEL_DIR, quant: Optional[str] = QUANT,
                 seed: int = SEED, gpu_mem: float = 0.92, tp: int = 1):
        t0 = time.time()
        import vllm
        from vllm import LLM, SamplingParams
        from vllm.sampling_params import StructuredOutputsParams

        self._SamplingParams = SamplingParams
        self._StructuredOutputsParams = StructuredOutputsParams
        self.seed = seed

        log(f"vllm {vllm.__version__} · 모델 {model_dir} · quant={quant} · max_model_len={MAX_MODEL_LEN}")
        kw = dict(model=model_dir, tokenizer=model_dir, max_model_len=MAX_MODEL_LEN,
                  gpu_memory_utilization=gpu_mem, seed=seed, tensor_parallel_size=tp, dtype="auto")
        if quant:
            kw["quantization"] = quant
        try:
            # 같은 공고의 그룹 호출들이 접두를 공유하므로 prefill을 한 번만 계산하게 한다.
            self.llm = LLM(enable_prefix_caching=True, **kw)
        except TypeError as e:
            log(f"enable_prefix_caching 미지원 → 기본값으로 로드: {e}")
            self.llm = LLM(**kw)
        self.tok = self.llm.get_tokenizer()
        self.load_seconds = time.time() - t0

    def sampling(self, schema: Dict[str, Any], max_tokens: int):
        return self._SamplingParams(
            temperature=0.0, max_tokens=max_tokens, seed=self.seed,
            structured_outputs=self._StructuredOutputsParams(json=schema, disable_any_whitespace=True),
        )

    def count_tokens(self, messages: List[Dict[str, str]]) -> int:
        try:
            ids = self.tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=True)
            if hasattr(ids, "keys") and "input_ids" in ids:
                ids = ids["input_ids"]
            return len(ids)
        except Exception:
            return len(self.tok.encode("\n".join(m["content"] for m in messages)))

    def chat(self, batch: List[List[Dict[str, str]]], params: List[Any]) -> List[str]:
        outs = self.llm.chat(batch, sampling_params=params, use_tqdm=False)
        return [o.outputs[0].text if o.outputs else "" for o in outs]


class MockRunner:
    load_seconds = 0.0

    def __init__(self, **_):
        pass

    def sampling(self, schema: Dict[str, Any], max_tokens: int):
        return schema

    # 글자수//2는 한국어에서 실제보다 20% 적게 센다. mock의 존재 이유가 예산 초과를
    # 미리 잡는 것인데, 적게 세면 그 일을 못 한다 — 실제로 "예산 축소 0건"을 찍고도
    # 실측으로는 33/200건이 깎이는 구성을 통과시켰다. dev 200건 프롬프트를 고정 모델
    # 토크나이저로 세어 나온 실측값이 1.60자/토큰이다.
    CHARS_PER_TOKEN = 1.60

    def count_tokens(self, messages: List[Dict[str, str]]) -> int:
        return int(sum(len(m["content"]) for m in messages) / self.CHARS_PER_TOKEN)

    def chat(self, batch: List[List[Dict[str, str]]], params: List[Any]) -> List[str]:
        out = []
        for schema in params:
            keys = schema["required"] if isinstance(schema, dict) and "required" in schema else []
            out.append(json.dumps({k: {"위반여부": 0, "근거문구": None} for k in keys}, ensure_ascii=False))
        return out


def fit_prefix(rec: Dict[str, Any], longest_question: str, runner, max_chars: int,
               budget: int) -> Tuple[str, int, int]:
    """가장 긴 그룹 질문 기준으로 접두 길이를 맞춘다 — 6개 호출이 같은 접두를 써야 캐시가 산다."""
    while True:
        prefix = build_prefix(rec, max_chars)
        n = runner.count_tokens(build_messages(prefix, longest_question))
        if n <= budget or max_chars <= MIN_MAX_CHARS:
            return prefix, n, max_chars
        max_chars = max(MIN_MAX_CHARS, int(max_chars * min(0.85, budget / n * 0.95)))


def run_chunk(runner, batch, params) -> List[str]:
    try:
        return runner.chat(batch, params)
    except Exception as e:
        log(f"  ! 청크({len(batch)}건) 실패 → 건 단위 재시도: {type(e).__name__}: {str(e)[:160]}")
    outs = []
    for m, p in zip(batch, params):
        try:
            outs.append(runner.chat([m], [p])[0])
        except Exception as e:
            log(f"  ! 건 단위 실패 → 빈 출력: {type(e).__name__}: {str(e)[:160]}")
            outs.append("")
    return outs


# ===== 6. 파싱·게이트·후처리 =====
FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S)


def extract_json(text: str) -> Optional[Any]:
    text = (text or "").strip()
    if not text:
        return None
    for cand in (text, *(m.group(1) for m in FENCE.finditer(text))):
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            pass
    i, j = text.find("{"), text.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(text[i:j + 1])
        except json.JSONDecodeError:
            return None
    return None


def parse_group(text: str, items: List[str]) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """그룹 출력에서 해당 항목만 뽑는다. 빠진 항목 수를 함께 반환한다."""
    obj = extract_json(text)
    if isinstance(obj, dict) and isinstance(obj.get("판정"), dict):
        obj = obj["판정"]
    out, missing = {}, 0
    for v in items:
        raw = obj.get(v) if isinstance(obj, dict) else None
        if not isinstance(raw, dict):
            missing += 1
            out[v] = {"위반여부": 0, "근거문구": None}
            continue
        hit = raw.get("위반여부", raw.get("violation", 0))
        if isinstance(hit, bool):
            hit = int(hit)
        if isinstance(hit, str):
            hit = 1 if hit.strip() in ("1", "위반", "true", "True") else 0
        if hit not in (0, 1):
            hit = 1 if hit else 0
        ev = raw.get("근거문구", raw.get("evidence"))
        if ev is not None and not isinstance(ev, str):
            ev = str(ev)
        out[v] = {"위반여부": int(hit), "근거문구": ev}
    return out, missing


# 전제조건 게이트 — 제출본 A와 동일. dev 200건 실측상 정답 양성 손실 0건.
# A와 다른 점: 호출 **전에** 적용해서, 전부 걸리는 그룹은 아예 묻지 않는다.
GOSI_AMOUNT = 230_000_000
ONE_EOK = 100_000_000
AMOUNT_FIELDS = ("입찰추정가격", "배정예산금액")


def _amounts(meta: Dict[str, Any]) -> List[float]:
    return [float(meta[k]) for k in AMOUNT_FIELDS if isinstance(meta.get(k), (int, float))]


def _in_band(meta: Dict[str, Any], lo: Optional[float], hi: Optional[float]) -> bool:
    amounts = _amounts(meta)
    if not amounts:
        return True
    return any((lo is None or a >= lo) and (hi is None or a < hi) for a in amounts)


def _is_negotiated(meta: Dict[str, Any]) -> bool:
    return "협상" in f"{meta.get('낙찰방법', '')}{meta.get('계약방법', '')}"


def _has_item_code(m: Dict[str, Any]) -> bool:
    """나라장터에 세부품명번호가 등록돼 있는가.

    메타의 `세부품명번호목록`은 "잡지[5510150601]" 꼴이라 대괄호 안 10자리를 뽑는다.
    (이걸 콤마 분리로 읽으면 한 건도 매칭되지 않는다 — 예전에 이 조인이 "함정"으로
    기록된 것이 실은 이 파싱 실수였다.)
    """
    return bool(_CODE_RE.findall(str(m.get("세부품명번호목록") or "")))


GATES = {
    # v10·v11 — 중기간 경쟁제품 관련 부재탐지.
    #
    # dev 200건 실측: 이 두 항목의 양성 13건(v10 7 + v11 6)이 **전부** 세부품명번호가
    # 등록돼 있지 않다. 코드가 있는 공고는 78건인데 그중 양성은 0건이다. 우연이라면
    # 13건 중 5건은 코드가 있어야 한다(78/200 = 39%); 관측 0건은 p ≈ 0.003이다.
    #
    # 기전도 그럴듯하다: 나라장터에 품명이 등록되면 그 품목이 경쟁제품인지가 시스템에서
    # 확인되고 직생확인서·중소기업 참가제한이 자동으로 붙는다. 등록이 없는 공고,
    # 즉 품목을 제대로 분류하지 않은 공고에 이 위반이 숨는다.
    #
    # 스윕의 실제 예측에 걸어 본 결과(추정 F1): v10 0.036 -> 0.250, v11 0.044 -> 0.120.
    # 모델은 품명만 보고 "경쟁제품에 해당할 가능성이 높으나"로 단정해 오탐을 내는데,
    # 이 게이트가 그 경로를 막는다.
    "v10": lambda m: not _has_item_code(m),
    "v11": lambda m: not _has_item_code(m),
    "v2":  lambda m: _in_band(m, None, GOSI_AMOUNT),
    "v5":  lambda m: _in_band(m, GOSI_AMOUNT, None),
    "v14": lambda m: _in_band(m, GOSI_AMOUNT, None),
    "v15": lambda m: _in_band(m, ONE_EOK, GOSI_AMOUNT),
    "v16": lambda m: _in_band(m, ONE_EOK, GOSI_AMOUNT),
    "v17": lambda m: _in_band(m, None, ONE_EOK),
    "v18": lambda m: _in_band(m, None, ONE_EOK),
    "v22": _is_negotiated,
    "v23": lambda m: _is_negotiated(m) and m.get("적용계약법") == "지방계약법",
}


def gate_passes(v: str, meta: Dict[str, Any]) -> bool:
    ok = GATES.get(v)
    if ok is None:
        return True
    try:
        return bool(ok(meta))
    except (TypeError, ValueError):
        return True     # meta가 예상 밖이면 게이트를 걸지 않는다


def live_items(items: List[str], meta: Dict[str, Any]) -> List[str]:
    """그룹에서 전제조건이 살아 있는 항목만.

    전부 걸리면 그 그룹은 묻지 않는다. 다만 실제로 이런 일은 드물다 — 24항목 중 게이트가
    있는 건 9개뿐이고, 금액 구간 게이트는 서로 배타적이라 어느 구간이든 하나는 살아남는다.
    호출 절약은 이 경로가 아니라 계획 단계(PLANS) 조정에서 나온다.
    """
    return [v for v in items if gate_passes(v, meta)]


def clean_evidence(ev: Optional[str], src: str) -> str:
    if not ev:
        return ""
    ev = unicodedata.normalize("NFC", ev).replace("\r", "").strip()
    if not ev or ev[0] in "=+@":
        return ""
    ev = ev[:EVIDENCE_MAX]
    return ev if ev in src else ""


def finalize(judgment: Dict[str, Dict[str, Any]], rec: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    src = unicodedata.normalize("NFC", full_text(rec))
    out = {}
    for v in ITEMS:
        cell = judgment.get(v) or {"위반여부": 0, "근거문구": None}
        hit = 1 if cell.get("위반여부") == 1 else 0
        if hit and not gate_passes(v, rec.get("meta") or {}):
            hit = 0                       # 호출 후에도 한 번 더 — 그룹이 다른 항목을 흘렸을 때 대비
        ev = "" if (hit == 0 or v in ABSENCE) else clean_evidence(cell.get("근거문구"), src)
        # 근거를 원문에서 못 댔으면 지어낸 판정으로 본다 — **남발 항목에 한해서만**.
        # N은 이 규칙을 전 항목에 걸었고, 그 때문에 v20이 1.000에서 0.506으로,
        # v21이 1.000에서 0.800으로 떨어졌다. 오탐이 없는 항목에서는 순손실이다.
        if hit and v in STRICT and v not in ABSENCE and not ev:
            hit = 0
            ev = ""
        out[v] = {"위반여부": hit, "근거문구": ev}
    return out


def flush_csv(recs: List[Dict[str, Any]], judgments: Dict[str, Dict[str, Dict[str, Any]]],
              out_path: str) -> None:
    """지금까지의 판정으로 **완전한** 제출 파일을 덮어쓴다.

    아직 돌지 않은 공고도 전항목 0으로 채워지므로 파일은 언제나 49열 × 전체 행이다.
    2026-08-28 제출은 120분을 넘겨 프로세스가 끊겼고, 결과 파일이 없어 통째로 실격됐다
    (0.33을 이미 확보한 상태였는데 0을 받았다). 부분 결과라도 남았다면 점수는 나왔다.
    """
    rows = []
    for rec in recs:
        try:
            fin = finalize(judgments[rec["id"]], rec)
        except Exception:
            fin = {v: {"위반여부": 0, "근거문구": ""} for v in ITEMS}
        rows.append(to_row(rec["id"], fin))
    write_csv(rows, out_path)


def to_row(rec_id: str, judgment: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    row = {"id": rec_id}
    for i, v in enumerate(ITEMS, 1):
        row[v] = judgment[v]["위반여부"]
        row[f"e{i}"] = judgment[v]["근거문구"]
    return row


# ===== 7. 저장·자가검증 =====
def write_csv(rows: List[Dict[str, Any]], path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: unicodedata.normalize("NFC", str(r[k])) for k in COLUMNS})


def validate_csv(path: str, expected_ids: List[str]) -> List[str]:
    errs: List[str] = []
    with io.open(path, "r", encoding="utf-8", newline="") as f:
        rd = csv.reader(f)
        header = next(rd, None)
        rows = list(rd)
    if header != COLUMNS:
        errs.append(f"헤더 불일치: {len(header or [])}열 (기대 {len(COLUMNS)})")
        return errs
    if len(rows) != len(expected_ids):
        errs.append(f"행 수 {len(rows)} ≠ 입력 {len(expected_ids)}")
    ids = [r[0] for r in rows]
    if len(set(ids)) != len(ids):
        errs.append("id 중복")
    if set(ids) != set(expected_ids):
        errs.append(f"id 집합 불일치 (누락 {len(set(expected_ids) - set(ids))})")
    absence_idx = {COLUMNS.index("e" + v[1:]) for v in ABSENCE}
    for r in rows:
        if len(r) != len(COLUMNS):
            errs.append(f"{r[0]}: 열 수 {len(r)}")
            continue
        if any(x not in ("0", "1") for x in r[1:25]):
            errs.append(f"{r[0]}: 위반여부에 0/1 아닌 값")
        if any(len(x) > EVIDENCE_MAX for x in r[25:]):
            errs.append(f"{r[0]}: 근거문구 {EVIDENCE_MAX}자 초과")
        if any(r[j] for j in absence_idx):
            errs.append(f"{r[0]}: 부재탐지 항목에 근거문구")
        if any(x.startswith(("=", "+", "@")) for x in r[25:]):
            errs.append(f"{r[0]}: 수식 접두 근거문구")
    return errs


# ===== 8. 실행 =====
def run(input_path: str, out_path: str, runner_cls, limit: Optional[int], chunk: int,
        max_chars: int, data_dir: str, **runner_kw) -> Dict[str, Any]:
    t_all = time.time()
    recs = list(iter_records(input_path, limit=limit))
    log(f"입력 {len(recs)}건 ← {input_path}")
    if not recs:
        write_csv([], out_path)
        return {"건수": 0}

    tbl = item_table(data_dir)
    lawidx = law_index()
    runner = runner_cls(**runner_kw)
    log(f"모델 로드 {runner.load_seconds:.1f}s")

    schema_cache: Dict[Tuple[str, ...], Dict[str, Any]] = {}

    def schema_for(items: List[str]) -> Dict[str, Any]:
        key = tuple(items)
        if key not in schema_cache:
            schema_cache[key] = group_schema(items)
        return schema_cache[key]

    # 접두 예산 = 컨텍스트 - 지금 계획에서 가장 큰 그룹의 출력 예산.
    # 24항목 기준으로 8,192를 통째로 빼면 항목당 호출(그룹 1개, 860토큰)에서 접두가
    # 7,000토큰 넘게 헛되이 깎인다. 44,000자 접두의 실측 최대가 26,407이라 그 차이가
    # 문서를 잃고 안 잃고를 가른다. 계획은 청크 안에서 고정이므로 접두 캐시도 유지된다.
    def plan_budget(plan: List[Tuple[str, List[str]]]) -> int:
        return MAX_MODEL_LEN - group_max_tokens(max(len(its) for _, its in plan))

    judgments: Dict[str, Dict[str, Dict[str, Any]]] = {
        r["id"]: {v: {"위반여부": 0, "근거문구": None} for v in ITEMS} for r in recs
    }
    t_inf = time.time()
    cur_chars, shrunk, ntok = max_chars, 0, []
    cur_plan = 0
    cur_level = 0
    set_level(0)
    last_flush = time.time()
    n_calls = n_skipped = n_missing = 0
    plan_calls = Counter()

    for s in range(0, len(recs), chunk):
        part = recs[s:s + chunk]
        plan = PLANS[cur_plan]
        budget = plan_budget(plan)
        batch, params, tasks = [], [], []
        for rec in part:
            meta = rec.get("meta") or {}
            groups = [(name, live_items(items, meta)) for name, items in plan]
            groups = [(name, its) for name, its in groups if its]
            n_skipped += len(plan) - len(groups)
            if not groups:
                # 여기 걸리는 일은 없어야 하지만, 공고당 최소 1회 호출은 제출 요건이다.
                groups = [plan[-1]]
                n_skipped -= 1

            # 같은 공고의 그룹 호출들이 같은 접두를 쓰도록, 가장 긴 질문 기준으로 맞춘다.
            longest = max((build_question(n, i, tbl, meta, lawidx) for n, i in groups), key=len)
            prefix, n, mc = fit_prefix(rec, longest, runner, cur_chars, budget)
            ntok.append(n)
            shrunk += int(mc < max_chars)

            for name, its in groups:
                batch.append(build_messages(prefix, build_question(name, its, tbl, meta, lawidx)))
                params.append(runner.sampling(schema_for(its), group_max_tokens(len(its))))
                tasks.append((rec["id"], its))

        texts = run_chunk(runner, batch, params)
        n_calls += len(texts)
        plan_calls[cur_plan] += len(texts)
        for (rid, its), text in zip(tasks, texts):
            parsed, missing = parse_group(text, its)
            n_missing += missing
            judgments[rid].update(parsed)

        done = s + len(part)
        elapsed = time.time() - t_inf
        # 중간 저장 — 서버가 시간 초과로 프로세스를 끊어도 49열 × 전체 행이 이미 디스크에
        # 있다. 아직 못 돈 공고는 전항목 0으로 채워지므로 파일은 항상 제출 규격을 만족한다.
        # 2026-08-28 제출이 120분을 넘겨 '제출 오류'로 통째로 날아갔다. 그때 부분 결과라도
        # 남았다면 점수는 나왔다. docs/findings.md §25.
        if time.time() - last_flush > FLUSH_EVERY:
            flush_csv(recs, judgments, out_path)
            last_flush = time.time()
        remaining = len(recs) - done
        if remaining:
            projected = elapsed / done * remaining
            left = DEADLINE - time.time()
            if projected > left:
                # 사다리를 한 칸 내린다. 접미·디코드를 직접 깎는 단계가 먼저다.
                if cur_level < len(LEVELS) - 1:
                    cur_level += 1
                    set_level(cur_level)
                    schema_cache.clear()
                    lv = LEVELS[cur_level]
                    if lv["chars"] < cur_chars:
                        cur_chars = lv["chars"]
                    log(f"  [시간] 남은 {remaining}건 예상 {projected:.0f}s > 여유 {left:.0f}s"
                        f" → 축소 단계 {cur_level} ({lv['설명']})")
                elif cur_plan < len(PLANS) - 1:
                    cur_plan += 1
                    log(f"  [시간] 예상 {projected:.0f}s > 여유 {left:.0f}s"
                        f" → 그룹 {len(PLANS[cur_plan])}개로 병합")
                elif cur_chars > MIN_MAX_CHARS:
                    factor = max(0.35, left / projected) if projected > 0 else 0.35
                    cur_chars = max(MIN_MAX_CHARS, int(cur_chars * factor))
                    log(f"  [시간] 예상 {projected:.0f}s > 여유 {left:.0f}s"
                        f" → max_chars {cur_chars:,}로 축소")
            elif projected < left * 0.5 and cur_level > 0:
                # 여유가 넉넉하다 — 깎은 순서의 역순으로 되돌린다.
                cur_level -= 1
                set_level(cur_level)
                schema_cache.clear()
                cur_chars = min(max_chars, LEVELS[cur_level]["chars"])
                log(f"  [시간] 여유 {left:.0f}s → 축소 단계 {cur_level}로 복원")
        log(f"  {done}/{len(recs)}건 · 호출 {n_calls}회 · 단계 {cur_level} · 계획 {cur_plan} … "
            f"{elapsed:.0f}s (총 {time.time() - T_START:.0f}s)")

    inf_seconds = time.time() - t_inf
    log(f"접두 토큰 중앙값 {sorted(ntok)[len(ntok) // 2]:,} · 최대 {max(ntok):,} · 예산 축소 {shrunk}건")

    rows, ev_kept = [], 0
    for rec in recs:
        try:
            final = finalize(judgments[rec["id"]], rec)
        except Exception as e:
            log(f"  ! {rec['id']} 후처리 실패 → 전항목 0: {type(e).__name__}: {e}")
            final = {v: {"위반여부": 0, "근거문구": ""} for v in ITEMS}
        ev_kept += sum(1 for v in ITEMS if final[v]["근거문구"])
        rows.append(to_row(rec["id"], final))
    assert len(rows) == len(recs)

    write_csv(rows, out_path)
    errs = validate_csv(out_path, [r["id"] for r in recs])
    report = {
        "건수": len(recs), "모델로드_s": round(runner.load_seconds, 1), "추론_s": round(inf_seconds, 1),
        "건당_s": round(inf_seconds / len(recs), 2), "전체_s": round(time.time() - t_all, 1),
        "LLM호출": n_calls, "건당호출": round(n_calls / len(recs), 2),
        "계획별_호출": {f"그룹{len(PLANS[i])}개": c for i, c in sorted(plan_calls.items())},
        "게이트로_생략한_그룹": n_skipped, "파싱누락_항목": n_missing,
        "근거_유지": ev_kept, "출력": out_path, "자가검증": "PASS" if not errs else errs,
    }
    log(json.dumps(report, ensure_ascii=False))
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="항목 그룹별 분할 호출 변형")
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--output-dir", default=OUTPUT_DIR)
    ap.add_argument("--input", default=None, help="기본 = <data-dir>/test.jsonl.gz")
    ap.add_argument("--model-dir", default=MODEL_DIR)
    ap.add_argument("--quantization", default=os.environ.get("PPS_QUANT", QUANT))
    ap.add_argument("--gpu-mem", type=float, default=0.92)
    ap.add_argument("--tp", type=int, default=1)
    ap.add_argument("--chunk", type=int, default=16,
                    help="한 번에 처리할 공고 수. 공고당 최대 6회 호출이므로 A(64)보다 작게 잡는다")
    ap.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--mock", action="store_true")
    a = ap.parse_args()

    input_path = a.input or os.path.join(a.data_dir, "test.jsonl.gz")
    out_path = os.path.join(a.output_dir, "submission.csv")
    quant = None if str(a.quantization).lower() in ("none", "") else a.quantization
    runner_kw = {} if a.mock else dict(model_dir=a.model_dir, quant=quant, seed=SEED,
                                       gpu_mem=a.gpu_mem, tp=a.tp)
    report = run(input_path, out_path, MockRunner if a.mock else VLLMRunner,
                 limit=a.limit, chunk=a.chunk, max_chars=a.max_chars, data_dir=a.data_dir, **runner_kw)
    return 0 if report.get("자가검증") in ("PASS", None) else 1


if __name__ == "__main__":
    sys.exit(main())
