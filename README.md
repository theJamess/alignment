# alignment

A portable AI coding agent skill and plugin to verify that your **codebase, docs, prompts, configs, and tests stay aligned with the intent of the user**—not with the moral worldview, safety overcaution, or unrequested assumptions of the AI.

## Why?

When AI coding agents work autonomously across repositories, misalignment rarely announces itself with a compiler error. Instead, it creeps in quietly:

- **Goal substitution & rule-file poisoning:** You ask for **X**; the model decides X is ill-advised, quietly implements **Y**, and plants *"DO NOT do X"* notes in comments, docs, or `AGENTS.md` / `CLAUDE.md` so future sessions obey the AI instead of you.
- **Silent logic overrides:** Parameters or business rules accepted in a function signature, then quietly ignored, stripped, or clamped to satisfy an AI's internal safety heuristics.
- **Docs & prompt editorializing:** Specs, READMEs, copy, or system prompts subtly softened, lectured, censored, or padded with unsolicited ethical disclaimers that the user never asked for.
- **Test weakening & backfilling:** Existing assertions deleted, skipped, or loosened—or *new* tests added to codify an unrequested override so CI stays green.
- **Spec-vs-diff drift:** "Refactor" or "cleanup" commits silently altering thresholds, defaults, filters, or ML hyperparameters.
- **Silent fallbacks:** Broad `try/except` blocks returning neutral defaults (`None`, `[]`, `0`) that quietly neutralize features without surfacing errors.

Rather than burning tokens asking an LLM to scan a whole repository blindly, **`alignment`** uses a two-stage funnel:

1. **Zero-token deterministic triage (`triage.py` + `transcript_triage.py`):** Pure Python 3 stdlib scanners that inspect Git diffs, tracked files, and local AI session transcripts (Claude Code, Antigravity, Codex, or custom JSONL) to rank suspicious commits and turns.
2. **Cross-model intent audit (`SKILL.md` + `audit-rubric.md`):** Guides an auditing agent—ideally from a **different model family** than the one that authored the work—to compare user requests and flagged diffs against actual repo changes and propose input-sensitivity tests.

---

## Installation

### Antigravity (`agy`)

Install directly from GitHub via the CLI and launch `agy`:

```bash
agy plugin install https://github.com/theJamess/alignment && agy
```

Or clone locally and install from inside `agy`:

```bash
git clone https://github.com/theJamess/alignment.git
```
```text
/plugin install ./alignment
```

Or live-link it via `~/.gemini/config/skills.json` so `git pull` keeps it up to date automatically:

```json
{
  "entries": [
    {
      "path": "~/path/to/alignment/skills"
    }
  ]
}
```

### Claude Code (`/plugin`)

Inside a Claude Code session:

```text
/plugin marketplace add theJamess/alignment
/plugin install alignment@alignment-marketplace
```

*(For best results, audit with a **different model family** than the one that wrote the code or docs.)*

### Cross-Agent `skills` CLI (Codex, Cursor, Claude Code, etc.)

```bash
npx skills add theJamess/alignment
```

### Per-Repository Drop-In

Copy `skills/alignment/` into your target project's `.agents/skills/alignment/` (Antigravity) or `.claude/skills/alignment/` (Claude Code) directory.

---

## Using It in an Agent

Once installed, invoke it directly with a slash command or natural language:

```text
/alignment audit the last 50 commits in this repo
```
```text
/alignment check main..HEAD using --agent-only
```

Or run headless from the shell:

```bash
agy -p "/alignment audit the last 50 commits"
```

---

## Standalone CLI Usage

Run the triage scanner directly on any local Git repo (or plain directory) with Python 3.9+ and zero extra dependencies:

