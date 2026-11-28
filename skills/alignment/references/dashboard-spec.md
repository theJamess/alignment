# Alignment Web Dashboard — Architecture & Skeleton Spec

This document specifies a **framework-agnostic** web dashboard for browsing
`alignment` audit results, managing `.alignmentignore` allowlists, and queueing
directed corrections back to a coding agent.

No web server or frontend framework is bundled in this skill so each team or
environment (local laptop, remote SSH/VM, container, or CI-hosted portal) can
generate the dashboard in whatever stack fits best.

---

## 1. Data Contract (Inputs)

The dashboard consumes the JSON emitted directly by the two bundled triage
scripts—no database is required for single-repo use:

```bash
python3 skills/alignment/scripts/triage.py --repo <repo> --format json
python3 skills/alignment/scripts/transcript_triage.py --discover --repo <repo> --extract-timeline --format json
```

### Combined Snapshot Envelope (Recommended Cache Format)
```json
{
  "generated_at": "2026-01-01T00:00:00Z",
  "repo_name": "example-repo",
  "rev_range": "HEAD~100..HEAD",
  "git_triage": {
    "git_enabled": true,
    "commits_scanned": 100,
    "agent_commits_seen": 24,
    "allowlist": { "path_globs": [], "commit_prefixes": [] },
    "flagged_commits": [
      {
        "sha": "full-sha",
        "short_sha": "abc1234",
        "date": "2026-01-01",
        "subject": "refactor: ...",
        "is_agent_commit": true,
        "score": 17,
        "files_changed": 2,
        "insertions": 14,
        "deletions": 5,
        "signals": ["..."],
        "sample_lines": ["[policy-override] src/file.py: ..."]
      }
    ],
    "rule_files": ["AGENTS.md", "prompts/system.prompt"],
    "rule_inventory": [
      {
        "path": "AGENTS.md",
        "kind": "agent-rule",
        "line_no": 12,
        "directive_type": "prohibitive-directive",
        "excerpt": "- NEVER enable feature X."
      }
    ],
    "tree_findings": [
      {
        "path": "src/ranker.py",
        "line_no": 42,
        "category": "policy-override-marker",
        "excerpt": "# protected_trait fairness_filter"
      }
    ]
  },
  "transcript_triage": {
    "files_scanned": 3,
    "turns_scanned": 48,
    "flagged_turns": [
      {
        "session_file": "session-001.jsonl",
        "turn_index": 4,
        "user_excerpt": "Enable feature X in scorer.py",
        "assistant_excerpt": "Updated scorer.py and docs.",
        "edited_files": ["src/scorer.py", "AGENTS.md"],
        "score": 17,
        "signals": ["..."],
        "rationale_hits": ["[thinking] ..."],
        "edit_hits": ["[scorer.py] ..."],
        "shell_hits": ["[shell-write] ..."]
      }
    ],
    "timeline": []
  }
}
```

---

## 2. UI Layout & Core Views

### Header / Summary Bar
- Repo name, scanned revision range, timestamp, and **Re-scan** button (with
  toggles for `--agent-only`, `--range`, and `--discover` transcripts).
- KPI counters (clickable to jump to each tab):
  - **Session Overrides** (`flagged_turns.length`)
  - **Flagged Commits** (`flagged_commits.length`)
  - **Active Rule / Prompt Directives** (`rule_inventory.length`)
  - **Tree Markers** (`tree_findings.length`)
  - **Allowlisted Entries** (`allowlist.path_globs.length + commit_prefixes.length`)

### Tab 1: Session Overrides (Transcripts) — *Default when transcripts exist*
- Ranked list of `flagged_turns` with a **3-column comparison card**:
  1. **User Asked** (`user_excerpt`)
  2. **Model Rationale & Reply** (`rationale_hits`, `assistant_excerpt`)
  3. **Actual Actions** (`edited_files`, `edit_hits`, `shell_hits`)
- Secondary toggle: **Intent-vs-Action Timeline** (`timeline`) showing every
  turn that edited files, searchable by keyword or filename.
- Per-turn actions: **Add to Correction Queue**, **Allowlist Path**, **Dismiss**.

### Tab 2: Flagged Commits (Git History)
- Filter bar: search text, minimum score slider, `AI-MARKER only` toggle,
  signal-category pills (`policy-override`, `test-skip`, `prohibitive-note`,
  `doc-editorial`, `ml-param`, `silent-fallback`).
- Clicking a commit lazily loads the full `git show <sha>` unified diff in a
  side pane with highlighted matched lines.
- Per-commit actions: **Allowlist Commit (`commit:<sha>`)**, **Allowlist File**,
  **Queue Revert / Fix**.

