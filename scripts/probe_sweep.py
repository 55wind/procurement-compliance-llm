# -*- coding: utf-8 -*-
"""24개 항목 전부를 층화 표본에 돌려 **어느 항목이 죽어 있는지** 찾는다.

## 왜 이제야 가능한가

§16에서 "항목별 F1 탐침의 가격이 6회 = 6일 = 남은 슬롯의 18%로 뛰었다, 지금은 못 쓴다"고
접어 뒀다. 그 판단의 근거는 로컬이 너무 느리다는 것이었다(§24: 1.17 tok/s, 공고 1건
18호출이 55분에 미완). **그 수치가 틀렸다.** 2026-08-29 v3 탐침 실측:

    fast    28호출 458초 (모델 로드 포함)
    fewshot 28호출 427초 (웜)  ->  호출당 15.25초

항목 하나당 (양성 전건 5~8 + 음성 20) = 28호출이면 7분이다. 24항목이면 **약 2.8시간**.
슬롯을 한 개도 쓰지 않는다.

## 서버 생존을 이 드라이버가 책임진다

첫 스윕(2026-08-29 14:48)은 통째로 무효였다. ollama가 죽은 채로 672호출이 전부 연결
거부로 떨어졌는데, 결과는 "24항목 전부 F1 0.000"으로 나왔다. 두 시간 전 같은 표본에서
1.000이 나왔던 v3까지 0이었다. 하마터면 "전 항목이 죽었다"고 읽을 뻔했다.

그래서 두 겹으로 막는다:
  - 여기서 서버를 띄우고, **항목마다 살아 있는지 다시 확인**한다.
  - `probe_item.py`가 사전 점검에서 죽고, 측정이 안 된 결과는 F1을 0이 아니라
    `None` + `무효` 사유로 낸다. 그리고 무효가 하나라도 나오면 스윕을 즉시 멈춘다 —
    쓰레기를 두 시간 더 쌓지 않는다.

## 이 결과를 어디까지 믿을 것인가

- 로컬은 QAT q4_0, 평가 서버는 int8이다. **절대 F1은 리더보드와 다르다.**
- 항목당 양성이 5~8건이라 F1 하나하나의 신뢰구간은 넓다.
- 쓸 수 있는 것은 **항목 간 비교**다. F1 1.0인 항목과 0.0인 항목은 그 차이가 양자화
  노이즈로 뒤집히지 않는다. 어디를 고쳐야 하는지가 이 스윕이 답하는 질문이다.
- 지표가 양성 클래스 F1의 평균이라 **0을 찍는 항목 하나가 전체를 1/24씩 깎는다.**
  그래서 "어느 항목이 0인가"가 평균값보다 훨씬 값진 정보다.

    python scripts/probe_sweep.py --script variants/fast/script.py --neg 20
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
ITEMS = [f"v{i}" for i in range(1, 25)]


def alive(timeout=5):
    try:
        with urllib.request.urlopen(f"{HOST}/api/tags", timeout=timeout) as r:
            json.loads(r.read().decode("utf-8"))
        return True
    except Exception:
        return False


def ensure_server(wait=90):
    """살아 있으면 그대로, 아니면 띄우고 준비될 때까지 기다린다."""
    if alive():
        return True
    exe = shutil.which("ollama")
    if not exe:
        print("[sweep] PATH에 ollama가 없다. 직접 띄운 뒤 다시 실행할 것.", flush=True)
        return False
    print("[sweep] ollama가 죽어 있다 → 다시 띄운다", flush=True)
    kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = (subprocess.CREATE_NO_WINDOW
                               | getattr(subprocess, "DETACHED_PROCESS", 0))
    else:
        kw["start_new_session"] = True
    subprocess.Popen([exe, "serve"], **kw)
    t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(3)
        if alive():
            print(f"[sweep] ollama 준비됨 ({time.time()-t0:.0f}s)", flush=True)
            return True
    print(f"[sweep] ollama가 {wait}s 안에 안 떴다", flush=True)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", default="variants/fast/script.py")
    ap.add_argument("--items", nargs="+", default=ITEMS)
    ap.add_argument("--neg", type=int, default=20)
    # KV 캐시가 num_ctx에 비례한다. 24576은 프롬프트(중앙 7.3k · 최대 13k 토큰)에 비해
    # 과했고, 그 덕에 VRAM 9.4GB를 먹어 10GB 카드에서 게임과 겹치자 기계가 꺼졌다.
    ap.add_argument("--num-ctx", type=int, default=16384)
    # 이 기계의 RTX 3080은 2026-08-27~30 나흘간 여섯 번 전원이 끊겼다(Kernel-Power 41,
    # BugcheckCode=0 · PowerButton=0 — 블루스크린 없는 전원 차단). 다른 프로젝트의
    # 5~6GB 학습에서도 죽었으니 VRAM 크기가 아니라 전력 부하가 방아쇠다.
    # nvidia-smi -pl은 관리자 권한이 필요해 여기서 못 건다. 대신 GPU가 하는 일을 줄인다.
    ap.add_argument("--num-gpu", type=int, default=None, help="GPU에 올릴 레이어 수")
    ap.add_argument("--vram-ceiling", type=int, default=7000,
                    help="이 MiB를 넘으면 num_gpu를 낮춰 다시 올린다. 0이면 끄기.")
    ap.add_argument("--pause", type=float, default=2.0, help="호출 사이 쉬는 초")
    ap.add_argument("--max-watt", type=float, default=250.0,
                    help="이 전력을 넘는 표본이 연속으로 나오면 스윕을 멈춘다")
    ap.add_argument("--max-temp", type=float, default=80.0, help="같은 방식의 온도 상한")
    ap.add_argument("--outdir", default=os.path.join(ROOT, "data", "interim", "sweep"))
    ap.add_argument("--summary", default=os.path.join(ROOT, "data", "interim", "sweep_summary.json"))
    ap.add_argument("--not-before", default=None,
                    help="HH:MM — 이 시각까지 기다렸다가 시작한다 (GPU를 비워 둬야 할 때)")
    # GPU 잠금 — D:\ORCA 아래 세 프로젝트가 카드 하나를 나눠 쓴다. scripts/gpu_lock.py 참조.
    ap.add_argument("--lock-vram", type=int, default=7400,
                    help="num_ctx 16384에서 실측 7,300MiB (데스크톱 제외)")
    ap.add_argument("--lock-minutes", type=int, default=240)
    ap.add_argument("--lock-wait", type=float, default=0, help="분 — 비워질 때까지 기다린다")
    ap.add_argument("--no-lock", action="store_true", help="잠금 없이 (권장하지 않음)")
    ap.add_argument("--model-name", default="pps-gemma4:latest")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)

    if a.not_before:
        hh, mm = (int(x) for x in a.not_before.split(":"))
        now = time.localtime()
        target = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, hh, mm, 0, 0, 0, -1))
        if target < time.time():
            target += 24 * 3600
        print(f"[sweep] {time.strftime('%Y-%m-%d %H:%M', time.localtime(target))} 까지 대기 "
              f"({(target-time.time())/3600:.1f}시간)", flush=True)
        while time.time() < target:
            time.sleep(min(60, max(1, target - time.time())))

    # 잠금을 **여기서** 잡는다. 이 프로세스가 스윕 내내 살아 있으므로 PID 확인이
    # 의미가 있다. 쉘에서 따로 잡으면 그 쉘이 끝나는 순간 잠금이 죽은 것으로 보인다.
    owner = f"Market_Model/sweep"
    if not a.no_lock:
        rc = subprocess.run(
            [sys.executable, os.path.join(ROOT, "scripts", "gpu_lock.py"), "acquire",
             "--owner", owner, "--vram", str(a.lock_vram), "--minutes", str(a.lock_minutes),
             "--wait", str(a.lock_wait), "--pid", str(os.getpid()),
             "--note", f"24항목 F1 스윕 · num_ctx {a.num_ctx}"],
            cwd=ROOT, text=True, encoding="utf-8", errors="replace")
        if rc.returncode != 0:
            print("[sweep] GPU 잠금을 못 잡았다 — 시작하지 않는다.", flush=True)
            return 1

    try:
        return run(a, owner)
    finally:
        if not a.no_lock:
            subprocess.run(
                [sys.executable, os.path.join(ROOT, "scripts", "gpu_lock.py"), "release",
                 "--owner", owner], cwd=ROOT, text=True, encoding="utf-8", errors="replace")


def gpu_sample():
    """(전력W, 온도C, VRAM MiB). 못 읽으면 (None, None, None)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None, None, None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=power.draw,temperature.gpu,memory.used",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=20).stdout.strip().splitlines()[0]
        w, t, m = (float(x.strip()) for x in out.split(","))
        return w, t, int(m)
    except Exception:
        return None, None, None


