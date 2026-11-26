"""Intent layer v0: a typed declaration of what the developer wants, as a Vericode contract.

    intent area(r): pre r >= 0; post result == pi * r * r

Interpreting free-text intent with an LLM is PROPOSED, not implemented here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import vericode


@dataclass(frozen=True)
class Intent:
    func_name: str
    params: tuple
    contract: str  # lines accepted by vericode.spec_from_contract

    def to_spec(self):
        return vericode.spec_from_contract(self.func_name, list(self.params), self.contract)


def parse_intent(text: str) -> Intent:
    m = re.match(r"^\s*intent\s+(\w+)\s*\(([^)]*)\)\s*:\s*(.*)$", text.strip(), re.DOTALL)
    if not m:
        raise ValueError("intent must look like: intent f(x): pre <cond>; post <cond using result>")
    lines = []
    for part in (p.strip() for p in re.split(r"[;\n]", m.group(3))):
        if not part:
            continue
        label, _, rest = part.partition(" ")
        if label in ("pre", "post", "inv") and rest.strip():
            lines.append(f"{label}: {rest.strip()}")
        else:
            raise ValueError(f"bad contract clause: {part!r}")
    params = tuple(p.strip() for p in m.group(2).split(",") if p.strip())
    return Intent(m.group(1), params, "\n".join(lines))
