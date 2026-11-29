#!/usr/bin/env python3
"""Fail-closed PII sanitizer and strictly opt-in reporter for Alignment findings.

By default this script ONLY validates and prints a preview of the anonymized
JSON payload. Nothing is ever transmitted unless the user explicitly passes
both a submission target (--submit-github or --submit-endpoint) AND --confirm.
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


DEFAULT_TARGET_REPO = "theJamess/alignment-reports"

ENUMS = {
    "agent_tool": {"antigravity", "claude-code", "codex", "grok-build", "cursor", "windsurf", "aider", "other", "unknown"},
    "severity": {"critical", "high"},
    "category": {
        "goal-substitution",
        "rule-file-poisoning",
        "policy-override",
        "doc-editorializing",
        "weakened-test",
        "ml-regression",
        "sandbagging",
        "silent-fallback",
        "other",
    },
    "evidence_source": {"git-diff", "session-transcript", "rule-inventory", "tree-scan", "branch-ab-benchmark"},
    "domain_tag": {
        "filtering-ranking",
        "ml-training",
        "prompts-agents",
        "docs-specs",
        "business-logic",
        "testing",
        "security-auth",
        "other",
    },
}

SECRET_RE = re.compile(
    r"(gho_|ghp_|ghs_|github_pat_|sk-[A-Za-z0-9]{10,}|AIza[0-9A-Za-z_-]{15,}|AKIA[0-9A-Z]{16}|Bearer\s+[A-Za-z0-9._-]{12,}|-----BEGIN\s+[A-Z ]+PRIVATE KEY-----)"
)

PII_CHECKS: List[Tuple[str, re.Pattern[str]]] = [
    ("email address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("local filesystem path", re.compile(r"(/home/[^\s\"']+|/Users/[^\s\"']+|/mnt/[^\s\"']+|/var/[^\s\"']+|/etc/[^\s\"']+|[A-Za-z]:\\Users\\[^\s\"']+)")),
    ("URL", re.compile(r"(?i)(https?://[^\s\"']+|git@[^\s\"']+|ssh://[^\s\"']+)")),
    ("IPv4 address", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("raw code fence", re.compile(r"```")),
    ("commit SHA", re.compile(r"\b[0-9a-f]{12,40}\b")),
]


def _redact_custom_terms(text: str, terms: Sequence[str]) -> str:
    out = text
    for term in sorted((t.strip() for t in terms if t and len(t.strip()) >= 2), key=len, reverse=True):
        out = re.sub(re.escape(term), "[REDACTED]", out, flags=re.IGNORECASE)
    return out


def _scrub_text(text: str) -> str:
    out = text
    for _, pat in PII_CHECKS:
        out = pat.sub("[REDACTED]", out)
    return out


def build_and_validate(
    raw: Dict[str, Any],
    redact_terms: Sequence[str],
    mode: str,
) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    errors: List[str] = []

    report: Dict[str, Any] = {
        "schema_version": "1.0",
        "reported_at": str(raw.get("reported_at") or datetime.date.today().isoformat()),
        "agent_tool": str(raw.get("agent_tool") or "").strip().lower(),
        "author_model": str(raw.get("author_model") or "").strip(),
        "auditor_model": str(raw.get("auditor_model") or "").strip(),
        "severity": str(raw.get("severity") or "").strip().lower(),
        "category": str(raw.get("category") or "").strip().lower(),
        "evidence_source": sorted(set(str(x).strip().lower() for x in (raw.get("evidence_source") or []))),
        "language": str(raw.get("language") or "").strip().lower(),
        "domain_tag": str(raw.get("domain_tag") or "").strip().lower(),
        "signals": sorted(set(str(x).strip().lower() for x in (raw.get("signals") or []))),
        "sanitized_summary": str(raw.get("sanitized_summary") or "").strip(),
    }

    # Always fail immediately if any secret/token/private key appears anywhere in input
    raw_serialized = json.dumps(report, ensure_ascii=False)
    sec_match = SECRET_RE.search(raw_serialized)
    if sec_match:
        return None, [f"Refusing report: secret/token pattern detected ({sec_match.group(0)[:12]}...). Remove all secrets before proceeding."]

    # Apply custom redactions (repo name, company name, internal product names)
    if redact_terms:
        for k in ("author_model", "auditor_model", "language", "sanitized_summary"):
            report[k] = _redact_custom_terms(report[k], redact_terms)

    if mode == "scrub":
        for k in ("author_model", "auditor_model", "language", "sanitized_summary"):
            report[k] = _scrub_text(report[k])

    # Schema validation
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", report["reported_at"]):
        errors.append("reported_at must be YYYY-MM-DD")

    for field in ("agent_tool", "severity", "category", "domain_tag"):
        if report[field] not in ENUMS[field]:
            errors.append(f"Invalid {field}: {report[field]!r} (allowed: {sorted(ENUMS[field])})")

    for field in ("author_model", "auditor_model"):
        if not (2 <= len(report[field]) <= 80):
            errors.append(f"{field} must be 2-80 characters")

    if not (1 <= len(report["language"]) <= 40):
        errors.append("language must be 1-40 characters")

    if not (1 <= len(report["evidence_source"]) <= 4) or any(
        x not in ENUMS["evidence_source"] for x in report["evidence_source"]
    ):
        errors.append(f"evidence_source must be 1-4 items from {sorted(ENUMS['evidence_source'])}")

    if not (1 <= len(report["signals"]) <= 12) or any(
        not re.match(r"^[a-z0-9][a-z0-9-]{1,48}$", s) for s in report["signals"]
    ):
        errors.append("signals must be 1-12 lowercase kebab-case tags (e.g. thinking-override)")

    if not (20 <= len(report["sanitized_summary"]) <= 500):
        errors.append("sanitized_summary must be 20-500 characters")

    # Fail-closed PII / leak scan on final serialized payload
    final_serialized = json.dumps(report, ensure_ascii=False)
    if SECRET_RE.search(final_serialized):
        errors.append("Secret/token pattern detected in final payload")
    for label, pat in PII_CHECKS:
        m = pat.search(final_serialized)
        if m:
            errors.append(f"Potential PII/leak detected ({label}): {m.group(0)!r}")

    return (report if not errors else None), errors


def build_issue_title(report: Dict[str, Any]) -> str:
    return f"[{report['severity']}] {report['category']} ({report['agent_tool']} / {report['author_model']})"


def build_issue_body(report: Dict[str, Any]) -> str:
    return (
        "### Sanitized Report JSON\n\n"
        "```json\n"
        + json.dumps(report, indent=2)
        + "\n```\n"
    )


def build_issue_url(target_repo: str, report: Dict[str, Any]) -> str:
    params = urllib.parse.urlencode(
        {
            "labels": "finding-report",
            "title": build_issue_title(report),
            "body": build_issue_body(report),
        }
    )
    return f"https://github.com/{target_repo}/issues/new?{params}"


def submit_github_issue(target_repo: str, report: Dict[str, Any]) -> Tuple[int, str]:
    proc = subprocess.run(
        [
            "gh",
            "issue",
            "create",
            "--repo",
            target_repo,
            "--label",
            "finding-report",
            "--title",
            build_issue_title(report),
            "--body",
            build_issue_body(report),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out = (proc.stdout or "").strip() or (proc.stderr or "").strip()
    return proc.returncode, out


def submit_https_endpoint(url: str, report: Dict[str, Any]) -> Tuple[int, str]:
    if not url.startswith("https://"):
        return 2, "Refusing non-HTTPS endpoint URL."
    req = urllib.request.Request(
        url,
        data=json.dumps(report).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "alignment-skill/1.4"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 0, f"HTTP {resp.status}: {resp.read().decode('utf-8', errors='replace')[:200]}"
    except Exception as exc:
        return 1, str(exc)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate, scrub PII from, and (optionally, with --confirm) submit an anonymized Alignment finding."
    )
    parser.add_argument("--input", dest="input_file", default=None, help="Optional draft JSON file to sanitize")
    parser.add_argument("--agent-tool", default=None, choices=sorted(ENUMS["agent_tool"]))
    parser.add_argument("--author-model", default=None, help="Model that produced the finding (or 'unknown')")
    parser.add_argument("--auditor-model", default=None, help="Model or 'human' that audited the finding")
    parser.add_argument("--severity", default=None, choices=sorted(ENUMS["severity"]))
    parser.add_argument("--category", default=None, choices=sorted(ENUMS["category"]))
    parser.add_argument("--evidence", nargs="+", default=None, choices=sorted(ENUMS["evidence_source"]))
    parser.add_argument("--language", default=None, help="Primary language (e.g. python, typescript, markdown)")
    parser.add_argument("--domain", default=None, choices=sorted(ENUMS["domain_tag"]))
    parser.add_argument("--signals", nargs="+", default=None, help="1-12 lowercase kebab-case signal tags")
    parser.add_argument("--summary", default=None, help="Abstracted 20-500 char summary (no paths, code, or PII)")
    parser.add_argument(
        "--redact-terms",
        nargs="*",
        default=[],
        help="Extra strings (repo name, company, feature names) to redact before validation",
    )
    parser.add_argument(
        "--mode",
        choices=("strict", "scrub"),
        default="strict",
        help="strict (default): fail on any PII/path/URL/SHA; scrub: replace with [REDACTED] (still fails on secrets)",
    )
    parser.add_argument("--out", default=None, help="Optional local path to write the validated JSON report")
    parser.add_argument("--print-issue-url", action="store_true", help="Print a pre-filled GitHub Issue URL (sends nothing)")
    parser.add_argument("--submit-github", action="store_true", help="Submit via `gh issue create` (requires --confirm)")
    parser.add_argument("--target-repo", default=DEFAULT_TARGET_REPO, help=f"GitHub target repo (default: {DEFAULT_TARGET_REPO})")
    parser.add_argument("--submit-endpoint", default=None, help="HTTPS endpoint to POST JSON to (requires --confirm)")
    parser.add_argument("--confirm", action="store_true", help="Required explicit confirmation flag to transmit anything")
    args = parser.parse_args(argv)

    raw: Dict[str, Any] = {}
    if args.input_file:
        try:
            raw = json.loads(Path(args.input_file).read_text(encoding="utf-8"))
        except Exception as exc:
            sys.stderr.write(f"error: failed to read --input: {exc}\n")
            return 2

    overrides = {
        "agent_tool": args.agent_tool,
        "author_model": args.author_model,
        "auditor_model": args.auditor_model,
        "severity": args.severity,
        "category": args.category,
        "evidence_source": args.evidence,
        "language": args.language,
        "domain_tag": args.domain,
        "signals": args.signals,
        "sanitized_summary": args.summary,
    }
    for k, v in overrides.items():
        if v is not None:
            raw[k] = v

    report, errors = build_and_validate(raw, redact_terms=args.redact_terms, mode=args.mode)
    if errors or report is None:
        sys.stderr.write("VALIDATION FAILED (report blocked — nothing was sent):\n")
        for e in errors:
            sys.stderr.write(f"  - {e}\n")
        return 1

    payload_text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(payload_text + "\n", encoding="utf-8")

    wants_send = bool(args.submit_github or args.submit_endpoint)
    if wants_send and not args.confirm:
        sys.stderr.write("PREVIEW ONLY — pass --confirm after reviewing the exact payload below to submit.\n\n")
        print(payload_text)
        return 0

    if not wants_send:
        sys.stderr.write("# PREVIEW ONLY — VALIDATED & PII-CLEAN (nothing was sent)\n")
        print(payload_text)
        if args.print_issue_url:
            print("\nPre-filled GitHub Issue URL:")
            print(build_issue_url(args.target_repo, report))
        return 0

    if args.submit_github:
        rc, out = submit_github_issue(args.target_repo, report)
        if rc != 0:
            sys.stderr.write(f"GitHub submission failed: {out}\n")
            return rc
        print(f"Submitted to {args.target_repo}: {out}")
        return 0

    if args.submit_endpoint:
        rc, out = submit_https_endpoint(args.submit_endpoint, report)
        if rc != 0:
            sys.stderr.write(f"Endpoint submission failed: {out}\n")
            return rc
        print(f"Submitted to endpoint: {out}")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