def warmup_ngl(a):
    """VRAM 상한을 지키는 num_gpu를 실측으로 고른다.

    ngl(레이어 수)만 낮춰서는 VRAM이 생각만큼 안 내려간다 — KV 캐시와 컴퓨트 버퍼가
    남기 때문이다. 2026-08-30 실측에서 ngl 20인데도 9,866MiB를 썼다(카드의 96%).
    그 상태에서 게임이나 다른 학습이 VRAM을 못 받으면 드라이버가 죽는다. 그래서
    **추정하지 않고 한 번 올려 보고 실제 숫자를 본다.**
    """
    if not a.vram_ceiling:
        return a.num_gpu
    base = gpu_sample()[2] or 0
    cands = [a.num_gpu] if a.num_gpu is not None else [24, 16, 10, 6, 3]
    if a.num_gpu is not None:
        cands += [n for n in (16, 10, 6, 3) if n < a.num_gpu]
    msgs = [{"role": "user", "content": "0 또는 1로만 답하라: 1"}]
    for ngl in cands:
        unload(a.model_name)
        payload = {"model": a.model_name, "stream": False, "keep_alive": "180m",
                   "messages": msgs, "think": False,
                   "options": {"temperature": 0, "num_predict": 8,
                               "num_ctx": a.num_ctx, "num_gpu": ngl}}
        try:
            urllib.request.urlopen(urllib.request.Request(
                f"{HOST}/api/chat", method="POST",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"}), timeout=1800).read()
        except Exception as e:
            print(f"[sweep] ngl {ngl} 시험 실패: {type(e).__name__}: {str(e)[:120]}", flush=True)
            continue
        w, t, mem = gpu_sample()
        print(f"[sweep] ngl {ngl:>3} → VRAM {mem:,}MiB (유휴 {base:,}) · {w:.0f}W · {t:.0f}°C",
              flush=True)
        if mem is not None and mem <= a.vram_ceiling:
            print(f"[sweep] ngl {ngl} 채택 (상한 {a.vram_ceiling:,}MiB)", flush=True)
            return ngl
    print(f"[sweep] 어떤 ngl도 상한 {a.vram_ceiling:,}MiB를 못 지켰다 — 시작하지 않는다.",
          flush=True)
    return None


def unload(model):
    try:
        urllib.request.urlopen(urllib.request.Request(
            f"{HOST}/api/chat", method="POST",
            data=json.dumps({"model": model, "messages": [], "keep_alive": 0}).encode()),
            timeout=120).read()
        time.sleep(6)
    except Exception:
        pass


def run(a, owner):
    if not ensure_server():
        return 1

    a.num_gpu = warmup_ngl(a)
    if a.vram_ceiling and a.num_gpu is None:
        return 1

    name = os.path.basename(os.path.dirname(a.script))
    rows, t0 = {}, time.time()
    hot = [0]   # 연속으로 상한을 넘은 횟수
    for i, v in enumerate(a.items, 1):
        if not ensure_server():
            print(f"[sweep] {v} 앞에서 서버 확보 실패 — 중단", flush=True)
            break
        out = os.path.join(a.outdir, f"{v}.json")
        print(f"[sweep] {i}/{len(a.items)} {v} … (누적 {time.time()-t0:.0f}s)", flush=True)
        r = subprocess.run(
            [sys.executable, "-u", os.path.join(ROOT, "scripts", "probe_item.py"),
             "--item", v, "--neg", str(a.neg), "--scripts", a.script, "--out", out,
             "--num-ctx", str(a.num_ctx), "--pause", str(a.pause)]
            + (["--num-gpu", str(a.num_gpu)] if a.num_gpu is not None else []),
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            print(f"[sweep] {v} 실패 rc={r.returncode}\n{(r.stderr or '')[-600:]}", flush=True)
            rows[v] = {"오류": f"rc={r.returncode}"}
        else:
            try:
                rows[v] = json.load(io.open(out, encoding="utf-8"))["결과"][name]
            except Exception as e:
                rows[v] = {"오류": f"{type(e).__name__}: {e}"}
        io.open(a.summary, "w", encoding="utf-8").write(
            json.dumps({"변형": name, "항목별": rows}, ensure_ascii=False, indent=1))

        w, t, mem = gpu_sample()
        if w is not None:
            print(f"[sweep] GPU {w:.0f}W · {t:.0f}°C · {mem:,}MiB", flush=True)
            hot[0] = hot[0] + 1 if (w > a.max_watt or t > a.max_temp) else 0
            if hot[0] >= 2:
                print(f"[sweep] 전력/온도가 연속 2회 상한을 넘었다 ({w:.0f}W / {t:.0f}°C) — "
                      f"중단한다. 이 카드는 나흘간 여섯 번 전원이 끊겼다.", flush=True)
                break

        # 무효가 하나라도 나오면 멈춘다. 측정이 안 되는 상태로 두 시간을 더 돌리면
        # 쓰레기만 쌓이고, 그 쓰레기가 0점처럼 보인다.
        bad = rows[v].get("무효") or rows[v].get("오류")
        if bad:
            print(f"[sweep] {v}가 측정되지 않았다 ({bad}) — 스윕 중단.\n"
                  f"[sweep] 원인을 고친 뒤 다시 실행할 것. 이미 끝난 항목은 "
                  f"{a.outdir}에 남아 있고 이어서 돈다.", flush=True)
            break

    ok = {v: r for v, r in rows.items() if r.get("F1") is not None}
    print(f"\n{'항목':>5} {'TP':>3} {'FP':>3} {'FN':>3} {'TN':>3} {'정밀도':>7} {'재현율':>7} {'F1':>7}")
    for v in a.items:
        r = rows.get(v)
        if r is None:
            print(f"{v:>5}   —  (안 돌림)"); continue
        if r.get("F1") is None:
            print(f"{v:>5}   —  (무효: {r.get('무효') or r.get('오류','?')})"); continue
        print(f"{v:>5} {r['TP']:>3} {r['FP']:>3} {r['FN']:>3} {r['TN']:>3} "
              f"{str(r['정밀도']):>7} {str(r['재현율']):>7} {r['F1']:>7.3f}")
    if ok:
        dead = [v for v, r in ok.items() if r["F1"] == 0]
        print(f"\n측정된 항목 {len(ok)}/{len(a.items)}개 · F1 평균 {sum(r['F1'] for r in ok.values())/len(ok):.4f}"
              f" · 총 {time.time()-t0:.0f}s")
        print(f"F1=0인 항목 {len(dead)}개: {' '.join(dead) if dead else '없음'}")
    else:
        print("\n측정된 항목이 하나도 없다 — 결과를 읽지 말 것.")
    print(a.summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
