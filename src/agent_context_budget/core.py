"""Core scanning logic for agent-context-budget.

Estimates how many tokens a project would cost if fed to an AI coding
agent, and flags the files that waste that budget: lockfiles, minified
bundles, build output, duplicated content, binaries, and secret-like
files that should never be shared with an agent at all.

Token counts are an estimate (roughly 4 characters per token for English
code and prose). Real tokenizers differ by model; treat the numbers as a
budgeting guide, not an exact bill.
"""

from __future__ import annotations

import hashlib
import math
import os
from dataclasses import dataclass, field
from pathlib import Path

# Directories that should almost never be fed to an agent.
HEAVY_DIRS = {
    "node_modules", ".venv", "venv", "dist", "build", "target",
    "__pycache__", ".next", ".nuxt", "coverage", ".tox", "vendor",
    "Pods", ".gradle", "bin", "obj",
}
# Always skipped silently (version control internals).
SKIP_DIRS = {".git", ".hg", ".svn"}

LOCKFILES = {
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
    "Cargo.lock", "Gemfile.lock", "composer.lock", "Pipfile.lock",
    "uv.lock", "flake.lock",
}
BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip",
    ".gz", ".tar", ".exe", ".dll", ".so", ".dylib", ".class", ".jar",
    ".mp3", ".mp4", ".mov", ".woff", ".woff2", ".ttf", ".otf", ".bin",
    ".pyc", ".db", ".sqlite",
}
# Files whose *contents* this tool never reads; the name alone is the warning.
SECRET_NAMES = {".env", "id_rsa", "id_ed25519", "id_ecdsa", ".npmrc", ".pypirc"}
SECRET_EXTS = {".pem", ".key", ".p12", ".pfx", ".keystore"}

HUGE_FILE_TOKENS = 20_000
MAX_READ_BYTES = 5 * 1024 * 1024  # files larger than this are sized, not read


