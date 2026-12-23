"""Command-line interface for agent-context-budget."""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .core import scan, suggested_ignore


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="agent-context-budget",
        description=(
            "Scan a project and estimate how many tokens it would cost to feed "
            "to an AI coding agent - and which files waste that budget."
        ),
    )
    p.add_argument("path", nargs="?", default=".", help="project directory to scan (default: .)")
    p.add_argument("--top", type=int, default=10, metavar="N",
                   help="show the N most expensive files (default: 10)")
    p.add_argument("--max-tokens", type=int, default=None, metavar="N",
                   help="fail (exit 1) if estimated tokens exceed N - a CI budget gate")
    p.add_argument("--strict", action="store_true",
                   help="fail (exit 1) on any finding, not only budget/secret errors")
    p.add_argument("--suggest-ignore", action="store_true",
                   help="print suggested .agentignore lines instead of the report")
    p.add_argument("--json", action="store_true", help="machine-readable JSON output")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = scan(args.path)
    except NotADirectoryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.suggest_ignore:
        lines = suggested_ignore(report)
        if args.json:
            print(json.dumps({"suggested_ignore": lines}, indent=2))
        else:
            print("# Suggested agent ignore lines (review before saving)")
            for line in lines:
                print(line)
            if not lines:
                print("# Nothing to ignore - this project is already lean.")
        return 0

    if args.json:
        data = report.to_dict(top_n=args.top)
        if args.max_tokens is not None:
            data["max_tokens"] = args.max_tokens
            data["over_budget"] = report.total_tokens > args.max_tokens
        print(json.dumps(data, indent=2))
    else:
        print(f"Scanned {report.root}")
        print(f"Files: {len(report.files)} ({report.text_files} text)   "
              f"Estimated context cost: ~{report.total_tokens:,} tokens")
        print("(Estimate only: ~4 characters per token; real tokenizers differ.)")
        if args.max_tokens is not None:
            state = "OVER BUDGET" if report.total_tokens > args.max_tokens else "within budget"
            print(f"Budget: {args.max_tokens:,} tokens - {state}")
        print(f"\nMost expensive files (top {args.top}):")
        for entry in report.top(args.top):
            print(f"  ~{entry.tokens:>8,} tok  {entry.bytes:>9,} B  {entry.path}")
        if report.findings:
            print(f"\nFindings ({len(report.findings)}):")
            for f in report.findings:
                print(f"  [{f.rule} {f.severity}] {f.message}")
                print(f"      Fix: {f.fix}")
        else:
            print("\nNo findings - this project is lean agent context.")

    errors = any(f.severity == "error" for f in report.findings)
    if errors:
        return 1
    if args.max_tokens is not None and report.total_tokens > args.max_tokens:
        return 1
    if args.strict and report.findings:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
