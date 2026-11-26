"""Experimental adaptive language prototype built on Vericode. See README (branch adaptive-language-prototype)."""
from .grammar import ApprovalError, GrammarStore, Proposal
from .intent import Intent, parse_intent
from .ir import Func, ir_hash, to_python
from .learning import EventLog, propose, recurring, regression_gate
from .parser import ParseError, parse
from .pipeline import compile_ir, run
from .repair import repair_candidates

__all__ = ["ApprovalError", "EventLog", "Func", "GrammarStore", "Intent", "ParseError", "Proposal", "compile_ir",
           "ir_hash", "parse", "parse_intent", "propose", "recurring", "regression_gate", "repair_candidates",
           "run", "to_python"]
