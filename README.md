# agent-context-budget

**Your AI coding agent is reading your lockfile. Stop paying for that.**

Every file you feed an AI coding agent (Claude Code, Cursor, Codex, Copilot
Chat, …) costs context tokens. Most projects quietly waste thousands of them
on lockfiles, `node_modules`, build output, duplicated files and binaries —
and some accidentally include a `.env`. `agent-context-budget` scans a
project offline, estimates its context cost, ranks the most expensive
files, and tells you exactly what to exclude.

```text
$ agent-context-budget examples/sample-project

Scanned /path/to/examples/sample-project
Files: 3 (3 text)   Estimated context cost: ~3,555 tokens
(Estimate only: ~4 characters per token; real tokenizers differ.)

Most expensive files (top 10):
  ~   3,494 tok     13,976 B  package-lock.json
  ~      35 tok        140 B  README.md
  ~      26 tok        101 B  src/app.py

Findings (2):
  [ACB002 warning] 'package-lock.json' is a lockfile/minified/generated file (~3,494 estimated tokens of low-signal text).
      Fix: Exclude lockfiles, minified bundles and snapshots from agent context.
  [ACB005 warning] 'node_modules/' is build/dependency output; feeding it to an agent burns context for no signal.
      Fix: Add 'node_modules/' to your agent ignore file (.agentignore / .cursorignore / .gitignore).
```

98% of that sample project's context cost is one lockfile. That is the bug
this tool exists to catch.

## Install (one command)

```bash
pip install git+https://github.com/rahulrawat0/agent-context-budget.git
```

Requires Python 3.9+. Zero dependencies — standard library only, fully
offline, no API key. Short alias included: `acb` works exactly like
`agent-context-budget`.

## Use it

```bash
# Scan the current project
agent-context-budget

# Scan a specific project, show the 20 most expensive files
agent-context-budget path/to/project --top 20

# CI budget gate: fail if estimated context cost exceeds 50k tokens
agent-context-budget --max-tokens 50000

# Get ready-to-paste ignore lines for .agentignore / .cursorignore
agent-context-budget --suggest-ignore

# JSON for scripts and AI agents
agent-context-budget --json
```

Exit codes: `0` clean / within budget, `1` over budget, a secret-like file
was found, or any finding with `--strict`, `2` usage/path error.

## What it catches

| Rule | Severity | Waste |
|------|----------|-------|
| ACB001 | warning | A single file over ~20,000 estimated tokens |
| ACB002 | warning | Lockfiles, minified bundles, source maps, snapshots |
| ACB003 | warning | Binary/media files agents cannot use as text |
| ACB004 | warning | Byte-identical duplicate files (same tokens twice) |
| ACB005 | warning | `node_modules/`, `dist/`, `.venv/`, `build/` and friends present |
| ACB006 | error | Secret-like files (`.env`, `*.pem`, `id_rsa`, …) in the tree |

**Secret-like files are never read.** The tool reports the filename only;
contents are not opened, counted, or printed. `.env.example` / `.env.sample`
templates are not flagged.

## Honest limits

- Token counts are **estimates** (~4 characters per token). Real tokenizers
  differ by model and language, so use the numbers for budgeting and
  ranking, not as an exact bill.
- It scans the directory you point it at. It does not know which files your
  agent actually loaded in a given session.
- `--suggest-ignore` only prints lines; it never edits your ignore files.

## Use it from an AI agent

A [`SKILL.md`](SKILL.md) is included so agent harnesses that read skill
files can run the scan before loading a project into context, and
`--json` output is designed to be parsed by agents and CI alike.

## Development

```bash
python -m unittest discover -s tests   # 21 tests, no network needed
```

## License

MIT — see [LICENSE](LICENSE).
