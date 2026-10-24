# -*- coding: utf-8 -*-
"""기준 변형 + scripts/patches/*.py 를 **인라인 코드로 합친** 새 변형을 만든다(제출용).

각 패치 모듈의 원문을 문자열로 싣고 별도 이름공간에서 exec 한 뒤 `apply(m)` 로 모듈 전역(finalize·qual_decide·evidence_contradicts·kr_money …)을 감싼다.
제출 스크립트 안에서는 같은 일을 모듈 끝(`if __name__ == "__main__":` 앞)에서 자기 모듈에 대해 한다.
전역 이름은 호출 시점에 찾으므로 run() 과 재생기 모두 감싼 함수를 쓴다.

    python scripts/build_inline.py fast242 ec244 a234 a19_rule a23_late
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = 'if __name__ == "__main__":'


def main():
    base, new, patches = sys.argv[1], sys.argv[2], sys.argv[3:]
    src = io.open(os.path.join(ROOT, "variants", base, "script.py"), encoding="utf-8", newline="").read()
    k = src.rindex(MARK)
    blocks = []
    for p in patches:
        ps = io.open(os.path.join(ROOT, "scripts", "patches", p + ".py"), encoding="utf-8").read()
        ps = ps.replace("# -*- coding: utf-8 -*-\n", "", 1)
        nl = chr(10)
        blocks.append(
            f"# ==== {new} 인라인 패치: scripts/patches/{p}.py — 원문을 그대로 별도 이름공간에서 실행 ===={nl}"
            f"_PATCH_SRC_{p} = {ps!r}{nl}"
            f"_ns_{p} = {{}}{nl}"
            f"exec(compile(_PATCH_SRC_{p}, 'patch_{p}', 'exec'), _ns_{p}){nl}"
            f"_ns_{p}['apply'](_INLINE_MOD){nl}")
    head = src[:k]
    # 모듈 객체 대신 이 모듈의 globals() 를 속성으로 보이는 대리자 — sys.modules 등록 여부와 무관하게 동작한다
    # (python script.py 의 __main__, vLLM spawn 의 __mp_main__, 검사 도구의 이름 없는 로드 모두).
    proxy = [
        "class _InlineModProxy:",
        "    def __getattr__(self, k):",
        "        try:",
        "            return globals()[k]",
        "        except KeyError:",
        "            raise AttributeError(k)",
        "",
        "    def __setattr__(self, k, v):",
        "        globals()[k] = v",
        "",
        "",
        "_INLINE_MOD = _InlineModProxy()",
        ""]
    blocks.insert(0, chr(10).join(proxy))
    out = head + "\n\n".join(blocks) + "\n\n" + src[k:]
    d = os.path.join(ROOT, "variants", new)
    os.makedirs(d, exist_ok=True)
    io.open(os.path.join(d, "script.py"), "w", encoding="utf-8", newline="").write(out)
    rq = os.path.join(ROOT, "variants", base, "requirements.txt")
    if os.path.exists(rq):
        io.open(os.path.join(d, "requirements.txt"), "w", encoding="utf-8").write(io.open(rq, encoding="utf-8").read())
    print(f"{new}: {len(patches)} 패치, {len(out)} 자")


if __name__ == "__main__":
    main()
