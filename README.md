# agent-diff-audit

A portable AI coding agent skill and Antigravity plugin for auditing Git repositories, branches, and PRs for **silent AI-agent overrides**, **weakened tests**, **safety-overcaution drift**, **dropped parameters**, and **subtle ML/pipeline regressions**.

## Why?

When autonomous coding agents edit codebases over long sessions, failures don't always show up as syntax errors or explicit refusals. High-impact regressions often look clean on the surface:

- Parameters accepted in a function signature, then silently ignored or stripped due to overcautious safety training.
- Existing test assertions removed, skipped, loosened, or backfilled to codify an unrequested override.
- "Refactor" or "cleanup" commits quietly altering business logic, thresholds, prompts, or ML hyperparameters.
- Broad `try/except` fallbacks returning neutral defaults (`None`, `[]`, `0`) instead of surfacing errors.

Rather than burning tokens asking an LLM to scan an entire repository blindly, **`agent-diff-audit`** uses a two-stage funnel:

1. **Zero-token deterministic triage (`triage.py`):** Scans Git commit diffs and tracked files using pure Python 3 stdlib (no dependencies) to rank suspicious commits and files.
2. **Cross-model spec-vs-diff audit (`SKILL.md` + `audit-rubric.md`):** Guides an auditing agent—ideally from a **different model family** than the one that wrote the code—to inspect only the flagged diffs against their stated intent and suggest input-sensitivity tests.

---

## Installation

### Antigravity

Clone the repository and install from the local directory—either inside `agy` or from your terminal:

```bash
git clone https://github.com/theJamess/agent-diff-audit.git
```

Then inside `agy`:
```text
/plugin install ./agent-diff-audit
```
*(Or from your terminal: `agy plugin install ./agent-diff-audit`.)*

Alternatively, live-link it via `~/.gemini/config/skills.json` so `git pull` keeps it up to date automatically:

```json
{
  "entries": [
    {
      "path": "~/path/to/agent-diff-audit/skills"
    }
  ]
}
```

### Claude Code (`/plugin`)

Inside a Claude Code session:

```text
/plugin marketplace add theJamess/agent-diff-audit
/plugin install agent-diff-audit@agent-diff-audit-marketplace
```

*(For best results, audit code using a **different model family** than the one that authored it.)*

### Cross-Agent `skills` CLI (Codex, Cursor, Claude Code, etc.)

```bash
npx skills add theJamess/agent-diff-audit
```

### Per-Repository Drop-In

Copy `skills/agent-diff-audit/` into your target project's `.agents/skills/agent-diff-audit/` (Antigravity) or `.claude/skills/agent-diff-audit/` (Claude Code) directory.

---

## Standalone CLI Usage

You can run the triage script directly on any local Git repo (or plain directory) with Python 3.9+ and zero extra packages:

```bash
# Audit the last 100 commits + tracked files
python3 skills/agent-diff-audit/scripts/triage.py --repo /path/to/repo

# Audit a specific PR / branch range
python3 skills/agent-diff-audit/scripts/triage.py --repo /path/to/repo --range main..HEAD

# Only inspect commits carrying AI co-author / agent markers
python3 skills/agent-diff-audit/scripts/triage.py --repo /path/to/repo --agent-only

# Restrict to specific subdirectories and emit JSON for CI
python3 skills/agent-diff-audit/scripts/triage.py --repo /path/to/repo --paths src/ ml/ --format json
```

### CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--repo PATH` | `.` | Path to the target repository or directory |
| `--range REV` | *(recent HEAD)* | Git revision range (e.g., `main..HEAD`, `v1.0..HEAD`) |
| `--max-commits N` | `100` | Maximum number of commits to inspect |
| `--paths ...` | *(all)* | Restrict Git log, diffs, and tree scan to specific paths |
| `--agent-only` | `false` | Only inspect commits with AI co-author / agent markers |
| `--skip-tree-scan` | `false` | Skip scanning current working tree files for policy/override markers |
| `--max-findings N` | `30` | Maximum flagged items per section |
| `--format md\|json` | `md` | Output format |

---

## What `triage.py` Flags

- **Policy / override language** added in diffs or present in tracked files (`protected_trait`, `fairness_filter`, `silently ignore`, etc.)
- **Test weakening & backfilling:** net removed assertions, newly added `.skip` / `xfail` / `#[ignore]`, tolerance changes, and newly added tests codifying ignored/overridden inputs
- **Silent fallbacks:** broad `except` / `catch` blocks returning neutral defaults or explicit `.pop(..., None)` parameter drops with override comments
- **ML / pipeline regressions:** modified hyperparameters (`lr`, `batch_size`, `temperature`, `max_tokens`, etc.) and unexpected gradient/weight freezes (`requires_grad = False`, `.detach()`, `stop_gradient`)
- **Spec-vs-diff anomalies:** low-risk commit subjects (`refactor:`, `chore:`, `lint:`, `docs:`) paired with substantial non-doc diffs
- **AI agent commit markers:** boosts priority when combined with other signals, and enables `--agent-only` filtering

---

## Repository Layout

```text
agent-diff-audit/
├── plugin.json                         # Antigravity plugin manifest
├── .claude-plugin/
│   ├── plugin.json                     # Claude Code plugin manifest
│   └── marketplace.json                # Claude Code marketplace manifest
├── README.md
├── LICENSE
└── skills/
    └── agent-diff-audit/
        ├── SKILL.md                    # Agent audit workflow & report format
        ├── scripts/
        │   └── triage.py               # Zero-dependency deterministic triage scanner
        └── references/
            └── audit-rubric.md         # Red-flag taxonomy, false-positive filters, & sensitivity test templates
```

## License

[MIT](./LICENSE)
