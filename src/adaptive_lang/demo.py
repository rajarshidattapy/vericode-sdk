"""python -m adaptive_lang.demo  (needs `pip install -e .` for vericode and z3-solver)"""
from . import parse_intent, run

INTENT = parse_intent("intent double(x): post result == x * 2")
for src in ["fn double(x) = x * 2", "def double(x) retrun x*2", "fn double(x) = x * 3", "fn double(x) = x 2"]:
    r = run(src, INTENT, [21])
    print(f"{src!r:34} -> {r['status']:12} repairs={r['repairs']} output={r.get('result', {}).get('output')}")
