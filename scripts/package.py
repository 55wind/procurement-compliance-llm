"""제출 폴더를 zip으로 묶는다.

평가 서버가 요구하는 구조 그대로 최상위에 script.py 가 오도록 압축하고,
제출 전에 걸릴 만한 것들을 미리 잡는다.
  - script.py 존재 · if __name__ == "__main__" 가드 · 절대경로 하드코딩
  - 학습 가중치 동봉 (금지)
  - zip 2GB / 해제 후 8GB 제한

    python scripts/package.py                                  # submit/ -> submit.zip
    python scripts/package.py --src variants/grouped --out submit_grouped.zip
"""

import argparse
import ast
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WEIGHT_SUFFIXES = {".safetensors", ".bin", ".pt", ".pth", ".ckpt", ".gguf", ".onnx"}
ZIP_LIMIT = 2 * 1024**3
UNPACKED_LIMIT = 8 * 1024**3


def check_script(path: Path, allow_ablate: bool = False) -> list[str]:
    problems = []
    source = path.read_text(encoding="utf-8")

    tree = ast.parse(source)
    has_guard = any(
        isinstance(node, ast.If)
        and isinstance(node.test, ast.Compare)
        and isinstance(node.test.left, ast.Name)
        and node.test.left.id == "__name__"
        for node in tree.body
    )
    if not has_guard:
        problems.append(
            'if __name__ == "__main__": 가드가 없다. vLLM이 spawn으로 하위 프로세스를 만들기 때문에 '
            "모듈 최상위에서 LLM(...)을 생성하면 즉시 실패한다."
        )

    # 탐침 제출본(ABLATE 비어있지 않음)을 실수로 본 제출로 올리는 사고를 막는다.
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", None) == "ABLATE":
            try:
                items = ast.literal_eval(node.value)
            except Exception:
                items = None
            if items and not allow_ablate:
                problems.append(
                    f"ABLATE = {items} — 항목별 F1 탐침용 설정이 켜져 있다. 이 zip은 그 항목들을 "
                    "무조건 0으로 낸다. 의도한 탐침이면 --allow-ablate 를 붙일 것."
                )

    for lineno, line in enumerate(source.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        for marker in ('"/', "'/", '"C:', "'C:", '"D:', "'D:"):
            if marker in line and "PPS_" not in line:
                problems.append(f"script.py:{lineno} 절대 경로로 보이는 문자열 — 환경변수를 쓸 것: {stripped[:80]}")
                break
    return problems


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="submit", help="제출 폴더 (script.py가 최상위에 오도록 압축)")
    ap.add_argument("--out", default=None, help="기본 = <src 이름>.zip")
    ap.add_argument("--allow-ablate", action="store_true", help="ABLATE가 켜진 탐침용 zip을 허용")
    args = ap.parse_args()

    SRC = ROOT / args.src
    OUT = ROOT / (args.out or f"{Path(args.src).name}.zip")

    problems = []

    script = SRC / "script.py"
    if not script.exists():
        sys.exit(f"{script} 가 없다. script.py 는 필수다.")
    problems += check_script(script, allow_ablate=args.allow_ablate)

    # 숨김 파일(.gitkeep 등)은 담지 않는다 — 평가 서버가 zip 구조를 정규화할 때 군더더기가 된다.
    files = [
        p
        for p in SRC.rglob("*")
        if p.is_file()
        and "__pycache__" not in p.parts
        and not any(part.startswith(".") for part in p.relative_to(SRC).parts)
    ]

    weights = [p for p in files if p.suffix.lower() in WEIGHT_SUFFIXES]
    if weights:
        problems.append(
            "학습된 모델 가중치로 보이는 파일이 있다 (제출 금지, model/ 은 RAG 인덱스 등 정적 자산 전용): "
            + ", ".join(str(p.relative_to(SRC)) for p in weights[:5])
        )

    unpacked = sum(p.stat().st_size for p in files)
    if unpacked > UNPACKED_LIMIT:
        problems.append(f"압축 해제 후 {unpacked / 1024**3:.2f}GB — 8GB 제한 초과")

    if problems:
        for p in problems:
            print(f"[오류] {p}")
        sys.exit(1)

    OUT.unlink(missing_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(files):
            zf.write(p, p.relative_to(SRC).as_posix())

    size = OUT.stat().st_size
    if size > ZIP_LIMIT:
        OUT.unlink()
        sys.exit(f"zip {size / 1024**3:.2f}GB — 2GB 제한 초과")

    print(f"{OUT}  {size / 1024**2:.1f}MB  ({len(files)}개 파일, 해제 후 {unpacked / 1024**2:.1f}MB)")
    for p in sorted(files)[:20]:
        print(f"  {p.relative_to(SRC).as_posix()}")


if __name__ == "__main__":
    main()
