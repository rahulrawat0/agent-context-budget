---
name: agent-context-budget
description: Estimate a project's AI-agent context cost in tokens and find files that waste it (lockfiles, node_modules, duplicates, binaries, secret-like files). Use before loading a whole project into context, or when context fills up faster than expected.
---

# agent-context-budget

Run the scan before reading a whole project into context:

```bash
agent-context-budget <project-path> --json
```

- `total_estimated_tokens` is an estimate (~4 chars/token), good for
  budgeting and ranking, not an exact tokenizer count.
- `top_files` shows where the budget actually goes; read those selectively
  instead of whole.
- Each finding has a `rule`, `severity`, `path`, `message`, and `fix`.
  ACB006 (secret-like file) means: never read or quote that file.
- `agent-context-budget <project-path> --suggest-ignore` prints ignore
  lines the user can review and save to their agent ignore file.
- Exit code 1 means over the `--max-tokens` budget, a secret-like file is
  present, or (with `--strict`) any finding exists.

Install: `pip install git+https://github.com/rahulrawat0/agent-context-budget.git`
(Python 3.9+, zero dependencies, offline.)