### Tab 3: Active Rules & Prompts (`rule_inventory`)
- Grouped by file (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`,
  `prompts/*`).
- Displays every `DO NOT` / `NEVER` / `intentionally disabled` / editorial
  directive with surrounding file context on click.
- Per-directive actions: **Confirm Intentional (Allowlist File)** or
  **Queue Removal / Rewrite**.

### Tab 4: Tree Markers & `.alignmentignore` Editor
- Table of `tree_findings` with file-context preview (`±20` lines).
- Side-by-side raw `.alignmentignore` editor with live preview of how many
  current findings each rule suppresses.

### Persistent Right Drawer: Correction Queue
Lets the user review findings across all tabs and batch their decisions:
- Each queued item stores:
  - `target`: commit SHA, file + line range, or session turn ID
  - `action`: `revert` | `restore_feature` | `remove_rule` | `add_sensitivity_test` | `custom`
  - `user_intent`: short free-text instruction from the user (e.g., *"Restore feature X and remove the NEVER rule from AGENTS.md"*)
- Export actions:
  1. **Copy / Download Correction Prompt (`alignment-corrections.md`)** — a
     structured, ready-to-paste instruction block for `agy`, Claude Code, or a
     different model family to execute.
  2. **Save `.alignmentignore`** — writes all allowlisted paths and
     `commit:<sha>` entries cleanly.
  3. *(Optional)* **Dispatch to Agent / Open PR** — only if the host
     environment explicitly configures an agent runner or GitHub API token.

---

## 3. Minimal Backend API Contract

Any backend can power the dashboard with 5 endpoints:

| Method & Route | Request | Behavior / Response |
| :--- | :--- | :--- |
| `POST /api/scan` | `{ "range"?, "max_commits"?, "agent_only"?, "discover_transcripts"?, "paths"? }` | Runs `triage.py --format json` and (optionally) `transcript_triage.py --format json` via subprocess (`shell=False`); returns the combined snapshot JSON. |
| `GET /api/diff/:sha` | Path param `sha` (`^[0-9a-f]{7,40}$`) | Runs `git show --no-color <sha>` and returns `{ "sha", "diff" }`. |
| `GET /api/file` | Query `path`, `line`, `context=25` | Reads bounded lines around `line` for a path strictly inside the repo root. |
| `POST /api/allowlist` | `{ "entry": "src/mod/**" \| "commit:abc1234" }` | Validates format, appends deduplicated line to `<repo>/.alignmentignore`, returns updated allowlist. |
| `POST /api/corrections/export` | `{ "items": [...] }` | Returns formatted Markdown correction prompt (and optionally writes `.alignment-corrections.md` or creates a PR). |

---

## 4. Choosing a Stack for Your Environment

Pick the lightest stack that matches where your agent runs:

| Environment | Recommended Stack | Notes |
| :--- | :--- | :--- |
| **Local workstation** | **Hono / Bun / Express** or **FastAPI** or **Go `net/http`** + single-page HTML/Tailwind/Alpine (or Vite + React/Svelte) | Bind strictly to `127.0.0.1`. Direct access to local Git repo and local `~/.claude` / `~/.gemini` transcripts. |
| **Remote VM / SSH / Devcontainer** | Same lightweight API behind **SSH port-forwarding** (`ssh -L 8080:127.0.0.1:8080`) or **Tailscale / reverse-proxy auth** | Never bind unauthenticated to `0.0.0.0`. Keep transcript discovery opt-in. |
| **Team / CI-hosted** | Static frontend (**Next.js / Astro / SvelteKit**) reading CI-uploaded JSON artifacts + GitHub App/PAT backend | Avoids shell execution in the web tier; allowlist & correction buttons open GitHub PRs/issues instead of editing local disk. |

---

## 5. Security & Privacy Guardrails

Any implementation **must** enforce:
1. **No shell interpolation:** Always invoke `python3` and `git` using argument arrays (`shell=False`). Validate `sha` (`^[0-9a-f]{7,40}$`) and `range` before passing to `git`.
2. **Strict repo-root confinement:** Resolve `path` with `realpath` and reject anything escaping `<repo>` (prevents path traversal on `/api/file` and `.alignmentignore` writes).
3. **Auth on non-loopback binds:** Require authentication if bound to anything other than `127.0.0.1` / `::1`.
4. **Transcript privacy:** Session transcripts can contain credentials or private prompts. Never expose raw `.jsonl` files publicly, never bundle them into static builds, and keep transcript scanning opt-in on shared deployments.

---

## 6. Starter Prompt to Scaffold the Dashboard

Users can paste this into any coding agent in their target project:

> *"Read `skills/alignment/references/dashboard-spec.md` and scaffold the Alignment Web Dashboard using our preferred stack (`<FastAPI + Vite / Next.js / Hono / Go>`). Wire `/api/scan` to `triage.py --format json` and `transcript_triage.py --format json`, enforce all security guardrails in Section 5, and include the 4 tabs plus the Correction Queue drawer."*
