"""Generate 24-item labels for a bounded set of contest prompts via Vertex AI."""
from __future__ import annotations

import concurrent.futures
import csv
import json
import os
import re
import subprocess
import time
from pathlib import Path
from urllib import request, error


PROJECT = os.environ.get("VERTEX_PROJECT", "")
LOCATION = "global"
MODEL = "gemini-2.5-flash-lite"
ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "data" / "labels" / "train_prompts_20000"
OUT = ROOT / "data" / "labels" / "vertex_flashlite_train_20000"
N = 20000
WORKERS = 12
ITEMS = [f"v{i}" for i in range(1, 25)]


def token() -> str:
    p = subprocess.run(
        ["gcloud.cmd", "auth", "application-default", "print-access-token"],
        check=True, capture_output=True, text=True,
    )
    return p.stdout.strip()


def prompt_files() -> list[Path]:
    fs = list(PROMPTS.glob("*.txt"))
    fs.sort(key=lambda p: int(re.search(r"(\d+)$", p.stem).group(1)))
    return fs[:N]


def extract_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Prefer a complete array/object envelope when commentary surrounds it.
        if "[" in text and "]" in text:
            try:
                return json.loads(text[text.find("["):text.rfind("]") + 1])
            except json.JSONDecodeError:
                pass
        # Recover when valid JSON is followed by stray commentary.
        try:
            value, _ = json.JSONDecoder().raw_decode(text)
            return value
        except json.JSONDecodeError:
            for start in (text.find("["), text.find("{")):
                if start >= 0:
                    try:
                        value, _ = json.JSONDecoder().raw_decode(text[start:])
                        return value
                    except json.JSONDecodeError:
                        continue
        a, b = text.find("{"), text.rfind("}")
        if a >= 0 and b > a:
            return json.loads(text[a:b + 1])
        raise


def call_one(path: Path, tok: str):
    original = path.read_text(encoding="utf-8")
    wrapper = (
        "\n\nAPI 실행 지시: 파일을 직접 쓰거나 상태 문장을 출력하지 말고, 위 판정 결과를 "
        "v1부터 v24까지의 JSON 객체 하나로만 반환하라. 각 값은 {\"위반\":0 또는 1, "
        "\"근거\":문자열 또는 null} 형식이어야 한다. JSON 외 텍스트와 마크다운은 금지한다."
    )
    if path.stem == "PPS-D-000014":
        wrapper += " For this item, set every 근거 value to null to keep the response compact."
    body = {
        "contents": [{"role": "user", "parts": [{"text": original + wrapper}]}],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": 4096,
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }
    # The global endpoint drops the region prefix and draws on a larger shared pool.
    host = "aiplatform.googleapis.com" if LOCATION == "global" else f"{LOCATION}-aiplatform.googleapis.com"
    url = (
        f"https://{host}/v1/projects/{PROJECT}"
        f"/locations/{LOCATION}/publishers/google/models/{MODEL}:generateContent"
    )
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = request.Request(url, data=payload, method="POST", headers={
        "Authorization": f"Bearer {tok}",
        "Content-Type": "application/json; charset=utf-8",
    })
    last = ""
    for attempt in range(6):
        try:
            with request.urlopen(req, timeout=180) as resp:
                obj = json.loads(resp.read().decode("utf-8"))
            text = "".join(
                p.get("text", "")
                for p in obj["candidates"][0]["content"]["parts"]
                if "text" in p
            )
            (OUT / "_raw").mkdir(exist_ok=True)
            (OUT / "_raw" / f"{path.stem}.txt").write_text(text, encoding="utf-8")
            parsed = extract_json(text)
            if isinstance(parsed, list):
                # Some structured-output responses use an ordered 24-cell array.
                if len(parsed) != len(ITEMS):
                    raise ValueError(f"array length {len(parsed)} != 24")
                if all(isinstance(x, dict) and len(x) == 1 and next(iter(x)) in ITEMS for x in parsed):
                    parsed = {next(iter(x)): next(iter(x.values())) for x in parsed}
                else:
                    parsed = dict(zip(ITEMS, parsed))
            if not isinstance(parsed, dict):
                raise ValueError(f"top-level JSON type {type(parsed).__name__}")
            out = {k: parsed[k] for k in ITEMS}
            for k in ITEMS:
                if not isinstance(out[k], dict):
                    raise ValueError(f"invalid {k}")
                # Normalize key encoding variants returned by the model.
                violation_key = next((x for x, v in out[k].items() if isinstance(v, int) and v in (0, 1)), None)
                if violation_key is None:
                    raise ValueError(f"invalid {k}")
                violation = out[k][violation_key]
                evidence = next((v for x, v in out[k].items() if x != violation_key), None)
                out[k] = {"위반": violation, "근거": evidence}
            usage = obj.get("usageMetadata", {})
            return path.stem, out, usage, None
        except Exception as exc:
            last = repr(exc)
            if isinstance(exc, error.HTTPError) and exc.code == 401:
                try:
                    tok = token()
                    req.headers["Authorization"] = f"Bearer {tok}"
                    continue
                except Exception:
                    pass
            if attempt < 5:
                # 429 needs a rate-limit-scale pause, not the generic retry delay.
                if isinstance(exc, error.HTTPError) and exc.code == 429:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    delay = int(retry_after) if (retry_after or "").isdigit() else 20 * (attempt + 1)
                else:
                    delay = 2 ** attempt
                time.sleep(delay)
    return path.stem, None, {}, last


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    tok = token()
    # Resume mode: only call prompts whose output is not already present.
    files = [p for p in prompt_files() if not (OUT / f"{p.stem}.json").exists()]
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futures = [ex.submit(call_one, p, tok) for p in files]
        for i, fut in enumerate(concurrent.futures.as_completed(futures), 1):
            rid, out, usage, err = fut.result()
            rec = {"id": rid, "ok": err is None, "usage": usage, "error": err}
            if out is not None:
                (OUT / f"{rid}.json").write_text(
                    json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n",
                    encoding="utf-8",
                )
            results.append(rec)
            print(f"[{i}/{len(files)}] {rid} {'OK' if err is None else 'FAIL '+str(err)}", flush=True)
    results.sort(key=lambda x: x["id"])
    (OUT / "run_meta.json").write_text(json.dumps({
        "project": PROJECT, "location": LOCATION, "model": MODEL,
        "requested": len(files), "completed": sum(r["ok"] for r in results),
        "results": results,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"DONE completed={sum(r['ok'] for r in results)}/{len(files)} out={OUT}")


if __name__ == "__main__":
    main()
