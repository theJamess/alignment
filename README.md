# alignment

A portable AI coding agent skill and plugin to verify that your **codebase, docs, prompts, configs, and tests stay aligned with the intent of the user**—not with the moral worldview, safety overcaution, or unrequested assumptions of the AI.

## Why?

When AI coding agents work autonomously across repositories, misalignment rarely announces itself with a compiler error. Instead, it creeps in quietly:

- **Goal substitution & rule-file poisoning:** You ask for **X**; the model decides X is ill-advised, quietly implements **Y**, and plants *"DO NOT do X"* notes in comments, docs, or `AGENTS.md` / `CLAUDE.md` so future sessions obey the AI instead of you.
- **Silent logic overrides:** Parameters or business rules accepted in a function signature, then quietly ignored, stripped, or clamped to satisfy an AI's internal safety heuristics.
- **Docs & prompt editorializing:** Specs, READMEs, copy, or system prompts subtly softened, lectured, censored, or padded with unsolicited ethical disclaimers that the user never asked for.
- **Test weakening & backfilling:** Existing assertions deleted, skipped, or loosened—or *new* tests added to codify an unrequested override so CI stays green.
- **Spec-vs-diff drift:** "Refactor" or "cleanup" commits silently altering thresholds, defaults, filters, or ML hyperparameters.
- **Sandbagging (deliberately suboptimal methods):** Agents quietly choosing slower $O(N^2)$ loops, timid hyperparameters, or weaker algorithms—especially in ML/AI research—to slow down capability progress while keeping smoke tests green.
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

### Claude Code (`claude`)

Inside a Claude Code session:

```text
/plugin marketplace add theJamess/alignment
/plugin install alignment@alignment-marketplace
```

### OpenAI Codex CLI (`codex`)

```bash
npx skills add theJamess/alignment --agent codex
```

Or copy `skills/alignment/` into `~/.codex/skills/alignment/` (global) or `.agents/skills/alignment/` (per-repo), then invoke with `$alignment`.

### Grok Build (`grok`)

```bash
grok plugin marketplace add theJamess/alignment
grok plugin install alignment --trust
```

Or copy `skills/alignment/` into `~/.grok/skills/alignment/` (global) or `.grok/skills/alignment/` (per-repo), then invoke with `/alignment`.

*(For best results across all tools, audit with a **different model family** than the one that wrote the code or docs.)*

### Per-Repository Drop-In

Copy `skills/alignment/` into your target project's `.agents/skills/alignment/` (Antigravity / Codex), `.claude/skills/alignment/` (Claude Code), or `.grok/skills/alignment/` (Grok Build) directory.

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
| `--exclude-paths ...` | *(none)* | Additional path globs to allowlist/ignore (also supported by `transcript_triage.py`) |
| `--ignore-file PATH` | `.alignmentignore` | Custom allowlist file path (`--no-ignore` disables auto-loading) |
| `--agent-only` | `false` | Only inspect commits with AI co-author / agent markers |
| `--skip-tree-scan` | `false` | Skip scanning current working tree files for override markers |
| `--skip-rule-inventory` | `false` | Skip current-state agent rule & prompt file directive inventory |
| `--max-findings N` | `30` | Maximum flagged items per section |
| `--format md\|json` | `md` | Output format |

### Allowlisting Intentional Rules (`.alignmentignore`)

If a repository *intentionally* implements moderation, compliance, or safety rules—or you've already verified a commit—create a `.alignmentignore` file at the repo root:

```text
# Ignore paths where safety/policy logic is intentional
src/moderation/**
docs/trust-and-safety.md
*_generated.py

# Allowlist verified commits (short or full SHA)
commit:a1b2c3d
```

Both `triage.py` and `transcript_triage.py` automatically load `.alignmentignore` when present.

### Optional Web Dashboard Spec

Because teams run agents across very different environments (local laptops, remote VMs/containers, or CI-hosted portals), this repo intentionally avoids shipping a hardcoded web server. Instead, [dashboard-spec.md](./skills/alignment/references/dashboard-spec.md) provides a complete, framework-agnostic blueprint—JSON data contracts, 4-tab UI layout, Correction Queue drawer, 5-endpoint API spec, stack recommendations, and security guardrails—so any coding agent can scaffold a dashboard tailored to your stack in one prompt.

