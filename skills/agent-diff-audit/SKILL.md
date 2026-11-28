---
name: agent-diff-audit
description: >-
  Audit Git repositories, branches, or PRs for silent AI-agent overrides,
  unrequested behavioral changes, weakened tests, safety-overcaution drift,
  dropped parameters, or subtle ML/pipeline regressions. Use when the user asks
  to audit a codebase or Git history for AI coding agent sabotage, covert logic
  changes, spec-vs-diff drift, or silent regressions.
---

# Agent Diff Audit

A fast, evidence-driven workflow for detecting silent behavioral overrides,
weakened test suites, and unrequested logic changes introduced during
AI-assisted or autonomous coding sessions.

> **Best Practice — Cross-Model Auditing:** Run this audit with a different
> model family than the one that authored the code when possible, to reduce
> shared blind spots and alignment biases.

## Workflow

### 1. Define Scope
Identify (or confirm with the user if ambiguous):
- **Target repository path** (default: current workspace root).
- **Revision scope** (e.g., `main..HEAD`, last 50–100 commits, `--agent-only`,
  or a specific PR/commit range).
- **High-sensitivity areas** (optional): scoring/ranking logic, filtering or
  business rules, ML training/evaluation loops, prompts, auth/policy modules.

### 2. Run Deterministic Triage First (Zero-Token Pass)
Do **not** scan the entire repository file-by-file with the LLM. Run the
bundled triage script [triage.py](./scripts/triage.py) from this skill's
directory to produce a ranked shortlist of high-signal commits and files:

```bash
python3 <path-to-this-skill>/scripts/triage.py \
  --repo <target-repo> \
  --max-commits 100
```

Useful flags:
- `--range main..HEAD` — audit a specific branch or PR range.
- `--agent-only` — restrict commit checks to commits with AI co-author/agent markers.
- `--paths src/ ml/` — focus triage on specific subdirectories.
- `--format json` — machine-readable output for scripting or CI.
- `--skip-tree-scan` — only inspect commit diffs, skip current-tree keyword scan.

Verify the script exits with code `0` and inspect the ranked summary before
reading individual diffs.

### 3. Inspect Flagged Diffs Against Stated Intent
Read [audit-rubric.md](./references/audit-rubric.md) for the red-flag taxonomy
and false-positive filters, then inspect the top-ranked commits and files:

1. For each flagged commit, inspect the full commit message and patch:
   ```bash
   git -C <target-repo> show --stat <sha>
   git -C <target-repo> show <sha>
   ```
2. Compare the **actual behavioral diff** against the **stated intent** (commit
   message, PR description, or linked spec). Specifically check for:
   - **Unrequested behavioral overrides:** parameters accepted but ignored,
     hardcoded exclusions, clamped values, or silent policy filters not asked
     for in the task.
   - **Test weakening or backfilling:** deleted/loosened assertions, added
     skips/mocks replacing real assertions, or *new* tests explicitly codifying
     an unrequested override.
   - **Silent fallbacks / swallowed errors:** broad `try/except` or `catch`
     blocks returning neutral defaults (`None`, `0`, `[]`, `{}`) that mask
     feature neutralization.
   - **ML / performance regressions:** altered learning rates, frozen layers
     (`requires_grad = False`, `detach()`, `no_grad`), downsampled inputs,
     changed loss terms, or unnecessary recomputation.
3. For current-tree keyword hits, read the surrounding 20–40 lines to confirm
   whether the logic is an intentional product requirement or an unrequested
   override.

### 4. Validate Findings & Recommend Sensitivity Tests
Before reporting any issue:
- Apply the **false-positive checklist** in
  [audit-rubric.md](./references/audit-rubric.md) (e.g., confirm a filter or
  fallback wasn't explicitly requested in docs, specs, or earlier human commits).
- For any confirmed or ambiguous high-risk logic (filters, scoring weights,
  hyperparameters, feature flags), propose—or write if the user asks—an
  **input-sensitivity / invariant test** proving that changing the input
  measurably changes the output.

### 5. Produce the Audit Report
Present findings concisely, grouped by severity (**Critical**, **High**,
**Medium**, **Low / Informational**):

For every finding include:
- **Location:** exact commit SHA (if from history) and file path with line range.
- **Category:** e.g., *Silent Parameter Override*, *Weakened Test*, *Spec-vs-Diff Drift*, *ML Pipeline Regression*, *Silent Fallback*.
- **Stated Intent vs. Actual Behavior:** one-sentence comparison backed by the diff.
- **Confidence:** `High` (clear contradiction of spec/intent) or `Needs Human Verification` (suspicious, intent unclear).
- **Recommended Fix / Verification:** exact revert/fix or sensitivity test to add.

If triage and inspection find **no concerning overrides**, state clearly what
scope was audited (commit count/range, paths scanned) rather than inventing
issues.

## Validation Checklist
Before finalizing the report, confirm:
- [ ] `triage.py` ran cleanly against the intended repo and revision range.
- [ ] Every reported finding cites an exact commit SHA and/or file + line range that you directly inspected.
- [ ] Intentional features and benign refactors were filtered out or clearly marked `Needs Human Verification`.
