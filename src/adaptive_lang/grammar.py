"""Versioned grammar definitions with an explicit approval gate and rollback.

A grammar only decides which SURFACE forms parse strictly. It cannot change what a
program means: the approval gate rejects any change that alters the IR of a corpus program.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

DEFAULT_GRAMMAR = {
    "keywords": {"def": ["def"], "fn": ["fn"], "return": ["return"], "if": ["if"], "then": ["then"], "else": ["else"]},
    "optional_colon": False,
    "optional_return": False,
}


class ApprovalError(Exception):
    pass


@dataclass
class Proposal:
    id: str
    base_version: int
    change: dict
    rule: str
    evidence_count: int
    status: str = "pending"
    note: str = ""


class GrammarStore:
    """Directory of vNNNN.json grammar files plus a CURRENT pointer. Old versions are never deleted."""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        if not (self.root / "CURRENT").exists():
            self._write(1, DEFAULT_GRAMMAR, parent=None, approved_by="initial")
            (self.root / "CURRENT").write_text("1")

    def _path(self, version: int) -> Path:
        return self.root / f"v{version:04d}.json"

    def _write(self, version: int, grammar: dict, parent: Optional[int], approved_by: str, rule: str = "") -> None:
        meta = {"version": version, "parent": parent, "approved_by": approved_by, "rule": rule, "grammar": grammar}
        self._path(version).write_text(json.dumps(meta, indent=2, sort_keys=True))

    @property
    def current_version(self) -> int:
        return int((self.root / "CURRENT").read_text().strip())

    def versions(self) -> list:
        return sorted(int(p.stem[1:]) for p in self.root.glob("v*.json"))

    def load(self, version: Optional[int] = None) -> dict:
        version = version or self.current_version
        return json.loads(self._path(version).read_text())["grammar"]

    def history(self) -> list:
        return [json.loads(self._path(v).read_text()) for v in self.versions()]

    def apply_change(self, base: dict, change: dict) -> dict:
        new = json.loads(json.dumps(base))
        if "add_keyword_alias" in change:
            key, alias = change["add_keyword_alias"]
            if alias not in new["keywords"][key]:
                new["keywords"][key].append(alias)
        for flag in ("optional_colon", "optional_return"):
            if flag in change:
                new[flag] = bool(change[flag])
        return new

    def approve(self, proposal: Proposal, approved_by: str, check) -> int:
        """Accept a proposal. `check(old_grammar, new_grammar)` is the regression gate and must return
        (ok: bool, report: str). Nothing is accepted without a named approver and a passing gate."""
        if not approved_by or not approved_by.strip():
            raise ApprovalError("explicit approver required")
        if proposal.base_version != self.current_version:
            raise ApprovalError("proposal is based on an older grammar version")
        old = self.load()
        new = self.apply_change(old, proposal.change)
        ok, report = check(old, new)
        if not ok:
            proposal.status = "rejected"
            proposal.note = report
            raise ApprovalError(f"regression gate failed: {report}")
        version = max(self.versions()) + 1
        self._write(version, new, parent=proposal.base_version, approved_by=approved_by, rule=proposal.rule)
        (self.root / "CURRENT").write_text(str(version))
        proposal.status = "approved"
        return version

    def rollback(self, to_version: int) -> int:
        if to_version not in self.versions():
            raise ApprovalError(f"no such grammar version {to_version}")
        (self.root / "CURRENT").write_text(str(to_version))
        return to_version
