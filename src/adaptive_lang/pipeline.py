"""Intent -> adaptive parse/repair -> canonical IR -> Vericode verification -> guarded execution."""
from __future__ import annotations

import math
from typing import Optional

import vericode

from .grammar import DEFAULT_GRAMMAR
from .intent import Intent
from .ir import Func, ir_hash, to_python
from .learning import EventLog
from .parser import ParseError, parse
from .repair import repair_candidates


def compile_ir(source: str, grammar: dict = DEFAULT_GRAMMAR) -> Optional[Func]:
    """Parse, repairing only when all repair candidates agree on one IR. None if it cannot be settled."""
    try:
        return parse(source, grammar)
    except ParseError:
        pass
    irs = {}
    for r in repair_candidates(source, grammar):
        f = parse(r.source, grammar)
        irs.setdefault(ir_hash(f), f)
    return next(iter(irs.values())) if len(irs) == 1 else None


def _preconditions_hold(spec, args) -> bool:
    env = {"pi": math.pi, "abs": abs, "min": min, "max": max, **dict(zip(spec.params, args))}
    return all(bool(eval(c, {"__builtins__": {}}, env)) for c in spec.preconditions)


def run(source: str, intent: Intent, args: list, grammar: dict = DEFAULT_GRAMMAR,
        log: Optional[EventLog] = None, allow_unverified: bool = False, choose: Optional[int] = None) -> dict:
    """Returns a dict with `status`:
    parse_failed | ambiguous | intent_mismatch | rejected (counterexample) | unverified | precondition_failed
    | executed | executed_unverified | execution_error.  Execution happens only for executed / executed_unverified.
    `choose` selects one of the listed ambiguous candidates (a human decision).
    """
    out: dict = {"repairs": [], "source_used": source}
    applied, repaired = [], False
    try:
        func = parse(source, grammar)
    except ParseError as err:
        cands = repair_candidates(source, grammar)
        if not cands:
            if log:
                log.record({"kind": "repair", "outcome": "failed", "error": err.kind, "source": source})
            return {**out, "status": "parse_failed", "error": err.message, "error_kind": err.kind}
        funcs = [parse(c.source, grammar) for c in cands]
        pycodes = [to_python(f) for f in funcs]
        distinct = {ir_hash(f) for f in funcs}
        pick = 0
        if choose is not None:
            pick = choose
        elif len(distinct) > 1:
            # Vericode differential analysis: do the repair candidates behave the same?
            analysis = vericode.differential_analysis(pycodes, funcs[0].name, arity=len(funcs[0].params))
            if min(analysis["agreement"]) < 1.0:
                out["candidates"] = [{"source": c.source, "applied": c.applied} for c in cands]
                if log:
                    log.record({"kind": "repair", "outcome": "ambiguous", "error": err.kind, "source": source})
                return {**out, "status": "ambiguous", "agreement": analysis["agreement"]}
            # agree on all fuzz inputs; take the cheapest. (Agreement on sampled inputs is evidence, not proof.)
            out["note"] = "repair candidates agreed on all fuzz inputs; cheapest chosen"
        func, applied, repaired = funcs[pick], cands[pick].applied, True
        out["repairs"] = applied
        out["source_used"] = cands[pick].source
    out["ir_hash"] = ir_hash(func)
    code = to_python(func)
    out["python"] = code

    if func.name != intent.func_name or len(func.params) != len(intent.params):
        return {**out, "status": "intent_mismatch", "error": "function name/arity differs from the intent"}
    spec = intent.to_spec()
    spec.params = list(func.params)

    verified, verdict = False, None
    try:
        verdict = vericode.verify(code, spec)
        verified = verdict["verified"]
    except ValueError as exc:
        verdict = {"status": "UNSUPPORTED", "verified": False, "counterexample": None, "error": str(exc)}
    out["verdict"] = verdict
    if repaired and log:
        log.record({"kind": "repair", "outcome": "accepted" if verified else "unverified", "applied": applied,
                    "source": source, "repaired": out["source_used"]})
    if verdict["status"] == "SAT":
        return {**out, "status": "rejected"}
    if not verified and not allow_unverified:
        return {**out, "status": "unverified"}
    if not _preconditions_hold(spec, args):
        return {**out, "status": "precondition_failed"}
    result = vericode.run_fuzz_input(code, func.name, args)
    if result.get("error"):
        # e.g. division by zero: Vericode's SMT encoding uses total real division, so a "verified" program can
        # still raise at runtime. Report it rather than calling it a success.
        return {**out, "status": "execution_error", "result": result}
    return {**out, "status": "executed" if verified else "executed_unverified", "result": result}
