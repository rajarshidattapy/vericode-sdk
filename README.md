# vericode-sdk: adaptive-language-prototype (research branch)

> **This is an experimental research branch.** `main` still contains the original Vericode SDK, unchanged.
> Everything under `src/vericode/`, `tests/test_core.py`, `pyproject.toml` and `public/` on this branch is
> identical to `main`. All new work lives in `src/adaptive_lang/` and `tests/adaptive/`. This branch is not meant to be merged into `main`.
> The original SDK README is kept in full [below](#original-vericode-sdk-readme).

## Research direction: an adaptive, self-improving programming language

Idea: programming driven by **intent** rather than rigid syntax. A language that understands the intended
program structure, repairs syntax mistakes, notices recurring mistakes, and proposes grammar improvements over time,
while its **canonical semantics stay fixed**. Syntax may evolve. Program meaning must never change automatically.

### Architecture (six layers)

| # | Layer | Role | Reuses from Vericode |
|---|-------|------|----------------------|
| 1 | Intent | what the developer wants, as a contract | `spec_from_contract`, `Spec` |
| 2 | Adaptive syntax | tolerant parse, diagnostics, candidate repairs | none (new) |
| 3 | Canonical AST / IR | one stable form for all surface syntaxes | none (new) |
| 4 | Verification | check the program and the repair choice | `differential_analysis`, `run_fuzz_inputs`, `verify` (z3) |
| 5 | Execution | run only after validation | `run_fuzz_input` sandbox |
| 6 | Learning | log repairs, count patterns, propose grammar changes | none (new) |

### Safety boundaries

- Grammar changes never apply on their own. A change is a *proposal*; accepting it needs a named approver and a passing regression gate.
- The gate rejects a grammar change if any corpus program gets a different IR (meaning) under the new grammar.
- Grammars are versioned files (`vNNNN.json`); old versions are kept and `rollback` restores one.
- Repairs are auto-applied only when every repair candidate yields the same IR, or (for different IRs) when Vericode's differential analysis finds them behaviorally identical on all fuzz inputs. Otherwise the pipeline stops and lists the candidates for a human to pick.
- Nothing executes unless Vericode's z3 check returns UNSAT (verified) for the stated contract, the inputs satisfy the preconditions, and the program is not counterexampled. `allow_unverified=True` is an explicit opt-in.

### Implementation status (this branch)

**Implemented and tested** (`pytest`: 5 original + 17 new tests):
- FlexLang, a tiny expression-function language with three surface forms (`def f(x): return ...`, `fn f(x) = ...`, `f x -> ...`) that normalize to one frozen IR with a stable hash.
- Rule-based repair for: keyword typos, missing `:`, missing `return`, implicit multiplication (`2x`), unbalanced parentheses, missing operators.
- Pipeline: intent contract -> parse/repair -> IR -> Vericode differential analysis + z3 verification -> sandboxed execution gated on the verdict.
- Event log of repairs, counting of recurring accepted repairs, grammar *proposals* for three change types (keyword alias, optional colon, optional return), versioned grammar store with approval gate and rollback.

**Not implemented (proposed):**
- LLM-based intent interpretation (Vericode's `generate_candidates` is not wired in).
- Anything resembling machine learning. The "learning layer" is logging plus counting rule hits. It does not learn new repair rules or generalize.
- Partial-program checking during generation (the Generative Compilation idea).
- Verification beyond Vericode's SMT subset: no loops, lists, strings, or integer semantics (the encoder uses reals).
- Unambiguity proofs for specifications (the Djinnlang idea) and verifier-feedback training (the AlphaVerus idea).

**Known limitations, inherited from Vericode and checked in tests:**
- "Verified" means z3 returned UNSAT for the encoded subset against the stated contract. It is not a proof that the contract matches the developer's real intent.
- The encoder treats division as total, so a program can verify yet raise `ZeroDivisionError` at runtime. The pipeline reports that as `execution_error` and does not call it a success.
- Agreement of repair candidates on fuzz inputs is evidence, not proof.

### Try it

```bash
pip install -e . pytest
pytest                              # original tests and tests/adaptive
cd src && python -m adaptive_lang.demo
```

```python
from adaptive_lang import parse_intent, run

intent = parse_intent("intent double(x): post result == x * 2")
run("def double(x) retrun x*2", intent, [21])   # repaired, verified, executed -> 42
run("fn double(x) = x * 3", intent, [21])       # rejected with a counterexample, never executed
run("fn double(x) = x 2", intent, [21])         # ambiguous repair, stops and lists candidates
```

### Roadmap

1. Wire optional LLM intent interpretation into Layer 1 through `generate_candidates` (tests with a stub LLM).
2. Grow FlexLang past single expressions (statements, assignment, loops) alongside matching SMT encoder support.
3. Integer semantics and division-by-zero obligations in the SMT encoding.
4. Mine real error logs; evaluate proposal quality against held-out corpora.
5. Evaluate a sealor-style partial-program check for incremental repair.
6. Specification unambiguity checks.

### Related research

These are related directions that inform this work, not implementations we copy.

- Mündler-Sasahara, N., Venev, H., Song, D., Vechev, M., He, J. *Generative Compilation: On-the-Fly Compiler Feedback as AI Generates Code* (2026).
  [arXiv:2607.13921](https://arxiv.org/abs/2607.13921). Introduces a *sealor* that turns a partial program into a complete one a standard compiler can diagnose, giving compiler feedback during generation. Mechanized in Lean on a Rust-like core; evaluated on Rust. Relevance: feedback on incomplete or broken programs, which is what our adaptive syntax layer needs.
- Aggarwal, P. et al. *AlphaVerus: Bootstrapping Formally Verified Code Generation through Self-Improving Translation and Treefinement*. ICML 2025.
  [arXiv:2412.06176](https://arxiv.org/abs/2412.06176), [PMLR v267](https://proceedings.mlr.press/v267/aggarwal25a.html). A verifier-in-the-loop self-improvement cycle for verified Rust (Verus). Relevance: how verifier feedback can drive iterative improvement.
- *Djinnlang: Higher-Level Programming by Unambiguous Specification with an LLM in the Compiler* (2026).
  [PDF](https://people.seas.harvard.edu/~chong/pubs/vericodegen2026djinnlang.pdf), [arXiv:2609.23954](https://arxiv.org/abs/2609.23954). Specifications as the programming language, with a proof that the spec fixes program behavior. Relevance: our rule that canonical semantics must stay stable.
- He, Y., Wang, E., Wang, J., Ouyang, X., Chen, H. *Code Generation by Differential Test Time Scaling*, [arXiv:2605.20473](https://arxiv.org/pdf/2605.20473v1). The basis of Vericode itself (see below).

---

# Original Vericode SDK README

## vericode-sdk
small SDK that runs LLM-generated code through fuzzing and formal verification to catch issues, find counterexamples, or prove it’s correct before execution..

### Install

```bash
pip install vericode-sdk
```

```python
from vericode import differential_analysis, generate_candidates, select_candidate, spec_from_contract, verify

candidates = generate_candidates("Return the area of a circle", llm, n=5, func_name="area")
chosen = select_candidate(differential_analysis(candidates, "area", arity=1))
spec = spec_from_contract("area", ["r"], "r >= 0\nresult == pi * r * r")

print(verify(chosen["code"], spec))
```

`llm` is any callable that takes a prompt string and returns a completion string.

### Architecture

![architecture](public/arch.png)

vericode-sdk builds on the test-time scaling approach from
[*Code Generation by Differential Test Time Scaling*](https://arxiv.org/pdf/2605.20473v1) (DIFFCODEGEN).
The paper's idea: sampling an LLM multiple times for the same coding task produces candidates that share
the same intended behavior but differ in implementation. Rather than spending extra LLM calls to judge which
candidate is best, DIFFCODEGEN treats the candidates as a differential-testing problem — it fuzzes one
candidate with coverage-guided input generation, runs every candidate on those inputs, clusters candidates by
how similarly they behave, and picks the medoid of the largest cluster as the selected output. This gets a
pseudo-oracle "for free," without any additional model inference.

vericode-sdk implements that pipeline (`generate_candidates` → `differential_analysis` → `select_candidate`)
and extends it with a **formal verification layer** on top of the selected candidate:

1. **Candidate generation** (`generate_candidates`) — sample diverse candidates from an LLM for the same
   natural-language requirement.
2. **Differential analysis** (`differential_analysis`, `run_fuzz_input(s)`) — coverage-guided fuzzing
   synthesizes inputs, runs all candidates on them, and records their behavioral traces.
3. **Clustering & selection** (`select_candidate`) — candidates are clustered by behavioral distance; the
   medoid of the largest cluster is selected as the most likely-correct implementation, with no extra LLM
   inference.
4. **Specification derivation** (`spec_from_contract`, `spec_from_requirement`, `Spec`) — unlike DIFFCODEGEN,
   which stops at empirical candidate selection, vericode-sdk turns the natural-language requirement (or an
   explicit pre/post-condition contract) into a formal `Spec`.
5. **SMT solving** (`solve`) — the selected candidate and its spec are encoded and checked with an SMT solver.
6. **Verdict interpretation** (`interpret`, `verify`) — the solver result is interpreted as proven-correct,
   or as a concrete counterexample showing an input that violates the spec.

In short: DIFFCODEGEN selects the best candidate by behavior alone; vericode-sdk adds a second pass that
either formally proves the selected candidate correct against a derived specification or produces a
counterexample, rather than relying solely on dynamic/behavioral agreement between candidates.

### References

- He, Y., Wang, E., Wang, J., Ouyang, X., & Chen, H. *Code Generation by Differential Test Time Scaling*.
  [arXiv:2605.20473v1](https://arxiv.org/pdf/2605.20473v1) [cs.SE].

### Release

**Automatic (recommended):** one-time, add a trusted publisher on PyPI
(owner `rajarshidattapy`, repo `vericode-sdk`, workflow `publish.yml`, environment `pypi`).
Then bump `version` in `pyproject.toml` + `src/vericode/__init__.py`, tag, and publish a GitHub release.

**Manual:**

```bash
pip install -e ".[dev]"
pytest
python -m build
twine upload dist/*   # username: __token__, password: your PyPI API token
```
