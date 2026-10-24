"""항목별 F1을 알아내기 위한 탐침 제출본을 찍어낸다.

리더보드는 Macro F1 총점 하나만 준다. 어느 항목이 0을 찍고 있는지 모르면 어디를 고쳐야
할지도 모른다(docs/findings.md §11). Macro F1 = (1/24)·Σ F1_i 이므로, 기준 제출본에서
항목 집합 S만 전부 0으로 눌러 다시 제출하면

    점수_기준 − 점수_탐침 = (1/24) · Σ_{i∈S} F1_i

가 되어 S에 속한 항목들의 F1 합을 정확히 읽어낼 수 있다. 항목을 하나씩 재면 24회가
들지만, 성질이 비슷한 항목끼리 6개 군으로 묶으면 6회로 어느 군이 죽었는지 좁혀진다.
군 구성은 변형 B의 PLAN_FINE을 그대로 쓴다 — 이미 판정 성질로 나눠 놓은 분할이다.

전제: 기준 제출본이 결정적이어야 한다. temperature=0.0 + seed 고정이므로 그리디이고,
vLLM의 배치 크기 의존 수치 오차로 토큰이 뒤집힐 여지는 남는다(구조화 출력이 후보를
좁혀 주므로 드물다). 차분이 음수로 나오거나 미세하게 흔들리면 그 오차를 의심할 것.

    python scripts/make_probes.py                       # submit/ 기준으로 6개 zip
    python scripts/make_probes.py --src variants/recall  # 더 좋은 변형이 나오면 그 위에서
"""

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

# 콘솔이 cp949인 Windows에서 한글·특수문자 출력이 UnicodeEncodeError로 죽는 것을 막는다.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")

ROOT = Path(__file__).resolve().parent.parent


def load_plan(path: Path):
    """변형 B에서 PLAN_FINE을 가져온다 (군 정의의 단일 출처)."""
    spec = importlib.util.spec_from_file_location("grouped", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.PLAN_FINE


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="submit", help="탐침의 기준이 될 제출 폴더")
    ap.add_argument("--plan", default="variants/grouped/script.py")
    ap.add_argument("--outdir", default="probes")
    args = ap.parse_args()

    src = ROOT / args.src
    if not (src / "script.py").exists():
        sys.exit(f"{src / 'script.py'} 가 없다.")

    source = (src / "script.py").read_text(encoding="utf-8")
    anchor = "ABLATE: List[str] = []"
    if source.count(anchor) != 1:
        sys.exit(f"{src / 'script.py'} 에서 '{anchor}' 를 정확히 하나 찾지 못했다.")

    plan = load_plan(ROOT / args.plan)
    covered = [v for _, items in plan for v in items]
    if sorted(covered, key=lambda s: int(s[1:])) != [f"v{i}" for i in range(1, 25)]:
        sys.exit(f"군 분할이 24항목을 정확히 덮지 않는다: {len(covered)}개")

    outdir = ROOT / args.outdir
    outdir.mkdir(exist_ok=True)
    work = outdir / "_build"

    print(f"기준 = {args.src}  ·  탐침 {len(plan)}개")
    for i, (name, items) in enumerate(plan, 1):
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(src, work, ignore=shutil.ignore_patterns("__pycache__", ".*"))
        (work / "script.py").write_text(
            source.replace(anchor, f"ABLATE: List[str] = {items!r}"), encoding="utf-8"
        )
        out = outdir / f"probe_g{i}.zip"
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "package.py"),
             "--src", str(work.relative_to(ROOT)), "--out", str(out.relative_to(ROOT)),
             "--allow-ablate"],
            cwd=ROOT, capture_output=True, text=True,
        )
        if r.returncode != 0:
            sys.exit(f"[{name}] 패키징 실패:\n{r.stdout}{r.stderr}")
        print(f"  {out.name:32} {name}  ({len(items)}항목: {', '.join(items)})")
    shutil.rmtree(work, ignore_errors=True)

    print("\n제출 후 계산:  Σ F1 = (기준점수 − 탐침점수) × 24")
    print("군 하나의 합이 0에 가까우면 그 군의 항목이 전부 죽어 있다는 뜻이다.")


if __name__ == "__main__":
    main()
