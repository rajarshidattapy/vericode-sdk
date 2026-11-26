"""Strict parser (per grammar version) from FlexLang surface forms to the canonical IR.

Surface forms (all normalize to the same IR):
  A  def f(x, y): return x * 2
  B  fn f(x, y) = x * 2
  C  f x y -> x * 2
Expressions: + - * / ** (also ^), comparisons, `if c then a else b` or `a if c else b`
(top level only), calls to abs/min/max, numbers, names.
"""
from __future__ import annotations

import re
from fractions import Fraction
from typing import Optional

from .ir import BinOp, Call, Cmp, Func, IfExp, Name, Neg, Num

CALLS = {"abs", "min", "max"}
TOKEN = re.compile(r"\s*(?:(\d+\.\d*|\.\d+|\d+)|([A-Za-z_]\w*)|(\*\*|<=|>=|==|!=|[-+*/^(),<>]))")


class ParseError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


def tokenize(text: str) -> list:
    tokens, pos = [], 0
    text = text.rstrip()
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m:
            raise ParseError("bad_token", f"unexpected character {text[pos:].strip()[:1]!r}")
        pos = m.end()
        if m.group(1) is not None:
            tokens.append(("num", m.group(1)))
        elif m.group(2) is not None:
            tokens.append(("name", m.group(2)))
        else:
            tokens.append(("op", "**" if m.group(3) == "^" else m.group(3)))
    return tokens


def canon_number(text: str) -> str:
    frac = Fraction(text)
    return str(frac.numerator) if frac.denominator == 1 else text


class _Expr:
    def __init__(self, tokens: list, names: set, kw: dict):
        self.t, self.i, self.names, self.kw = tokens, 0, names, kw

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def is_kw(self, key: str) -> bool:
        kind, val = self.peek()
        return kind == "name" and val in self.kw[key]

    def expect_op(self, op: str):
        if self.peek() != ("op", op):
            raise ParseError("syntax", f"expected {op!r}")
        self.i += 1

    def top(self):
        if self.is_kw("if"):
            self.take()
            test = self.cmp()
            if not self.is_kw("then"):
                raise ParseError("syntax", "expected 'then'")
            self.take()
            then = self.cmp()
            if not self.is_kw("else"):
                raise ParseError("syntax", "expected 'else'")
            self.take()
            node = IfExp(test, then, self.cmp())
        else:
            node = self.cmp()
            if self.is_kw("if"):
                self.take()
                test = self.cmp()
                if not self.is_kw("else"):
                    raise ParseError("syntax", "expected 'else'")
                self.take()
                node = IfExp(test, node, self.cmp())
        if self.i != len(self.t):
            raise ParseError("syntax", f"unexpected {self.peek()[1]!r}")
        return node

    def cmp(self):
        left = self.add()
        kind, val = self.peek()
        if kind == "op" and val in ("<", "<=", ">", ">=", "==", "!="):
            self.take()
            return Cmp(val, left, self.add())
        return left

    def add(self):
        node = self.mul()
        while self.peek()[0] == "op" and self.peek()[1] in ("+", "-"):
            node = BinOp(self.take()[1], node, self.mul())
        return node

    def mul(self):
        node = self.unary()
        while self.peek()[0] == "op" and self.peek()[1] in ("*", "/"):
            node = BinOp(self.take()[1], node, self.unary())
        return node

    def unary(self):
        if self.peek() == ("op", "-"):
            self.take()
            return Neg(self.unary())
        return self.power()

    def power(self):
        base = self.atom()
        if self.peek() == ("op", "**"):
            self.take()
            return BinOp("**", base, self.unary())
        return base

    def atom(self):
        kind, val = self.take()
        if kind == "num":
            return Num(canon_number(val))
        if kind == "name":
            if self.peek() == ("op", "(") and val in CALLS:
                self.take()
                args = [self.cmp()]
                while self.peek() == ("op", ","):
                    self.take()
                    args.append(self.cmp())
                self.expect_op(")")
                return Call(val, tuple(args))
            if val in self.names or val == "pi":
                return Name(val)
            raise ParseError("unknown_name", f"unknown name {val!r}")
        if (kind, val) == ("op", "("):
            node = self.cmp()
            self.expect_op(")")
            return node
        raise ParseError("syntax", "expected an expression")


FORM_A = re.compile(r"^\s*(\w+)\s+(\w+)\s*\(([^)]*)\)\s*(:?)(.*)$", re.DOTALL)
FORM_B = re.compile(r"^\s*(\w+)\s+(\w+)\s*\(([^)]*)\)\s*=(.*)$", re.DOTALL)
FORM_C = re.compile(r"^\s*(\w+)((?:\s+\w+)*)\s*->(.*)$", re.DOTALL)


def _params(text: str) -> tuple:
    items = [p.strip() for p in text.split(",") if p.strip()]
    for p in items:
        if not re.fullmatch(r"[A-Za-z_]\w*", p):
            raise ParseError("syntax", f"bad parameter {p!r}")
    return tuple(items)


def parse(source: str, grammar: dict) -> Func:
    kw = grammar["keywords"]
    source = source.strip()
    if not source:
        raise ParseError("syntax", "empty program")
    m = FORM_B.match(source)
    if m and m.group(1) in kw["fn"]:
        name, params, body = m.group(2), _params(m.group(3)), m.group(4)
    else:
        m = FORM_A.match(source)
        if m and m.group(1) in kw["def"]:
            name, params, colon, body = m.group(2), _params(m.group(3)), m.group(4), m.group(5)
            if not colon and not grammar.get("optional_colon"):
                raise ParseError("missing_colon", "expected ':' after def header")
            body = body.strip()
            first = body.split(None, 1)
            if first and first[0] in kw["return"]:
                body = first[1] if len(first) > 1 else ""
            elif not grammar.get("optional_return"):
                raise ParseError("missing_return", "expected 'return'")
        else:
            m = FORM_C.match(source)
            if not m or m.group(1) in kw["def"] + kw["fn"] + kw["return"]:
                raise ParseError("syntax", "unrecognized definition form")
            name, params, body = m.group(1), tuple(m.group(2).split()), m.group(3)
    tokens = tokenize(body)
    return Func(name, params, _Expr(tokens, set(params), kw).top())