def estimate_tokens(text: str) -> int:
    """Rough token estimate: about 4 characters per token."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def is_secret_like(path: Path) -> bool:
    name = path.name
    if name in SECRET_NAMES or path.suffix.lower() in SECRET_EXTS:
        return True
    return name.startswith(".env.") and not name.endswith((".example", ".sample", ".template"))


def is_generated(path: Path) -> bool:
    name = path.name.lower()
    return (
        name in {n.lower() for n in LOCKFILES}
        or ".min." in name
        or name.endswith((".map", ".snap"))
        or ".generated." in name
    )


@dataclass
class FileEntry:
    path: str          # relative to scan root, POSIX style
    bytes: int
    tokens: int        # 0 for binary / secret-like (never counted as context)
    kind: str          # text | binary | secret | oversized


@dataclass
class Finding:
    rule: str
    severity: str      # error | warning
    path: str
    message: str
    fix: str


@dataclass
class Report:
    root: str
    files: list = field(default_factory=list)      # list[FileEntry]
    findings: list = field(default_factory=list)   # list[Finding]
    heavy_dirs: list = field(default_factory=list)  # relative paths present

    @property
    def total_tokens(self) -> int:
        return sum(f.tokens for f in self.files)

    @property
    def text_files(self) -> int:
        return sum(1 for f in self.files if f.kind == "text")

    def top(self, n: int = 10) -> list:
        return sorted(self.files, key=lambda f: f.tokens, reverse=True)[:n]

    def to_dict(self, top_n: int = 10) -> dict:
        return {
            "root": self.root,
            "total_estimated_tokens": self.total_tokens,
            "files_scanned": len(self.files),
            "text_files": self.text_files,
            "heavy_dirs_present": self.heavy_dirs,
            "top_files": [
                {"path": f.path, "bytes": f.bytes, "estimated_tokens": f.tokens, "kind": f.kind}
                for f in self.top(top_n)
            ],
            "findings": [
                {"rule": x.rule, "severity": x.severity, "path": x.path,
                 "message": x.message, "fix": x.fix}
                for x in self.findings
            ],
            "note": "Token counts are estimates (~4 chars/token), not an exact tokenizer count.",
        }


def scan(root: str | Path) -> Report:
    root_path = Path(root).expanduser().resolve()
    if not root_path.is_dir():
        raise NotADirectoryError(f"not a directory: {root}")
    report = Report(root=str(root_path))
    hashes: dict[str, str] = {}

    for dirpath, dirnames, filenames in os.walk(root_path):
        current = Path(dirpath)
        rel_dir = current.relative_to(root_path)
        kept = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS:
                continue
            if d in HEAVY_DIRS:
                heavy_rel = (rel_dir / d).as_posix() if str(rel_dir) != "." else d
                report.heavy_dirs.append(heavy_rel)
                report.findings.append(Finding(
                    "ACB005", "warning", heavy_rel,
                    f"'{heavy_rel}/' is build/dependency output; feeding it to an agent burns context for no signal.",
                    f"Add '{heavy_rel}/' to your agent ignore file (.agentignore / .cursorignore / .gitignore).",
                ))
                continue  # do not descend: that is the point
            kept.append(d)
        dirnames[:] = kept

        for name in sorted(filenames):
            path = current / name
            rel = path.relative_to(root_path).as_posix()
            try:
                size = path.stat().st_size
            except OSError:
                continue

            if is_secret_like(path):
                # Never read the contents of a secret-like file.
                report.files.append(FileEntry(rel, size, 0, "secret"))
                report.findings.append(Finding(
                    "ACB006", "error", rel,
                    f"'{rel}' looks like a secrets file. Its contents were not read.",
                    "Never paste or attach this file to an AI agent; keep it in .gitignore and rotate anything already shared.",
                ))
                continue

            if path.suffix.lower() in BINARY_EXTS:
                report.files.append(FileEntry(rel, size, 0, "binary"))
                report.findings.append(Finding(
                    "ACB003", "warning", rel,
                    f"'{rel}' is binary/media; agents cannot use it as text context.",
                    "Exclude binaries from agent context; describe the asset in text instead.",
                ))
                continue

            if size > MAX_READ_BYTES:
                est = math.ceil(size / 4)
                report.files.append(FileEntry(rel, size, est, "oversized"))
                report.findings.append(Finding(
                    "ACB001", "warning", rel,
                    f"'{rel}' is {size:,} bytes (~{est:,} estimated tokens) - too large to read whole.",
                    "Split it, summarise it, or exclude it from agent context.",
                ))
                continue

            try:
                raw = path.read_bytes()
            except OSError:
                continue
            if b"\x00" in raw[:8192]:
                report.files.append(FileEntry(rel, size, 0, "binary"))
                report.findings.append(Finding(
                    "ACB003", "warning", rel,
                    f"'{rel}' contains binary data despite its extension.",
                    "Exclude it from agent context.",
                ))
                continue

            text = raw.decode("utf-8", errors="replace")
            tokens = estimate_tokens(text)
            report.files.append(FileEntry(rel, size, tokens, "text"))

            if tokens >= HUGE_FILE_TOKENS:
                report.findings.append(Finding(
                    "ACB001", "warning", rel,
                    f"'{rel}' alone is ~{tokens:,} estimated tokens.",
                    "Split it into smaller modules or exclude generated parts from agent context.",
                ))
            if is_generated(path):
                report.findings.append(Finding(
                    "ACB002", "warning", rel,
                    f"'{rel}' is a lockfile/minified/generated file (~{tokens:,} estimated tokens of low-signal text).",
                    "Exclude lockfiles, minified bundles and snapshots from agent context.",
                ))
            if size >= 200:  # ignore trivial duplicates (empty __init__ etc.)
                digest = hashlib.sha256(raw).hexdigest()
                if digest in hashes:
                    report.findings.append(Finding(
                        "ACB004", "warning", rel,
                        f"'{rel}' is byte-identical to '{hashes[digest]}' - the same ~{tokens:,} tokens twice.",
                        "Keep one copy in context; reference the other by path.",
                    ))
                else:
                    hashes[digest] = rel

    report.findings.sort(key=lambda x: (x.severity != "error", x.rule, x.path))
    return report


def suggested_ignore(report: Report) -> list[str]:
    """Lines for an .agentignore-style file, derived from the findings."""
    lines = []
    for d in report.heavy_dirs:
        lines.append(d.rstrip("/") + "/")
    for f in report.findings:
        if f.rule in ("ACB002", "ACB003", "ACB006") and f.path not in lines:
            lines.append(f.path)
    return lines