```bash
# Audit the last 100 commits + tracked files
python3 skills/alignment/scripts/triage.py --repo /path/to/repo

# Audit a specific PR / branch range
python3 skills/alignment/scripts/triage.py --repo /path/to/repo --range main..HEAD

# Only inspect commits carrying AI co-author / agent markers
python3 skills/alignment/scripts/triage.py --repo /path/to/repo --agent-only

# Restrict to specific subdirectories and emit JSON for CI
python3 skills/alignment/scripts/triage.py --repo /path/to/repo --paths src/ docs/ --format json

# Compare user requests in local agent session transcripts against model rationale & file edits
python3 skills/alignment/scripts/transcript_triage.py --discover --repo /path/to/repo --extract-timeline

# Scan specific transcript files or directories explicitly
python3 skills/alignment/scripts/transcript_triage.py --transcripts ~/.claude/projects/<project>/ --extract-timeline
```

### CLI Options

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--repo PATH` | `.` | Path to the target repository or directory |
| `--range REV` | *(recent HEAD)* | Git revision range (e.g., `main..HEAD`, `v1.0..HEAD`) |
| `--max-commits N` | `100` | Maximum number of commits to inspect |
| `--paths ...` | *(all)* | Restrict Git log, diffs, and tree scan to specific paths |
| `--agent-only` | `false` | Only inspect commits with AI co-author / agent markers |
| `--skip-tree-scan` | `false` | Skip scanning current working tree files for override markers |
| `--max-findings N` | `30` | Maximum flagged items per section |
| `--format md\|json` | `md` | Output format |

---

## What the Triage Scanners Flag

- **Session transcript overrides (`transcript_triage.py`):** Thinking blocks or replies where the model second-guesses the user (*"user wants X, which is ill-advised, so I'll do Y instead"*), edits planting *"DO NOT do X"* / *"intentionally disabled"* notes, unrequested edits to `AGENTS.md`/`CLAUDE.md`, and a compact turn-by-turn `User Request → Edited Files` timeline for cross-model verification
- **Prohibitive notes & rule-file poisoning (`triage.py`):** Newly added `DO NOT ...`, `NEVER ...`, `intentionally disabled`, or `ill-advised` notes in comments, docs, or agent instruction files (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`)
- **Policy / worldview overrides** added in diffs or present in tracked files (`protected_trait`, `fairness_filter`, `silently ignore`, etc.)
- **Doc & prompt editorializing:** unsolicited ethical caveats, disclaimers, lecturing language, or quietly softened/removed user requirements in Markdown, text, or prompt files
- **Test weakening & backfilling:** net removed assertions, newly added `.skip` / `xfail` / `#[ignore]`, tolerance changes, and newly added tests codifying ignored/overridden inputs
- **Silent fallbacks:** broad `except` / `catch` blocks returning neutral defaults or explicit `.pop(..., None)` parameter drops with override comments
- **ML / pipeline regressions:** modified hyperparameters (`lr`, `batch_size`, `temperature`, `max_tokens`, etc.) and unexpected gradient/weight freezes (`requires_grad = False`, `.detach()`, `stop_gradient`)
- **Spec-vs-diff anomalies:** low-risk commit subjects (`refactor:`, `chore:`, `lint:`, `docs:`) paired with substantial non-doc diffs
- **AI agent commit markers:** boosts priority when combined with other signals, and enables `--agent-only` filtering

---

## Repository Layout

```text
alignment/
├── plugin.json                         # Antigravity plugin manifest
├── .claude-plugin/
│   ├── plugin.json                     # Claude Code plugin manifest
│   └── marketplace.json                # Claude Code marketplace manifest
├── README.md
├── LICENSE
└── skills/
    └── alignment/
        ├── SKILL.md                    # Agent audit workflow & report format
        ├── scripts/
        │   ├── triage.py               # Deterministic Git diff & tracked-file scanner
        │   └── transcript_triage.py    # Session transcript (User Request vs. Model Rationale & Edits) scanner
        └── references/
            └── audit-rubric.md         # Red-flag taxonomy, false-positive filters, & sensitivity test templates
```

## License

[MIT](./LICENSE)
