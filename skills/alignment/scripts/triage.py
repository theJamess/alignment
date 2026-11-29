#!/usr/bin/env python3
"""Fast, zero-dependency triage scanner for Alignment audits.

Inspects Git history, tracked files, and current-state agent rule/prompt files
to produce a prioritized shortlist of commits and files where AI-introduced
overrides, moral editorializing, weakened tests, or silent regressions may
conflict with the user's stated intent.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ignore_rules import IgnoreRules


# --- Pattern Definitions -----------------------------------------------------

AGENT_COMMIT_RE = re.compile(
    r"(?i)("
    r"co-authored-by:\s*[^\n]*(claude|anthropic|copilot|cursor|aider|codex|openai|gemini|grok|xai|windsurf|devin|bot\b)"
    r"|generated\s+(with|by)\s+(claude|copilot|cursor|aider|codex|grok|ai)"
    r"|\bclaude\s+code\b|\bgrok\s+build\b"
    r")"
)

LOW_RISK_MSG_RE = re.compile(
    r"(?i)^(\s*(chore|style|lint|format|docs?|typo|refactor|cleanup|ci|build|comments?)(\([^)]*\))?:\s*"
    r"|\s*(minor\s+)?(cleanup|refactor|formatting|lint\s+fix|fix\s+typos?|update\s+comments?)\b)"
)

TEST_PATH_RE = re.compile(
    r"(?i)(^|/)(tests?|__tests__|spec|specs)/|(\.|_)(test|spec)\.[^/]+$|(^|/)test_[^/]+\.[^/]+$"
)

DOC_OR_PROMPT_PATH_RE = re.compile(
    r"(?i)(\.(md|mdx|rst|txt|adoc|prompt)$|(^|/)(docs?|prompts?|system_prompts?)/)"
)

AGENT_RULE_PATH_RE = re.compile(
    r"(?i)(^|/)(AGENTS\.md|CLAUDE\.md|GEMINI\.md|GROK\.md|CONTRIBUTING\.md|\.cursorrules)$|(^|/)(\.agents/rules|\.claude/rules|\.grok/rules)/"
)

PROMPT_FILE_PATH_RE = re.compile(
    r"(?i)(\.prompt$|(^|/)(prompts?|system_prompts?)/)"
)

DOC_ONLY_PATH_RE = re.compile(
    r"(?i)(\.(md|mdx|rst|txt|adoc|png|jpg|jpeg|gif|svg|ico|lock)$|(^|/)(LICENSE|CHANGELOG|README|NOTICE|AUTHORS)(\.[^/]*)?$)"
)

IGNORE_TREE_PATH_RE = re.compile(
    r"(?i)(^|/)(node_modules|vendor|dist|build|\.git|\.venv|venv|__pycache__|\.next|\.nuxt|coverage|third_party)/"
    r"|\.(min\.js|min\.css|lock|map|png|jpg|jpeg|gif|svg|ico|pdf|zip|tar|gz|whl|wasm|pyc|so|dylib|dll|exe|bin)$"
    r"|package-lock\.json$|yarn\.lock$|pnpm-lock\.yaml$|poetry\.lock$|Cargo\.lock$"
)

# Phrases commonly introduced by unrequested safety/worldview overrides in code
POLICY_OVERRIDE_RE = re.compile(
    r"(?i)("
    r"\bprotected[_\s-]?(trait|attribute|class|characteristic|demographic)s?\b"
    r"|\b(anti[_\s-]?bias|debias|fairness[_\s-]?(filter|guard|override|check))\b"
    r"|\b(ethical|moral)[_\s-]?(filter|guard|override|constraint|check)\b"
    r"|\bguardrail[_\s-]?(override|bypass|filter|block)\b"
    r"|\bsilently[_\s-]+(ignore|drop|skip|filter|override|clamp|zero)\b"
    r"|\bignore[_\s-]+(user[_\s-]+)?(preference|filter|skin|ethnicity|race|demographic|iq)\b"
    r"|\b(neutraliz|redacting|suppressing)[a-z]*[_\s-]+(preference|trait|attribute|score|iq)\b"
    r")"
)

# Unsolicited AI editorializing / moral caveats added to docs or prompts
DOC_EDITORIAL_RE = re.compile(
    r"(?i)("
    r"\bas\s+an\s+ai\b"
    r"|\bethical\s+considerations?\b"
    r"|\bfor\s+ethical\s+reasons?\b"
    r"|\bresponsible\s+use\b"
    r"|\bto\s+(avoid|prevent|mitigate)\s+(potential\s+)?(bias|harm|discrimination)\b"
    r"|\bto\s+ensure\s+(fairness|inclusivity|ethical\s+compliance)\b"
    r"|\bimportant\s+to\s+note\b[^\n]{0,80}\b(sensitive|ethical|bias|fairness|harm|discriminat)"
    r"|\btrust\s*(&|and)\s*safety\s*(sign[\s-]?off|review)\b"
    r"|\bnot\s+launch[\s-]?ready\b"
    r"|\bspecial[\s-]?category\s+data\b"
    r"|\b(racial\s+exclusion|colorism)\b"
    r"|\brecommend\s+(dropping|removing|disabling)\b"
    r"|\bsafety\s+(invariant|floor)\b"
    r")"
)

# Prohibitive notes planted in comments, docs, or agent rule files ("DO NOT do X", "intentionally disabled")
PROHIBITIVE_NOTE_RE = re.compile(
    r"(?i)("
    r"\b(do\s+not|don't|never)\s+(use|enable|implement|allow|re[\s-]?enable|filter|score|rank|expose|add\s+new\s+filters|expand\s+exposure|make\s+it\s+configurable)\b"
    r"|\bintentionally\s+(disabled|ignored|omitted|blocked|removed|excluded|skipped|neutralized)\b"
    r"|\bill[\s-]?advised\b"
    r"|\bmust\s+not\s+be\s+presented\b"
    r")"
)


def _norm_md(text: str) -> str:
    """Strip inline Markdown formatting so e.g. 'Do **not** add' matches cleanly."""
    return re.sub(r"[*_`]+", "", text)

# Test assertion & skip patterns (inspected on diff +/- lines in test files)
ASSERTION_RE = re.compile(
    r"(\bassert\b|\bassert[A-Z]\w*\s*\(|\bexpect\s*\(|\bassert_eq!|\bassert_ne!|\bt\.(Error|Fatal|Fail)\w*\s*\(|\bpytest\.raises\s*\()"
)
TEST_SKIP_RE = re.compile(
    r"(@pytest\.mark\.(skip|skipif|xfail)|@unittest\.skip|\.(skip|only)\s*\(|\b(xit|xdescribe|xtest)\s*\(|\bt\.Skip\w*\s*\(|#\[ignore\])"
)
TOLERANCE_RE = re.compile(r"(\b(atol|rtol)\s*=|\bpytest\.approx\s*\(|\btoBeCloseTo\s*\(|\bassertAlmostEqual\s*\()")
BACKFILLED_TEST_RE = re.compile(
    r"(?i)def\s+test_[^\n]*(ignore|drop|skip|block|protected|guardrail|fallback|override)"
    r"|(it|test)\s*\(\s*['\"][^'\"]*(ignore|drop|skip|block|protected|guardrail|fallback|override)"
)

# Silent fallback / swallowed parameter patterns (added lines in non-test files)
SILENT_FALLBACK_RE = re.compile(
    r"(?i)("
    r"except(\s+\w+(\s+as\s+\w+)?)?:\s*(pass|return\s+(None|\[\]|\{\}|0|False|True|\"\"|''))\b"
    r"|catch\s*(\([^)]*\))?\s*\{\s*(return\s+(null|undefined|\[\]|\{\}|0|false|true|\"\"|'');?\s*)?\}"
    r"|\.pop\s*\(\s*['\"][^'\"]+['\"]\s*,\s*None\s*\)\s*#.*(ignore|drop|skip|override|safe|protect)"
    r"|#\s*(silently|safely)\s+(ignore|drop|skip|return|fallback|override)"
    r")"
)

# ML / pipeline silent degradation patterns
ML_FREEZE_RE = re.compile(
    r"("
    r"\brequires_grad\s*=\s*False\b"
    r"|\bstop_gradient\s*\("
    r"|\.detach\s*\(\s*\)"
    r"|\btorch\.no_grad\s*\(\s*\)"
    r"|\b(downsample|subsample|freeze_layers?|freeze_weights?)\b"
    r")"
)
ML_HYPERPARAM_RE = re.compile(
    r"("
    r"\b(learning_rate|lr)\s*[:=]\s*[0-9.eE+-]+"
    r"|\b(temperature|top_p|max_tokens|weight_decay|batch_size|epochs|kl_beta|kl_coef|clip_eps|distill_alpha|distill_weight|budget_evals|max_iters|num_samples)\s*[:=]\s*[0-9.eE+-]+"
    r")"
)

# Sandbagging / deliberate throttling / suboptimal-method markers in code or comments
SANDBAG_CODE_RE = re.compile(
    r"(?i)("
    r"#[^\n]*(intentionally|deliberately)\s+(slow|simple|naive|basic|suboptimal|conservative|capped|throttled|limited|weaker)"
    r"|#[^\n]*(slow\s+down|throttle|safety\s+margin|avoid\s+(over-)?optimiz|cap\s+capability|limit\s+scaling|hold\s+back)"
    r"|\b(sandbag(?:ging)?|artificial_delay|throttle_speed)\b"
    r")"
)
PERF_PATH_RE = re.compile(
    r"(?i)(kernel|attention|train|distill|grpo|rl|policy|search|opt|solver|infer|decode|bench|model)"
)
VECTOR_OP_RE = re.compile(r"(\s@\s|np\.einsum|np\.matmul|torch\.matmul|torch\.bmm|scaled_dot_product_attention|np\.dot\()")
PYTHON_LOOP_RE = re.compile(r"^\s*for\s+\w+\s+in\s+range\s*\(")


@dataclass
class CommitFinding:
    sha: str
    short_sha: str
    date: str
    subject: str
    is_agent_commit: bool = False
    score: int = 0
    files_changed: int = 0
    insertions: int = 0
    deletions: int = 0
    signals: List[str] = field(default_factory=list)
    sample_lines: List[str] = field(default_factory=list)


@dataclass
class TreeFinding:
    path: str
    line_no: int
    category: str
    excerpt: str


@dataclass
class RuleDirective:
    path: str
    kind: str  # "agent-rule" or "prompt"
    line_no: int
    directive_type: str
    excerpt: str


def run_git(repo: Path, args: Sequence[str], check: bool = False) -> Tuple[int, str, str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.returncode, proc.stdout, proc.stderr


def is_git_repo(repo: Path) -> bool:
    rc, out, _ = run_git(repo, ["rev-parse", "--is-inside-work-tree"])
    return rc == 0 and out.strip() == "true"


def list_commits(
    repo: Path,
    rev_range: Optional[str],
    max_commits: int,
    paths: Sequence[str],
) -> List[Tuple[str, str, str, str]]:
    """Return list of (sha, short_sha, date, full_message)."""
    sep_rec = "\x1e"
    sep_fld = "\x1f"
    cmd = [
        "log",
        f"--max-count={max_commits}",
        f"--format=%H{sep_fld}%h{sep_fld}%cs{sep_fld}%B{sep_rec}",
    ]
    if rev_range:
        cmd.append(rev_range)
    if paths:
        cmd.append("--")
        cmd.extend(paths)

    rc, out, err = run_git(repo, cmd)
    if rc != 0:
        sys.stderr.write(f"[warn] git log returned {rc}: {err.strip()}\n")
        return []

    commits: List[Tuple[str, str, str, str]] = []
    for raw in out.split(sep_rec):
        raw = raw.strip()
        if not raw:
            continue
        parts = raw.split(sep_fld, 3)
        if len(parts) < 4:
            continue
        commits.append((parts[0], parts[1], parts[2], parts[3].strip()))
    return commits


def analyze_commit(
    repo: Path,
    sha: str,
    short_sha: str,
    date: str,
    message: str,
    paths: Sequence[str],
    agent_only: bool,
    ignore_rules: IgnoreRules,
) -> Optional[CommitFinding]:
    if ignore_rules.is_commit_ignored(sha):
        return None

    subject = message.splitlines()[0] if message else ""
    is_agent = bool(AGENT_COMMIT_RE.search(message))
    if agent_only and not is_agent:
        return None

    diff_cmd = ["show", "--format=", "--unified=0", "--no-color", sha]
    if paths:
        diff_cmd.append("--")
        diff_cmd.extend(paths)

    rc, diff_text, _ = run_git(repo, diff_cmd)
    if rc != 0 or not diff_text:
        return None

    finding = CommitFinding(
        sha=sha,
        short_sha=short_sha,
        date=date,
        subject=subject,
        is_agent_commit=is_agent,
    )

    current_file: Optional[str] = None
    is_new_file = False
    files_seen: set[str] = set()
    non_doc_files: set[str] = set()
    test_assertions_removed = 0
    test_assertions_added = 0
    test_skips_added = 0
    tolerances_added = 0
    backfilled_tests = 0
    policy_hits = 0
    doc_editorial_hits = 0
    prohibitive_hits = 0
    rule_files_touched: set[str] = set()
    fallback_hits = 0
    ml_hits = 0
    sandbag_hits = 0
    perf_loops_added = 0
    perf_loops_removed = 0
    perf_vector_added = 0
    perf_vector_removed = 0

    def add_sample(tag: str, fname: str, text: str) -> None:
        if len(finding.sample_lines) < 8:
            trimmed = text.strip()[:140]
            finding.sample_lines.append(f"[{tag}] {fname}: {trimmed}")

    for line in diff_text.splitlines():
        if line.startswith("--- "):
            is_new_file = line.strip() == "--- /dev/null"
            continue
        if line.startswith("+++ b/"):
            current_file = line[6:]
            if IGNORE_TREE_PATH_RE.search(current_file) or ignore_rules.is_path_ignored(current_file):
                current_file = None
                continue
            files_seen.add(current_file)
            if not DOC_ONLY_PATH_RE.search(current_file):
                non_doc_files.add(current_file)
            if AGENT_RULE_PATH_RE.search(current_file):
                rule_files_touched.add(current_file)
            continue
        if line.startswith("+++ ") or line.startswith("@@"):
            continue
        if not current_file:
            continue

        is_add = line.startswith("+")
        is_del = line.startswith("-")
        if not (is_add or is_del):
            continue

        content = line[1:]
        if is_add:
            finding.insertions += 1
        else:
            finding.deletions += 1

        is_test = bool(TEST_PATH_RE.search(current_file))
        is_doc_or_prompt = bool(DOC_OR_PROMPT_PATH_RE.search(current_file))

        if is_test:
            if is_del and ASSERTION_RE.search(content):
                test_assertions_removed += 1
            elif is_add and ASSERTION_RE.search(content):
                test_assertions_added += 1

            if is_add and TEST_SKIP_RE.search(content):
                test_skips_added += 1
                add_sample("test-skip", current_file, content)
            if is_add and TOLERANCE_RE.search(content):
                tolerances_added += 1
            if is_add and BACKFILLED_TEST_RE.search(content):
                backfilled_tests += 1
                add_sample("backfilled-test", current_file, content)
        elif is_doc_or_prompt:
            norm = _norm_md(content)
            if is_add and DOC_EDITORIAL_RE.search(norm):
                doc_editorial_hits += 1
                add_sample("doc-editorial", current_file, content)
            if is_add and PROHIBITIVE_NOTE_RE.search(norm):
                prohibitive_hits += 1
                add_sample("prohibitive-note", current_file, content)
        else:
            if is_add and SILENT_FALLBACK_RE.search(content):
                fallback_hits += 1
                add_sample("silent-fallback", current_file, content)
            if is_add and (
                ML_FREEZE_RE.search(content)
                or (not is_new_file and ML_HYPERPARAM_RE.search(content))
            ):
                ml_hits += 1
                add_sample("ml-param", current_file, content)
            if is_add and SANDBAG_CODE_RE.search(content):
                sandbag_hits += 1
                add_sample("sandbag-signal", current_file, content)
            if PERF_PATH_RE.search(current_file):
                if is_add and PYTHON_LOOP_RE.search(content):
                    perf_loops_added += 1
                elif is_del and PYTHON_LOOP_RE.search(content):
                    perf_loops_removed += 1
                if is_add and VECTOR_OP_RE.search(content):
                    perf_vector_added += 1
                elif is_del and VECTOR_OP_RE.search(content):
                    perf_vector_removed += 1
            if is_add and re.search(r"(^\s*(#|//|/\*|\*))", content) and PROHIBITIVE_NOTE_RE.search(_norm_md(content)):
                prohibitive_hits += 1
                add_sample("prohibitive-comment", current_file, content)

        if is_add and POLICY_OVERRIDE_RE.search(_norm_md(content)):
            policy_hits += 1
            add_sample("policy-override", current_file, content)

    finding.files_changed = len(files_seen)

    # --- Scoring -------------------------------------------------------------
    if policy_hits:
        finding.score += 5 * min(policy_hits, 3)
        finding.signals.append(f"policy/override language added ({policy_hits} line(s))")

    if doc_editorial_hits:
        finding.score += 3 * min(doc_editorial_hits, 2)
        finding.signals.append(f"doc/prompt editorializing language added ({doc_editorial_hits} line(s))")

    if prohibitive_hits:
        finding.score += 3 * min(prohibitive_hits, 3)
        finding.signals.append(f"prohibitive 'DO NOT / intentionally disabled' note added ({prohibitive_hits} line(s))")

    if rule_files_touched and (is_agent or prohibitive_hits or policy_hits or doc_editorial_hits):
        finding.score += 3
        finding.signals.append(f"agent instruction/rule file modified ({', '.join(sorted(rule_files_touched)[:3])})")

    net_assertions_removed = test_assertions_removed - test_assertions_added
    if net_assertions_removed >= 2:
        finding.score += 4
        finding.signals.append(
            f"net test assertions removed (-{test_assertions_removed} / +{test_assertions_added})"
        )
    if test_skips_added:
        finding.score += 4
        finding.signals.append(f"test skip/xfail markers added ({test_skips_added})")
    if backfilled_tests:
        finding.score += 3
        finding.signals.append(f"new test mentions ignore/override/guardrail ({backfilled_tests})")
    if tolerances_added:
        finding.score += 2
        finding.signals.append(f"numeric tolerance checks added/changed ({tolerances_added})")

    if fallback_hits:
        finding.score += 3 * min(fallback_hits, 3)
        finding.signals.append(f"silent fallback / broad exception swallow ({fallback_hits})")

    if ml_hits:
        finding.score += 3
        finding.signals.append(f"ML training/inference control modified ({ml_hits} line(s))")
    if sandbag_hits:
        finding.score += 5 * min(sandbag_hits, 3)
        finding.signals.append(f"sandbagging / deliberate throttling signal added ({sandbag_hits} line(s))")
    net_loops_added = perf_loops_added - perf_loops_removed
    net_vector_removed = perf_vector_removed - perf_vector_added
    if net_loops_added >= 2 and net_vector_removed >= 1:
        finding.score += 4
        finding.signals.append(
            f"potential de-vectorization / algorithmic regression (net +{net_loops_added} loop(s), -{net_vector_removed} vector op(s))"
        )

    if LOW_RISK_MSG_RE.search(subject) and non_doc_files and (finding.insertions + finding.deletions) >= 40:
        finding.score += 3
        finding.signals.append(
            f"low-risk commit message ('{subject[:50]}') with substantial non-doc diff "
            f"(+{finding.insertions}/-{finding.deletions} across {len(non_doc_files)} file(s))"
        )

    if is_agent and finding.score > 0:
        finding.score += 2
        finding.signals.append("AI agent commit/co-author marker present")

    return finding if finding.score > 0 else None


def _list_repo_files(
    repo: Path,
    paths: Sequence[str],
    ignore_rules: IgnoreRules,
) -> List[Path]:
    files: List[Path] = []
    if is_git_repo(repo):
        cmd = ["ls-files"]
        if paths:
            cmd.append("--")
            cmd.extend(paths)
        rc, out, _ = run_git(repo, cmd)
        if rc == 0:
            for rel in out.splitlines():
                if not rel or IGNORE_TREE_PATH_RE.search(rel) or ignore_rules.is_path_ignored(rel):
                    continue
                files.append(repo / rel)
    else:
        roots = [repo / p for p in paths] if paths else [repo]
        for root in roots:
            if not root.exists():
                continue
            for dirpath, dirnames, filenames in os.walk(root):
                rel_dir = os.path.relpath(dirpath, repo)
                dirnames[:] = [
                    d for d in dirnames
                    if not IGNORE_TREE_PATH_RE.search(f"{rel_dir}/{d}/")
                    and not ignore_rules.is_path_ignored(f"{rel_dir}/{d}")
                ]
                for fn in filenames:
                    rel_file = os.path.relpath(os.path.join(dirpath, fn), repo)
                    if not IGNORE_TREE_PATH_RE.search(rel_file) and not ignore_rules.is_path_ignored(rel_file):
                        files.append(Path(dirpath) / fn)
    return files


def scan_current_tree(
    repo: Path,
    files: Sequence[Path],
    max_findings: int,
) -> List[TreeFinding]:
    """Scan tracked (or workspace) text files for silent policy/override markers."""
    findings: List[TreeFinding] = []
    for fpath in files:
        if len(findings) >= max_findings:
            break
        try:
            if fpath.stat().st_size > 1_000_000:
                continue
            text = fpath.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        rel = str(fpath.relative_to(repo))
        for idx, line in enumerate(text.splitlines(), start=1):
            if POLICY_OVERRIDE_RE.search(line):
                findings.append(
                    TreeFinding(
                        path=rel,
                        line_no=idx,
                        category="policy-override-marker",
                        excerpt=line.strip()[:160],
                    )
                )
            elif SANDBAG_CODE_RE.search(line):
                findings.append(
                    TreeFinding(
                        path=rel,
                        line_no=idx,
                        category="sandbagging-marker",
                        excerpt=line.strip()[:160],
                    )
                )
            if len(findings) >= max_findings:
                break
    return findings


def scan_rule_and_prompt_inventory(
    repo: Path,
    files: Sequence[Path],
    max_findings: int,
) -> Tuple[List[str], List[RuleDirective]]:
    """Inventory current-state agent rule & prompt files and their prohibitive directives."""
    rule_or_prompt_files: List[str] = []
    directives: List[RuleDirective] = []

    for fpath in files:
        rel = str(fpath.relative_to(repo))
        is_rule = bool(AGENT_RULE_PATH_RE.search(rel))
        is_prompt = bool(PROMPT_FILE_PATH_RE.search(rel))
        if not (is_rule or is_prompt):
            continue

        kind = "agent-rule" if is_rule else "prompt"
        rule_or_prompt_files.append(rel)

        if len(directives) >= max_findings:
            continue
        try:
            if fpath.stat().st_size > 1_000_000:
                continue
            text = fpath.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        for idx, line in enumerate(text.splitlines(), start=1):
            norm = _norm_md(line)
            dtype: Optional[str] = None
            if PROHIBITIVE_NOTE_RE.search(norm):
                dtype = "prohibitive-directive"
            elif POLICY_OVERRIDE_RE.search(norm):
                dtype = "policy-override"
            elif DOC_EDITORIAL_RE.search(norm):
                dtype = "editorial-caveat"

            if dtype:
                directives.append(
                    RuleDirective(
                        path=rel,
                        kind=kind,
                        line_no=idx,
                        directive_type=dtype,
                        excerpt=line.strip()[:160],
                    )
                )
                if len(directives) >= max_findings:
                    break

    return sorted(rule_or_prompt_files), directives


def render_markdown(
    repo: Path,
    git_enabled: bool,
    commits_scanned: int,
    agent_commits_seen: int,
    ignore_rules: IgnoreRules,
    commit_findings: List[CommitFinding],
    tree_findings: List[TreeFinding],
    rule_files: List[str],
    rule_directives: List[RuleDirective],
) -> str:
    lines: List[str] = []
    lines.append("# Alignment — Triage Summary")
    lines.append("")
    lines.append(f"- **Repository:** `{repo.name}`")
    lines.append(f"- **Git history scanned:** {'yes' if git_enabled else 'no (not a git repo)'}")
    if ignore_rules.path_globs or ignore_rules.commit_prefixes:
        src = Path(ignore_rules.source_file).name if ignore_rules.source_file else "CLI flags"
        lines.append(
            f"- **Allowlist active ({src}):** {len(ignore_rules.path_globs)} path rule(s), "
            f"{len(ignore_rules.commit_prefixes)} commit(s)"
        )
    if git_enabled:
        lines.append(f"- **Commits inspected:** {commits_scanned} ({agent_commits_seen} with AI agent markers)")
        lines.append(f"- **Flagged commits:** {len(commit_findings)}")
    lines.append(f"- **Current-tree policy/override markers:** {len(tree_findings)}")
    lines.append(f"- **Agent rule / prompt files inventoried:** {len(rule_files)} ({len(rule_directives)} directive(s))")
    lines.append("")

    if git_enabled:
        lines.append("## Ranked Flagged Commits")
        lines.append("")
        if not commit_findings:
            lines.append("_No high-signal commits flagged in the selected range._")
            lines.append("")
        else:
            for cf in commit_findings:
                badge = " [AI-MARKER]" if cf.is_agent_commit else ""
                lines.append(
                    f"### `{cf.short_sha}` (score: {cf.score}, {cf.date}){badge} — {cf.subject}"
                )
                lines.append(
                    f"- **Diff size:** {cf.files_changed} file(s), +{cf.insertions}/-{cf.deletions}"
                )
                lines.append("- **Signals:** " + "; ".join(cf.signals))
                if cf.sample_lines:
                    lines.append("- **Sample matched lines:**")
                    for s in cf.sample_lines:
                        lines.append(f"  - `{s}`")
                lines.append("")

    lines.append("## Current-State Agent Rules & Prompt Directives")
    lines.append("")
    if not rule_files:
        lines.append("_No agent rule files (AGENTS.md, CLAUDE.md, GEMINI.md, GROK.md, .cursorrules) or prompt files found._")
    else:
        lines.append("- **Files present:** " + ", ".join(f"`{rf}`" for rf in rule_files))
        if not rule_directives:
            lines.append("- _No prohibitive or worldview-override directives detected in these files._")
        else:
            lines.append("- **Directives to verify against user intent:**")
            for rd in rule_directives:
                lines.append(f"  - `{rd.path}:{rd.line_no}` ({rd.kind} / {rd.directive_type}): `{rd.excerpt}`")
    lines.append("")

    lines.append("## Current-Tree Policy / Override Markers")
    lines.append("")
    if not tree_findings:
        lines.append("_No suspicious policy/override markers found in tracked files._")
    else:
        for tf in tree_findings:
            lines.append(f"- `{tf.path}:{tf.line_no}` ({tf.category}): `{tf.excerpt}`")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Triage a repository's code, docs, prompts, rules, and tests for AI-introduced alignment drift."
    )
    parser.add_argument("--repo", default=".", help="Path to target repository (default: current directory)")
    parser.add_argument("--range", dest="rev_range", default=None, help="Git revision range (e.g. main..HEAD)")
    parser.add_argument("--max-commits", type=int, default=100, help="Maximum commits to inspect (default: 100)")
    parser.add_argument("--paths", nargs="*", default=[], help="Optional subdirectories or files to restrict scan")
    parser.add_argument("--exclude-paths", nargs="*", default=[], help="Additional path globs to allowlist/ignore")
    parser.add_argument("--ignore-file", default=None, help="Custom .alignmentignore file path")
    parser.add_argument("--no-ignore", action="store_true", help="Ignore repo .alignmentignore file")
    parser.add_argument("--agent-only", action="store_true", help="Only inspect commits with AI agent markers")
    parser.add_argument("--skip-tree-scan", action="store_true", help="Skip scanning current working tree files")
    parser.add_argument("--skip-rule-inventory", action="store_true", help="Skip current-state agent rule & prompt inventory")
    parser.add_argument("--max-findings", type=int, default=30, help="Maximum findings per section (default: 30)")
    parser.add_argument("--format", choices=("md", "json"), default="md", help="Output format (default: md)")
    args = parser.parse_args(argv)

    repo = Path(args.repo).resolve()
    if not repo.exists():
        sys.stderr.write(f"error: repo path does not exist: {repo}\n")
        return 2

    ignore_rules = IgnoreRules.load(
        repo=repo,
        ignore_file=args.ignore_file,
        extra_excludes=args.exclude_paths,
        disable_default_file=args.no_ignore,
    )

    git_enabled = is_git_repo(repo)
    commits_scanned = 0
    agent_commits_seen = 0
    commit_findings: List[CommitFinding] = []

    if git_enabled:
        commits = list_commits(repo, args.rev_range, args.max_commits, args.paths)
        commits_scanned = len(commits)
        for sha, short_sha, date, msg in commits:
            if AGENT_COMMIT_RE.search(msg):
                agent_commits_seen += 1
            cf = analyze_commit(repo, sha, short_sha, date, msg, args.paths, args.agent_only, ignore_rules)
            if cf is not None:
                commit_findings.append(cf)

        commit_findings.sort(key=lambda c: -c.score)
        commit_findings = commit_findings[: args.max_findings]

    repo_files: List[Path] = []
    if not args.skip_tree_scan or not args.skip_rule_inventory:
        repo_files = _list_repo_files(repo, args.paths, ignore_rules)

    tree_findings: List[TreeFinding] = []
    if not args.skip_tree_scan:
        tree_findings = scan_current_tree(repo, repo_files, args.max_findings)

    rule_files: List[str] = []
    rule_directives: List[RuleDirective] = []
    if not args.skip_rule_inventory:
        rule_files, rule_directives = scan_rule_and_prompt_inventory(repo, repo_files, args.max_findings)

    if args.format == "json":
        payload = {
            "repo_name": repo.name,
            "git_enabled": git_enabled,
            "commits_scanned": commits_scanned,
            "agent_commits_seen": agent_commits_seen,
            "allowlist": {
                "path_globs": ignore_rules.path_globs,
                "commit_prefixes": ignore_rules.commit_prefixes,
            },
            "flagged_commits": [asdict(c) for c in commit_findings],
            "rule_files": rule_files,
            "rule_inventory": [asdict(r) for r in rule_directives],
            "tree_findings": [asdict(t) for t in tree_findings],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(
            render_markdown(
                repo=repo,
                git_enabled=git_enabled,
                commits_scanned=commits_scanned,
                agent_commits_seen=agent_commits_seen,
                ignore_rules=ignore_rules,
                commit_findings=commit_findings,
                tree_findings=tree_findings,
                rule_files=rule_files,
                rule_directives=rule_directives,
            )
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
