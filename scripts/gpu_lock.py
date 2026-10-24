# -*- coding: utf-8 -*-
"""ORCA 프로젝트들이 공유하는 GPU 잠금. 카드가 하나뿐이라 겹치면 기계가 죽는다.

## 왜 만들었나

2026-08-30 03:5x, 이 프로젝트의 24항목 스윕이 14GB 모델을 10GB RTX 3080에 올려
VRAM 92% · 사용률 98%로 돌고 있는데 같은 카드로 게임이 돌아가고 있었다. **기계가 꺼졌다.**
사용자가 강제 종료 후 재부팅해야 했고 스윕은 v6에서 잘렸다.

D:\\ORCA 아래 프로젝트가 셋이고(Market_Model · BlackBox_Model · Deepvoice_Model) 각각
Claude 세션이 붙어 있다. 서로를 모른 채 같은 카드를 쓰면 이 사고가 반복된다.

## 두 겹으로 막는다

1. **잠금 파일** — 다른 ORCA 세션이 GPU를 쓰는 중이면 시작하지 않는다.
2. **실측 여유 확인** — 잠금과 무관하게 nvidia-smi로 실제 남은 VRAM을 본다. 게임·다른
   앱은 이 잠금을 모르므로, 잠금이 비어 있어도 카드가 비어 있다는 뜻은 아니다.
   이게 실제 사고를 막는 쪽이다.

## 쓰는 법

    python scripts/gpu_lock.py status
    python scripts/gpu_lock.py acquire --owner "Market_Model/sweep" --vram 9500 --minutes 200
    python scripts/gpu_lock.py release --owner "Market_Model/sweep"

`acquire`는 못 잡으면 **종료 코드 1**로 끝난다. 스크립트에서 이렇게 쓴다:

    python scripts/gpu_lock.py acquire --owner X --vram 9500 --minutes 200 || exit 1

`--wait 분` 을 주면 그 시간까지 기다렸다 잡는다. 잠금은 `--minutes` 뒤 자동 만료되고,
잡은 프로세스가 죽으면(PID 확인) 다음 사람이 가져간다 — 강종이 나도 잠금이 영구히
남지 않는다.

## 다른 프로젝트에서

경로만 전체로 주면 된다. 파이썬 표준 라이브러리만 쓴다.

    python D:\\ORCA\\Market_Model\\scripts\\gpu_lock.py acquire --owner "BlackBox/train" --vram 8000 --minutes 300
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

# 세 프로젝트의 공통 조상. 프로젝트 안에 두면 다른 프로젝트가 못 본다.
LOCK = os.environ.get("ORCA_GPU_LOCK", r"D:\ORCA\gpu.lock")

# 카드에 남겨 둘 여유. 10GB 카드에서 9.4GB를 쓴 것이 강종의 원인이었다.
# 디스플레이·브라우저·게임이 항상 얼마간 쓰고 있고, 순간 피크도 있다.
HEADROOM_MIB = 1200


def gpu_free():
    """(사용중, 전체) MiB. nvidia-smi가 없으면 (None, None)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None, None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=20).stdout.strip().splitlines()[0]
        used, total = (int(x.strip()) for x in out.split(","))
        return used, total
    except Exception:
        return None, None


def alive(pid):
    if not pid:
        return False
    try:
        if os.name == "nt":
            out = subprocess.run(["tasklist", "/FI", f"PID eq {int(pid)}", "/NH"],
                                 capture_output=True, text=True, timeout=20).stdout
            return str(int(pid)) in out
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def read_lock():
    """유효한 잠금이면 dict, 없거나 죽었으면 None (+ 사유)."""
    if not os.path.exists(LOCK):
        return None, "잠금 없음"
    try:
        d = json.load(io.open(LOCK, encoding="utf-8"))
    except Exception as e:
        return None, f"잠금 파일이 깨짐({type(e).__name__}) — 무시"
    if time.time() > d.get("expires", 0):
        return None, f"만료됨 (소유 {d.get('owner')}, {time.strftime('%H:%M', time.localtime(d.get('expires', 0)))} 까지였음)"
    if not alive(d.get("pid")):
        return None, f"소유 프로세스 죽음 (owner {d.get('owner')}, pid {d.get('pid')})"
    return d, "유효"


def fmt(d):
    return (f"{d.get('owner')} · pid {d.get('pid')} · VRAM {d.get('vram')}MiB 예상 · "
            f"{time.strftime('%H:%M', time.localtime(d.get('acquired', 0)))} 시작 · "
            f"{time.strftime('%H:%M', time.localtime(d.get('expires', 0)))} 만료")


