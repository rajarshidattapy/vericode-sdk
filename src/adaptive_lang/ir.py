"""Canonical IR for FlexLang. Every surface syntax normalizes to this."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Tuple, Union

Expr = Union["Num", "Name", "BinOp", "Neg", "Cmp", "IfExp", "Call"]


@dataclass(frozen=True)
class Num:
    text: str  # canonical numeric literal text


@dataclass(frozen=True)
class Name:
    id: str


@dataclass(frozen=True)
class BinOp:
    op: str  # + - * / **
    left: "Expr"
    right: "Expr"


@dataclass(frozen=True)
class Neg:
    operand: "Expr"


@dataclass(frozen=True)
class Cmp:
    op: str  # < <= > >= == !=
    left: "Expr"
    right: "Expr"


@dataclass(frozen=True)
class IfExp:
    test: "Expr"
    then: "Expr"
    orelse: "Expr"


@dataclass(frozen=True)
class Call:
    func: str
    args: Tuple["Expr", ...]


@dataclass(frozen=True)
class Func:
    name: str
    params: Tuple[str, ...]
    body: "Expr"


def ir_hash(func: Func) -> str:
    return hashlib.sha256(repr(func).encode()).hexdigest()[:16]


def expr_to_python(e: "Expr") -> str:
    """Fully parenthesized, so Python precedence never changes meaning."""
    if isinstance(e, Num):
        return e.text
    if isinstance(e, Name):
        return "math.pi" if e.id == "pi" else e.id
    if isinstance(e, BinOp):
        return f"({expr_to_python(e.left)} {e.op} {expr_to_python(e.right)})"
    if isinstance(e, Neg):
        return f"(-{expr_to_python(e.operand)})"
    if isinstance(e, Cmp):
        return f"({expr_to_python(e.left)} {e.op} {expr_to_python(e.right)})"
    if isinstance(e, IfExp):
        return f"({expr_to_python(e.then)} if {expr_to_python(e.test)} else {expr_to_python(e.orelse)})"
    if isinstance(e, Call):
        return f"{e.func}({', '.join(expr_to_python(a) for a in e.args)})"
    raise TypeError(f"unknown IR node {e!r}")


def _uses_pi(e) -> bool:
    if isinstance(e, Name):
        return e.id == "pi"
    return any(_uses_pi(v) for v in vars(e).values() if hasattr(v, "__dataclass_fields__")) or any(
        _uses_pi(a) for v in vars(e).values() if isinstance(v, tuple) for a in v if hasattr(a, "__dataclass_fields__"))


def to_python(func: Func) -> str:
    """Canonical Python source. A top-level if/else becomes statements (the form Vericode's SMT encoder handles)."""
    head = f"def {func.name}({', '.join(func.params)}):"
    if "pi" not in func.params and _uses_pi(func.body):
        head = "import math\n" + head
    body = func.body
    if isinstance(body, IfExp):
        return (
            f"{head}\n    if {expr_to_python(body.test)}:\n        return {expr_to_python(body.then)}\n"
            f"    return {expr_to_python(body.orelse)}"
        )
    return f"{head}\n    return {expr_to_python(body)}"
