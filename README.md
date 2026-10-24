# procurement-compliance-llm

An LLM pipeline that reads a Korean public bid notice and flags 24 kinds of legal violation, quoting the exact sentence that supports each flag.

This is our team's code for the DACON competition [나라장터 자체입찰 공고 법령 위반사항 모니터링 AI 경진대회](https://dacon.io/competitions/official/236754) (DACON 236754, 2026-08-26 to 2026-09-30). It was hosted by the Ministry of the Interior and Safety and NIA, organized by the Public Procurement Service, and operated by DACON.

**Result: 5th on the private leaderboard (Macro F1 0.77455). The team advanced to the final round.**

This repository contains code only. None of the competition data is included (see [Data](#data)).

## The task

Each input record is one bid notice from KONEPS (나라장터), Korea's public e-procurement system. A record holds the notice text, its attachments (specifications, statements of work, RFPs), and 21 registered metadata fields such as contract law, contract method, estimated price, and region and license restrictions. For each of 24 review items the pipeline outputs:

- `v1..v24`: whether the notice violates the rule (0/1);
- `e1..e24`: the evidence, which must be a **verbatim substring** of the provided document text (at most 500 characters). A summarized or rewritten quote is automatically invalid.

Items 1–23 check the notice against the Act on Contracts to Which the State Is a Party, the local-government contract act, the SME product procurement act, and the Software Promotion Act. Examples: restricting bidders to particular institutions, requiring past performance below the statutory threshold, region restrictions above the allowed amount, naming a specific manufacturer or model, and company-size restrictions that do not match the price band. Item 24 checks whether the notice text disagrees with the registered metadata. Five items (10, 11, 16, 18, 20) are absence checks: the violation is that a required clause is missing, so they have no evidence quote.

The leaderboard metric is Macro F1: the F1 of the positive class for each of the 24 items, averaged. The final round re-ran the code for reproduction and also graded the evidence quotes (80% quantitative, 20% qualitative).

## Constraints

- **Fixed model**: `google/gemma-4-26B-A4B-it`, loaded with the vLLM offline API on one L40S (about 44.7 GiB usable, so it had to be int8 weight-only quantized). An auxiliary `BAAI/bge-m3` embedding model was also provided.
- **No fine-tuning** (no LoRA or adapters), and no participant-trained model weights may make the decision. That rules out classifiers, regressors, and extra embedding models.
- **No internet at inference**, and no external LLM or API calls from the submitted code. External LLMs were allowed only for generating labels, with competition material as the only input.
- **2-hour budget** for the whole inference run, model loading included, on 1,853 test notices. One submission per day.
- At least one real call to the fixed LLM per notice, and no information shared across notices.

## Approach

All numbers below come from our working notes during the competition. "dev" is the organizers' labeled set of 200 notices, with only 5–8 positives per item.

**Grouped prompts per notice.** Each notice becomes one shared prefix: metadata, document-availability status, and documents ordered notice first, then attachments. Questions for a group of items are appended to that prefix. vLLM prefix caching computes the expensive prefill once per notice. On the leaderboard, one 24-item call scored 0.2091, 6 item groups scored 0.3041, and per-item calls scored 0.3318. The grouped version was also *faster* than the single call, because many short requests batch better under continuous batching. In later structural experiments on dev, judging *families* of related items together (3–6 groups, so that mutually exclusive items such as v14/v16 or v15/v17 are seen side by side) was the one structural change that moved the score clearly beyond run-to-run noise: per-item 0.543 versus 6-group 0.612 dev Macro F1, at the same speed.

**Structured output with a reasoning slot.** Decoding is constrained to a JSON schema whose first field is a short `검토` (review) note, written before `위반여부` (violation) and `근거문구` (evidence). Because the grammar fixes the field order, the model writes its check before it commits to a label. This also avoids the conflict between the model's thinking channel and the grammar.

**Verbatim-substring evidence check.** Every quote is NFC-normalized, cut to 500 characters, and checked against the notice text. A quote that is not a real substring, or that starts with a spreadsheet formula character (`=`, `+`, `@`), is dropped. For the items that tend to over-fire, a violation with no valid quote is reset to 0. Absence items always get an empty quote. `scripts/validate_submission.py` repeats the same checks on the output CSV.

**Per-item gating tuned for precision.** On dev, false positives far outnumbered misses: one version had 109 false positives against 24 misses, about 4.5:1. For a stretch of the competition, removing a false positive was therefore worth roughly 4.5 times as much F1 as recovering a miss. The pipeline uses these levers:

- Precondition gates built from objective metadata (amount bands around the 230M-won threshold and 100M won, negotiated contracts, local-government law). They reset a violation to 0 when the item cannot apply. On dev, none of the gates removed a true positive.
- A stricter "quote it or it's 0" instruction applied only to items that over-fired. A global precision prompt helped those items but hurt the others by about as much, because the right fix differs per item.
- In later versions, for many items the LLM only extracts facts (amounts, qualification sentences, whether the product is on the SME competition list), and a code decision table based on the organizers' published criteria makes the decision.

We also learned where precision tuning stops paying. Once the prediction count was low, a single change that cut 26% of positives lowered the leaderboard score. After that, well-grounded changes that turned items *on* were the ones that kept improving it.

**Self-labeling part of the 20,000 unlabeled notices with frontier LLMs.** dev became saturated: dev replay scores rose by about 0.06 while the leaderboard stayed between 0.720 and 0.728. So we built validation sets from the unlabeled pool:

- a 650-notice natural sample;
- a 480-notice sample enriched for rare items by keyword and metadata filters (not chosen by our own predictions);
- about 1,000 near-duplicate "twins" of dev notices, whose dev labels were propagated only when strict checks passed.

Three labelers (GPT-6-SOL through the Codex CLI, Claude Opus 5.5, and Gemini 3.1 Pro on Vertex AI) ran with web search off and with only competition material as input. Each labeler first labeled dev blind, to measure per-item agreement with the organizers' labels. Only items where a labeler reached F1 ≥ 0.8 (13 of 24) were used for scoring. These labels were used only to compare variants. They never went into the submitted code. The labeling code and prompts are in `scripts/` because the rules required label generation to be reproducible.

**bge-m3 retrieval (tried, not adopted).** We built two retrieval variants from dev with the provided bge-m3 model: similar-notice few-shot examples, and per-item hint sentences. Each gained about +0.035 on dev over the plain per-item baseline. That is at the edge of measurement noise, and the gain disappeared on top of family grouping. The final pipeline does not use the embedding model. The bank builders are `scripts/build_example_bank.py` and `scripts/build_evid_bank.py`.

**Paired bootstrap tests on dev.** Resampling the 200 dev notices 1,000 times gave a 95% confidence interval of about ±0.05 for dev Macro F1. Re-running the same code on a different GPU moved the score by up to ±0.02. We therefore compared variants pairwise on the same bootstrap resamples (`scripts/compare_variants.py`). Several "improvements" from picking the best of about 40 dev variants turned out to be selection bias: they transferred only about 25% of their dev gain to the leaderboard. Post-processing changes were measured by *replaying* saved GPU outputs through the new code. The replay matched real runs exactly, so code-only changes could be scored without the GPU.

Leaderboard path, from our notes: 0.2091 (early single-call submission) → 0.6822 (9/11) → 0.7275 (9/22) → 0.7511 (9/27) → **0.77455 final private, 5th place**.

## Repository layout

```
submit/            An early submission: the official DACON baseline script with our additions
                   (precondition gates, a runtime time guard, a 20,000-char document budget)
submit_strict/     A later submission ("J"): grouped / per-item prompt plans, per-item judging
                   criteria, the review field in the schema, strict mode for over-firing items,
                   a fallback ladder that degrades gracefully under time pressure, checkpointed CSV writes
scripts/           Labeling (label_llm*.py, run_*labels*), scoring (score*.py, compare_variants.py),
                   replay and analysis, submission auditing (audit_zip.py, validate_submission.py),
                   packaging (package.py), RunPod helpers (pod_*.sh)
src/orca/          Package placeholder
docs/competition.md  Competition rules, environment and the organizers' Q&A answers (Korean)
```

What is not included: the competition data, our LLM-generated labels and GPU output dumps, and the experiment variants (`variants/<name>/script.py`), which include the final leaderboard script. Many analysis scripts load those variants and dumps, so they are kept as a record of the method and will not run as-is. In this public copy, a few example phrases and amounts in the per-item criteria of `submit_strict/script.py` matched dev evidence word for word, so they were replaced with `○○` placeholders. The GCP project ID and machine-specific paths now come from environment variables (`VERTEX_PROJECT`, `WF_SCRATCH`, `WF_JOURNAL`).

## How to run

The evaluation server's path contract is mimicked with environment variables:

```bash
PPS_DATA_DIR=data/raw/data \
PPS_OUTPUT_DIR=output \
PPS_MODEL_DIR=/path/to/gemma-4-26B-A4B-it \
PPS_EMBED_DIR=/path/to/bge-m3 \
python submit_strict/script.py --input data/raw/dev.jsonl.gz
```

`PPS_DATA_DIR` must contain `항목표.json` and `정답스키마_디코딩.json`. Without `--input`, the script reads `$PPS_DATA_DIR/test.jsonl.gz`.

To check the whole flow without a model (the competition data is still needed):

```bash
python submit_strict/script.py --mock --input data/raw/dev.jsonl.gz
```

Score locally against the dev labels (Macro F1 over 200 notices):

```bash
python scripts/score.py output/submission.csv data/raw/dev_labels.csv --per-item
```

Package a submission zip:

```bash
python scripts/package.py --src submit_strict    # -> submit_strict.zip
```

Requirements: Python 3.12 with `vllm==0.26.0`, `torch==2.11.0`, and `transformers==5.14.1` (the evaluation server's fixed versions). The submission scripts otherwise use only the standard library.

## Data

**The competition data is not included in this repository and is not redistributed.** That covers the bid notices, dev labels, the item table (`항목표.json`), the decoding schema, the statute package, and the SME product list. Download it from the DACON competition page:

https://dacon.io/competitions/official/236754

Extract it under `data/raw/` so that these paths exist:

```
data/raw/dev.jsonl.gz
data/raw/dev_labels.csv
data/raw/sample_submission.csv
data/raw/train_unlabeled.jsonl.gz
data/raw/data/test.jsonl.gz
data/raw/data/항목표.json
data/raw/data/정답스키마_디코딩.json
data/raw/data/법령패키지/...
```

`data/` is git-ignored. `scripts/build_law_index.py` rebuilds `law_index.json` (the per-item statute article index) from the statute package. This repository does not ship it, because it is derived from the distributed data.

---

## 한국어 요약

[나라장터 자체입찰 공고 법령 위반사항 모니터링 AI 경진대회](https://dacon.io/competitions/official/236754)
(DACON 236754, 2026-08-26 ~ 2026-09-30). **Private 리더보드 5위(Macro F1 0.77455), 2차 평가 진출.**

입찰공고 1건을 입력받아 24개 검토 항목의 법령 위반 여부(0/1)와 근거 문구를 출력하는 추론
파이프라인이다. 평가 서버의 고정 LLM(`google/gemma-4-26B-A4B-it`)만 사용하며 파인튜닝은 금지다.
대회 요건 전문은 [`docs/competition.md`](docs/competition.md)에 있다.

**대회 데이터는 이 저장소에 포함하지 않는다(재배포 금지).** 대회 페이지에서 받아 `data/raw/` 아래에 둔다.

### 잊지 말 것

- `script.py` 실행 코드는 반드시 `if __name__ == "__main__":` 아래에 둔다(vLLM spawn).
- 경로는 환경변수로만 받는다. 절대 경로 하드코딩 금지.
- submission.csv는 49열, v열은 int 0/1, UTF-8 BOM 없음.
- 근거 문구는 원문 부분문자열이어야 정성평가에서 인정된다.
- 추론 2시간 제한, 인터넷 차단, 1일 1회 제출.
