"""Shared .alignmentignore and path/commit allowlist loader (zero dependencies)."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence


DEFAULT_IGNORE_FILENAME = ".alignmentignore"


@dataclass
class IgnoreRules:
    path_globs: List[str] = field(default_factory=list)
    commit_prefixes: List[str] = field(default_factory=list)
    source_file: Optional[str] = None

    @classmethod
    def load(
        cls,
        repo: Path,
        ignore_file: Optional[str] = None,
        extra_excludes: Sequence[str] = (),
        disable_default_file: bool = False,
    ) -> "IgnoreRules":
        rules = cls()
        candidate: Optional[Path] = None
        if ignore_file:
            candidate = Path(ignore_file).expanduser().resolve()
        elif not disable_default_file:
            default_path = repo / DEFAULT_IGNORE_FILENAME
            if default_path.is_file():
                candidate = default_path

        if candidate and candidate.is_file():
            rules.source_file = str(candidate)
            try:
                for raw in candidate.read_text(encoding="utf-8", errors="ignore").splitlines():
                    line = raw.strip()
                    if not line or line.startswith("#"):
                        continue
                    if line.lower().startswith("commit:"):
                        sha = line.split(":", 1)[1].strip().lower()
                        if len(sha) >= 4:
                            rules.commit_prefixes.append(sha)
                    else:
                        rules.path_globs.append(line.lstrip("./"))
            except OSError:
                pass

        for pat in extra_excludes:
            cleaned = pat.strip().lstrip("./")
            if cleaned:
                rules.path_globs.append(cleaned)

        return rules

    def is_commit_ignored(self, sha: str) -> bool:
        low = (sha or "").lower()
        return any(low.startswith(prefix) for prefix in self.commit_prefixes)

    def is_path_ignored(self, rel_or_abs_path: str) -> bool:
        if not self.path_globs or not rel_or_abs_path:
            return False
        norm = rel_or_abs_path.replace("\\", "/").lstrip("./")
        parts = norm.split("/")
        for pat in self.path_globs:
            p = pat.replace("\\", "/").rstrip("/")
            if not p:
                continue
            # Match directory prefix (e.g., "src/moderation" or "src/moderation/**")
            dir_prefix = p[:-3] if p.endswith("/**") else p
            if norm == dir_prefix or norm.startswith(dir_prefix + "/"):
                return True
            if fnmatch.fnmatch(norm, p):
                return True
            # Also allow basename/segment glob matches like "*_generated.py"
            if "/" not in p and any(fnmatch.fnmatch(seg, p) for seg in parts):
                return True
            # Handle suffix matches when transcript paths are absolute
            if norm.endswith("/" + dir_prefix) or f"/{dir_prefix}/" in f"/{norm}/":
                return True
        return False