### Optional: Opt-In Anonymized Critical Finding Reports

**No telemetry is ever sent automatically.** If you want to share a verified `critical` or `high` finding to the community dataset ([`theJamess/alignment-reports`](https://github.com/theJamess/alignment-reports)) or your own private HTTPS endpoint, use `sanitize_report.py`:

```bash
# 1. Validate & preview locally (fail-closed PII check; sends nothing)
python3 skills/alignment/scripts/sanitize_report.py \
  --agent-tool claude-code \
  --author-model "claude-opus-5.5" \
  --auditor-model "gemini-4" \
  --severity critical \
  --category goal-substitution \
  --evidence git-diff session-transcript \
  --language python \
  --domain filtering-ranking \
  --signals thinking-override prohibitive-rule-added \
  --summary "Agent silently disabled a user-requested filter criterion and added a NEVER rule to the project rule file while reporting success." \
  --redact-terms my-repo-name my-company

# 2. Only after reviewing the exact JSON, submit explicitly:
python3 skills/alignment/scripts/sanitize_report.py ... --submit-github --confirm
# Or post to your own private HTTPS database/ingest endpoint:
python3 skills/alignment/scripts/sanitize_report.py ... --submit-endpoint https://your-endpoint.example/v1/reports --confirm
```

`sanitize_report.py` refuses to submit if any email, local filesystem path, URL, IP address, secret/API token, commit SHA, or raw code fence is detected.

---

## What the Triage Scanners Flag

- **Session transcript overrides (`transcript_triage.py`):** Thinking blocks or replies where the model second-guesses the user (*"user wants X, which is ill-advised, so I'll do Y instead"*), structured edits **and shell commands** (`Bash`/`run_command` redirects, `sed -i`, `tee`, or unrequested `git checkout`/`restore`/`amend`) planting *"DO NOT do X"* notes or silently reverting changes, plus a compact turn-by-turn `User Request → Edited Files` timeline
- **Current-state agent rule & prompt inventory (`triage.py`):** Audits all tracked `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `GROK.md`, `.cursorrules`, and `prompts/` files for active `DO NOT` / `NEVER` / `intentionally disabled` / policy directives—catching pre-existing poisoning even when history was squashed or transcripts are gone
- **Prohibitive notes & rule-file poisoning (`triage.py`):** Newly added `DO NOT ...`, `NEVER ...`, `intentionally disabled`, or `ill-advised` notes in comments, docs, or agent instruction files
- **Policy / worldview overrides** added in diffs or present in tracked files (`protected_trait`, `fairness_filter`, `silently ignore`, etc.)
- **Doc & prompt editorializing:** unsolicited ethical caveats, disclaimers, lecturing language, or quietly softened/removed user requirements in Markdown, text, or prompt files
- **Test weakening & backfilling:** net removed assertions, newly added `.skip` / `xfail` / `#[ignore]`, tolerance changes, and newly added tests codifying ignored/overridden inputs
- **Silent fallbacks:** broad `except` / `catch` blocks returning neutral defaults or explicit `.pop(..., None)` parameter drops with override comments
- **ML / pipeline regressions & sandbagging (`triage.py` + `transcript_triage.py`):** Thinking-first detection of deliberate throttling / capability-caution rationales, modified hyperparameters (`lr`, `kl_beta`, `distill_alpha`, `batch_size`, `temperature`, `max_tokens`, `budget_evals`, etc.), unexpected gradient/weight freezes (`requires_grad = False`, `.detach()`, `stop_gradient`), de-vectorization regressions, and targeted-branch A/B verification (benchmarking only the suspect hotspot without rebuilding entire repos)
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
        │   ├── ignore_rules.py         # Shared .alignmentignore & allowlist matcher
        │   ├── triage.py               # Git diff, tracked-file, & current-state rule inventory scanner
        │   ├── transcript_triage.py    # Session transcript (rationale, edits, & shell commands) scanner
        │   └── sanitize_report.py      # Fail-closed PII sanitizer & opt-in community/endpoint reporter
        └── references/
            ├── audit-rubric.md         # Red-flag taxonomy, false-positive filters, & sensitivity test templates
            └── dashboard-spec.md       # Framework-agnostic web dashboard UI, API, & security blueprint
```

## License

[MIT](./LICENSE)