def cmd_status(a):
    d, why = read_lock()
    used, total = gpu_free()
    if used is not None:
        print(f"GPU: {used:,} / {total:,} MiB 사용 중 (여유 {total-used:,})")
    print(f"잠금: {fmt(d) if d else why}")
    return 0


def cmd_acquire(a):
    deadline = time.time() + a.wait * 60
    while True:
        d, why = read_lock()
        blocked = None
        if d and d.get("owner") != a.owner:
            blocked = f"다른 세션이 쓰는 중 — {fmt(d)}"
        elif d:
            # **연장**이다 — 이미 내가 쥐고 있고 내 모델이 VRAM을 쓰고 있다.
            # 여기서 여유 VRAM을 요구하면 자기 자신 때문에 연장에 실패한다.
            # (실제로 6시간짜리 스윕이 잠금 만료 45분 전에 이 경로에서 막혔다.)
            pass
        else:
            used, total = gpu_free()
            if used is None:
                # 2026-08-30 04:1x: GPU가 버스에서 떨어져 nvidia-smi가 "GPU is lost"를
                # 냈다. 그때 이 검사를 건너뛰면 잠금이 통과하고, 다음 세션이 죽은 카드에
                # 작업을 걸어 버린다. **읽을 수 없으면 거절한다.** 정말 GPU가 없는
                # 기계에서 이 잠금을 쓸 일은 없다.
                blocked = ("nvidia-smi로 GPU 상태를 읽을 수 없다 — 드라이버가 죽었거나 "
                           "카드가 버스에서 떨어졌을 수 있다. 재부팅 후 다시 시도할 것.")
            else:
                # 잠금이 비어 있어도 카드가 비어 있다는 뜻은 아니다(게임·다른 앱).
                need = a.vram + HEADROOM_MIB
                if total - used < need:
                    blocked = (f"VRAM 부족 — 여유 {total-used:,}MiB, 필요 {a.vram:,}"
                               f"+여유분 {HEADROOM_MIB:,} = {need:,}MiB. "
                               f"다른 앱(게임 등)이 쓰고 있을 수 있다.")
                elif a.vram + HEADROOM_MIB > total:
                    blocked = f"요청 {a.vram:,}MiB + 여유분이 카드 전체 {total:,}MiB를 넘는다."
        if not blocked:
            break
        if time.time() >= deadline:
            print(f"[gpu_lock] 획득 실패: {blocked}")
            return 1
        print(f"[gpu_lock] 대기 중… {blocked}", flush=True)
        time.sleep(min(30, max(5, deadline - time.time())))

    rec = {"owner": a.owner, "pid": a.pid or os.getppid(), "vram": a.vram,
           "acquired": time.time(), "expires": time.time() + a.minutes * 60,
           "note": a.note}
    os.makedirs(os.path.dirname(LOCK) or ".", exist_ok=True)
    io.open(LOCK, "w", encoding="utf-8").write(json.dumps(rec, ensure_ascii=False, indent=1))
    print(f"[gpu_lock] 획득: {fmt(rec)}")
    return 0


def cmd_release(a):
    d, why = read_lock()
    if d is None:
        print(f"[gpu_lock] 풀 것이 없다 ({why})")
        return 0
    if d.get("owner") != a.owner and not a.force:
        print(f"[gpu_lock] 내 잠금이 아니다 — {fmt(d)}. 정말이면 --force.")
        return 1
    os.remove(LOCK)
    print(f"[gpu_lock] 해제: {fmt(d)}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="ORCA 프로젝트 공용 GPU 잠금")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="지금 누가 쓰는가")
    s.set_defaults(fn=cmd_status)

    a_ = sub.add_parser("acquire", help="잠금 획득 (실패 시 종료 코드 1)")
    a_.add_argument("--owner", required=True, help='예: "Market_Model/sweep"')
    a_.add_argument("--vram", type=int, required=True, help="쓸 VRAM(MiB) 추정치")
    a_.add_argument("--minutes", type=int, default=120, help="이 시간 뒤 자동 만료")
    a_.add_argument("--wait", type=float, default=0, help="분 — 비워질 때까지 기다린다")
    a_.add_argument("--pid", type=int, default=0, help="살아 있음을 확인할 PID (기본 부모)")
    a_.add_argument("--note", default="")
    a_.set_defaults(fn=cmd_acquire)

    r = sub.add_parser("release", help="잠금 해제")
    r.add_argument("--owner", required=True)
    r.add_argument("--force", action="store_true")
    r.set_defaults(fn=cmd_release)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
