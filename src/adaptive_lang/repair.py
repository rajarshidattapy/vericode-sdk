"""Rule-based syntax repair. Produces candidate source rewrites; never decides on its own
when candidates could mean different things (see pipeline: differential check)."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from .parser import FORM_A, FORM_B, FORM_C, ParseError, parse

MAX_VARIANTS = 24


@dataclass
class Repair:
    source: str
    applied: list = field(default_factory=list)  # [(rule, detail)]
    ambiguous: bool = False


def _split(src: str):
    """(header, body) using the tolerant header shapes."""
    m = re.match(r"^(\s*fn\s+\w+\s*\([^)]*\)\s*=)(.*)$", src, re.DOTALL)
    if m:
        return m.group(1), m.group(2)
    m = re.match(r"^(\s*def\s+\w+\s*\([^)]*\)\s*:?)(.*)$", src, re.DOTALL)
    if m:
        return m.group(1), m.group(2)
    m = re.match(r"^(\s*\w+(?:\s+\w+)*\s*->)(.*)$", src, re.DOTALL)
    if m:
        return m.group(1), m.group(2)
    return "", src


def _names(src: str) -> set:
    names = set(re.findall(r"\b(?:def|fn)\s+(\w+)", src))
    m = re.search(r"\(([^)]*)\)", src)
    if m:
        names |= {p.strip() for p in m.group(1).split(",") if p.strip()}
    m = FORM_C.match(src)
    if m and not names:
        names |= {m.group(1)} | set(m.group(2).split())
    return names


def rule_keyword_typo(src, grammar):
    known = {a: k for k, aliases in grammar["keywords"].items() for a in aliases}
    names = _names(src) | {"abs", "min", "max"}
    out, changed = [], []

    def fix(m):
        w = m.group(0)
        if w in known or w in names or len(w) < 3:
            return w
        close = {known[c] for c in difflib.get_close_matches(w, list(known), n=3, cutoff=0.75)}
        if len(close) == 1:
            kw = close.pop()
            changed.append((w, kw))
            return grammar["keywords"][kw][0]
        return w

    new = re.sub(r"[A-Za-z_]\w*", fix, src)
    if not changed:
        return []
    return [Repair(new, [("keyword_typo", f"{a}->{b}") for a, b in changed])]


def rule_missing_colon(src, grammar):
    m = re.match(r"^(\s*def\s+\w+\s*\([^)]*\))(\s*)([^:\s].*)$", src, re.DOTALL)
    if m and not m.group(3).startswith("="):
        return [Repair(f"{m.group(1)}: {m.group(3)}", [("missing_colon", "def header")])]
    return []


def rule_missing_return(src, grammar):
    m = re.match(r"^(\s*def\s+\w+\s*\([^)]*\)\s*:)(.*)$", src, re.DOTALL)
    if m:
        body = m.group(2).strip()
        first = body.split(None, 1)[0] if body else ""
        if body and first not in grammar["keywords"]["return"]:
            return [Repair(f"{m.group(1)} return {body}", [("missing_return", "def body")])]
    return []


def rule_implicit_mul(src, grammar):
    head, body = _split(src)
    new = re.sub(r"(\d)\s*([A-Za-z_(])", r"\1*\2", body) if re.search(r"\d[A-Za-z_(]", body) else body
    if new != body:
        return [Repair(head + new, [("implicit_mul", "number followed by name")])]
    return []


def rule_unbalanced_paren(src, grammar):
    head, body = _split(src)
    if body.count("(") <= body.count(")"):
        return []
    # unmatched '(' positions: insert ')' after each following token boundary (ambiguous)
    depth, stack = 0, []
    for i, ch in enumerate(body):
        if ch == "(":
            stack.append(i)
        elif ch == ")" and stack:
            stack.pop()
    start = stack[-1]
    spans = [m.end() for m in re.finditer(r"[A-Za-z_]\w*|\d+\.?\d*|\)", body[start + 1:])]
    cuts = sorted({start + 1 + e for e in spans} | {len(body.rstrip())})
    return [Repair(head + body[:c] + ")" + body[c:], [("unbalanced_paren", f"close at {c}")], True) for c in cuts]


def rule_missing_operator(src, grammar):
    head, body = _split(src)
    names = _names(src)
    m = re.search(r"(\b[A-Za-z_]\w*|\d+\.?\d*|\))\s+([A-Za-z_]\w*|\d+\.?\d*|\()", body)
    if not m:
        return []
    kws = {a for al in grammar["keywords"].values() for a in al} | {"abs", "min", "max"}
    if m.group(1) in kws or m.group(2) in kws:
        return []
    if not (m.group(1) in names or m.group(1)[0].isdigit() or m.group(1) == ")"):
        return []
    out = []
    for op in ("+", "-", "*", "/"):
        new = body[: m.start()] + m.group(1) + f" {op} " + m.group(2) + body[m.end():]
        out.append(Repair(head + new, [("missing_operator", f"insert {op}")], True))
    return out


RULES = [rule_keyword_typo, rule_missing_colon, rule_missing_return, rule_implicit_mul,
         rule_unbalanced_paren, rule_missing_operator]


def repair_candidates(src: str, grammar: dict) -> list:
    """Apply rules in order, branching on ambiguous ones. Returns only candidates that parse strictly."""
    frontier = [Repair(src)]
    for rule in RULES:
        nxt = []
        for r in frontier:
            try:
                parse(r.source, grammar)
                nxt.append(r)  # already valid, leave it alone
                continue
            except ParseError:
                pass
            produced = rule(r.source, grammar)
            if not produced:
                nxt.append(r)
                continue
            for p in produced:
                nxt.append(Repair(p.source, r.applied + p.applied, r.ambiguous or p.ambiguous))
        frontier = nxt[:MAX_VARIANTS]
    good, seen = [], set()
    for r in frontier:
        if not r.applied:
            continue
        try:
            parse(r.source, grammar)
        except ParseError:
            continue
        if r.source not in seen:
            seen.add(r.source)
            good.append(r)
    good.sort(key=lambda r: len(r.applied))
    return good
