import pytest

from adaptive_lang import (ApprovalError, EventLog, GrammarStore, ParseError, compile_ir, ir_hash, parse,
                           parse_intent, propose, recurring, regression_gate, repair_candidates, run, to_python)
from adaptive_lang.grammar import DEFAULT_GRAMMAR as G

DOUBLE = parse_intent("intent double(x): post result == x * 2")
AREA = parse_intent("intent area(r): pre r >= 0; post result == pi * r * r")


def test_surface_forms_share_one_ir():
    forms = ["def double(x): return x * 2", "fn double(x) = x * 2", "double x -> x * 2",
             "def double(x):\n    return x*2", "fn double(x) = (x * 2)"]
    assert len({ir_hash(parse(s, G)) for s in forms}) == 1


def test_caret_is_power_and_ifs():
    a = parse("fn f(x) = if x > 0 then x else 0 - x", G)
    b = parse("fn f(x) = x if x > 0 else 0 - x", G)
    assert ir_hash(a) == ir_hash(b)
    assert "x ** 2" in to_python(parse("fn f(x) = x ^ 2", G))


def test_strict_parse_errors():
    for src, kind in [("def f(x) return x", "missing_colon"), ("def f(x): x", "missing_return"),
                      ("fn f(x) = y + 1", "unknown_name")]:
        with pytest.raises(ParseError) as e:
            parse(src, G)
        assert e.value.kind == kind


def test_unambiguous_repairs_match_canonical():
    want = ir_hash(parse("def double(x): return x * 2", G))
    for broken in ["def double(x) return x * 2", "def double(x): x * 2", "def double(x): retrun x * 2",
                   "def double(x) retrun x * 2"]:
        cands = repair_candidates(broken, G)
        assert cands and {ir_hash(parse(c.source, G)) for c in cands} == {want}, broken
    assert compile_ir("fn f(x) = 2x", G) == parse("fn f(x) = 2 * x", G)


def test_missing_operator_is_ambiguous_candidates():
    cands = repair_candidates("fn f(x) = x 3", G)
    assert len({ir_hash(parse(c.source, G)) for c in cands}) == 4
    assert compile_ir("fn f(x) = x 3", G) is None  # not auto-settled


def test_pipeline_verified_and_executes():
    r = run("fn double(x) = x * 2", DOUBLE, [21])
    assert r["status"] == "executed" and r["verdict"]["status"] == "UNSAT" and r["result"]["output"] == 42


def test_pipeline_repairs_then_verifies():
    r = run("def double(x) retrun x*2", DOUBLE, [4])
    assert r["status"] == "executed" and r["result"]["output"] == 8 and r["repairs"]


def test_pipeline_blocks_wrong_program_with_counterexample():
    r = run("fn double(x) = x * 3", DOUBLE, [2])
    assert r["status"] == "rejected" and r["verdict"]["counterexample"] and "result" not in r


def test_area_precondition_and_pi():
    ok = run("fn area(r) = pi * r * r", AREA, [2])
    assert ok["status"] == "executed" and abs(ok["result"]["output"] - 12.566370614) < 1e-6
    assert run("fn area(r) = pi * r * r", AREA, [-2])["status"] == "precondition_failed"
    assert run("fn area(r) = 3.14 * r * r", AREA, [2])["status"] == "rejected"


def test_ambiguous_repair_is_not_executed():
    r = run("fn double(x) = x 2", DOUBLE, [3])
    assert r["status"] == "ambiguous" and len(r["candidates"]) >= 2 and "result" not in r


def test_human_choice_resolves_ambiguity():
    r = run("fn double(x) = x 2", DOUBLE, [3], choose=2)  # candidate order is deterministic: + - * /
    assert r["status"] == "executed" and r["result"]["output"] == 6 and r["repairs"][0][1] == "insert *"


def test_division_and_calls():
    intent = parse_intent("intent f(x): post result >= 0")
    r = run("fn f(x) = abs(x)", intent, [-3])
    assert r["status"] == "executed" and r["result"]["output"] == 3
    r = run("fn f(x) = x / 0", parse_intent("intent f(x): post result == result"), [1])
    # Vericode's encoder models division as total, so this verifies but fails at runtime: we must not call it success
    assert r["status"] == "execution_error" and r["result"]["error"].startswith("ZeroDivisionError")


def test_precondition_blocks_execution():
    r = run("fn double(x) = x * 2", parse_intent("intent double(x): pre x >= 0; post result == x * 2"), [-1])
    assert r["status"] == "precondition_failed"


def test_intent_mismatch():
    assert run("fn triple(x) = x * 3", DOUBLE, [1])["status"] == "intent_mismatch"


def test_learning_proposal_needs_approval_and_rolls_back(tmp_path):
    log = EventLog(tmp_path / "log.jsonl")
    for _ in range(3):
        assert run("def double(x) retrun x * 2", DOUBLE, [1], log=log)["status"] == "executed"
    assert recurring(log, 3)[0][1] == 3
    store = GrammarStore(tmp_path / "grammar")
    props = [p for p in propose(log, store, 3) if p.rule == "keyword_typo"]
    assert props and props[0].status == "pending" and store.current_version == 1  # nothing auto-applied
    corpus = ["def double(x): return x * 2", "def double(x) retrun x * 2", "fn g(x) = x 3", "def f(x): x + 1"]
    check = regression_gate(corpus, compile_ir)
    with pytest.raises(ApprovalError):
        store.approve(props[0], "", check)  # no approver
    assert store.current_version == 1
    assert store.approve(props[0], "Rajarshi Datta", check) == 2
    assert "retrun" in store.load()["keywords"]["return"]
    parse("def double(x): retrun x * 2", store.load())  # strict now
    store.rollback(1)
    assert store.current_version == 1 and 2 in store.versions()  # old versions kept
    with pytest.raises(ParseError):
        parse("def double(x): retrun x * 2", store.load())


def test_regression_gate_rejects_meaning_change(tmp_path):
    store = GrammarStore(tmp_path / "g")
    from adaptive_lang import Proposal
    # making `return` also an alias of `if` can't be an approved change if it alters any IR
    bad = Proposal("p", 1, {"add_keyword_alias": ["if", "return"]}, "x", 9)
    corpus = ["def f(x): return x"]

    def compile_swap(src, grammar):  # IR differs under the new grammar
        from adaptive_lang.ir import Func, Name
        return Func("f", ("x",), Name("x" if "return" not in grammar["keywords"]["if"] else "y"))

    with pytest.raises(ApprovalError):
        store.approve(bad, "me", regression_gate(corpus, compile_swap))
    assert store.current_version == 1 and bad.status == "rejected"


def test_unsupported_encoding_needs_opt_in():
    intent = parse_intent("intent f(x): post result == x ** x")  # exponent not a constant: SMT encoder refuses
    r = run("fn f(x) = x ** x", intent, [2])
    assert r["status"] == "unverified" and r["verdict"]["status"] == "UNSUPPORTED"
    r = run("fn f(x) = x ** x", intent, [2], allow_unverified=True)
    assert r["status"] == "executed_unverified" and r["result"]["output"] == 4
