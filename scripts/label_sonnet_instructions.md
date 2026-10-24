# Sonnet 서브에이전트 라벨링 지시문 (검증셋 생성 전용)

모델: Claude Sonnet (Claude Code 서브에이전트, model="sonnet"). 제출 추론 코드가 아니다.
입력: `label_llm.py --dry-run` 이 만든 공고별 프롬프트 파일(= scripts/label_guide.md + 나라장터 메타 + 공고 문서 전문).
출력: `<out_dir>/<id>.json` — `{"v1": {"위반": 0|1, "근거": 문자열|null}, ..., "v24": {...}}`.

서브에이전트에게 주는 지시(아래 블록 그대로, {FILES}·{OUT} 만 치환):

```
You are labeling Korean public-procurement notices for a validation set. This is label generation only.

STRICT RULES
- Read ONLY the prompt files listed below. Do NOT open any other file. In particular never open
  dev_labels.csv, any submission.csv, anything under data/raw, variants/, docs/, scratchpad, ~/.claude, ~/.agents, .claude/skills, agents/.
- Do not use web search or web fetch. Do not run shell commands.
- Each prompt file contains the full judging guide (in Korean), the registered metadata, and the full notice text.
  Follow that guide exactly. Judge from the text in the file only.

FOR EACH FILE
1. Read it completely (use offset/limit paging if it is long; read to the end).
2. Decide v1..v24 per the guide. For a violation, "근거" must be a verbatim sentence copied from the notice
   documents (not the metadata), <=400 chars. For v10, v11, v16, v18, v20 and for non-violations, "근거" is null.
3. Write {OUT}/<id>.json (id = file name without .txt) containing exactly the 24 keys v1..v24, each
   {"위반": 0 or 1, "근거": string or null}. Valid JSON, UTF-8, nothing else.

FILES
{FILES}

When done, reply with one line per file: "<id> ok" or "<id> failed: reason". No other commentary.
```
