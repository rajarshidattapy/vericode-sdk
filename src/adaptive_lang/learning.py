"""Learning layer v0. This is bookkeeping, not machine learning:
log repairs -> count recurring ones -> PROPOSE a grammar change -> a human approves or not.
"""
from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path

from .grammar import GrammarStore, Proposal
from .ir import ir_hash


class EventLog:
    def __init__(self, path):
        self.path = Path(path)

    def record(self, event: dict) -> None:
        event = {"ts": time.time(), **event}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps(event) + "\n")

    def events(self) -> list:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]


def recurring(log: EventLog, min_count: int = 3) -> list:
    """Repairs that were applied AND accepted, by (rule, detail), most common first."""
    counts = Counter()
    for e in log.events():
        if e.get("kind") == "repair" and e.get("outcome") == "accepted":
            for rule, detail in e.get("applied", []):
                counts[(rule, detail)] += 1
    return [(k, n) for k, n in counts.most_common() if n >= min_count]


def propose(log: EventLog, store: GrammarStore, min_count: int = 3) -> list:
    """Turn recurring accepted repairs into pending proposals. Nothing is applied here."""
    grammar = store.load()
    proposals = []
    for (rule, detail), n in recurring(log, min_count):
        change = None
        if rule == "keyword_typo":
            typo, kw = detail.split("->")
            if typo not in grammar["keywords"][kw]:
                change = {"add_keyword_alias": [kw, typo]}
        elif rule == "missing_colon" and not grammar["optional_colon"]:
            change = {"optional_colon": True}
        elif rule == "missing_return" and not grammar["optional_return"]:
            change = {"optional_return": True}
        if change:
            proposals.append(Proposal(f"p-{rule}-{abs(hash(detail)) % 10**6}", store.current_version, change, rule, n))
    return proposals


def regression_gate(corpus: list, compile_ir):
    """Build a `check(old, new)` for GrammarStore.approve.

    corpus: list of source strings. compile_ir(source, grammar) -> Func or None (full parse+repair).
    A change is rejected if ANY corpus program that had an IR under the old grammar gets a different IR
    under the new one (meaning must not change). Programs that previously failed may now succeed.
    """
    def check(old: dict, new: dict):
        for src in corpus:
            before, after = compile_ir(src, old), compile_ir(src, new)
            if before is not None and (after is None or ir_hash(before) != ir_hash(after)):
                return False, f"IR changed or lost for corpus program: {src!r}"
        return True, f"{len(corpus)} corpus programs: IR unchanged"
    return check
