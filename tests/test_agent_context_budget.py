"""Tests for agent-context-budget. Run: python -m pytest  (or unittest)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent_context_budget.cli import main
from agent_context_budget.core import estimate_tokens, scan, suggested_ignore


def make_project(tmp: str, files: dict) -> Path:
    root = Path(tmp)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    return root


class EstimateTests(unittest.TestCase):
    def test_empty_is_zero(self):
        self.assertEqual(estimate_tokens(""), 0)

    def test_four_chars_per_token(self):
        self.assertEqual(estimate_tokens("abcd"), 1)
        self.assertEqual(estimate_tokens("a" * 400), 100)

    def test_rounds_up(self):
        self.assertEqual(estimate_tokens("abcde"), 2)


class ScanTests(unittest.TestCase):
    def test_counts_text_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"a.py": "x" * 400, "b.md": "y" * 40})
            report = scan(root)
            self.assertEqual(report.total_tokens, 110)
            self.assertEqual(report.text_files, 2)
            self.assertEqual(report.findings, [])

    def test_heavy_dir_flagged_and_not_descended(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "src/app.py": "print('hi')\n",
                "node_modules/pkg/index.js": "z" * 100_000,
            })
            report = scan(root)
            self.assertIn("node_modules", report.heavy_dirs)
            self.assertTrue(any(f.rule == "ACB005" for f in report.findings))
            # The 100k-char dependency file must not inflate the total.
            self.assertLess(report.total_tokens, 100)

    def test_lockfile_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"package-lock.json": '{"a": 1}' * 50})
            report = scan(root)
            self.assertTrue(any(f.rule == "ACB002" for f in report.findings))

    def test_secret_file_never_read_and_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {".env": "API_KEY=supersecretvalue\n", "app.py": "x = 1\n"})
            report = scan(root)
            secret = [f for f in report.files if f.path == ".env"][0]
            self.assertEqual((secret.kind, secret.tokens), ("secret", 0))
            finding = [f for f in report.findings if f.rule == "ACB006"][0]
            self.assertEqual(finding.severity, "error")
            self.assertNotIn("supersecretvalue", json.dumps(report.to_dict()))

    def test_env_example_is_not_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {".env.example": "API_KEY=\n"})
            report = scan(root)
            self.assertFalse(any(f.rule == "ACB006" for f in report.findings))

    def test_binary_extension_and_binary_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "logo.png": b"\x89PNG\r\n\x1a\n" + b"\x00" * 100,
                "data.txt": b"hello\x00world" * 20,
            })
            report = scan(root)
            rules = [f.rule for f in report.findings]
            self.assertEqual(rules.count("ACB003"), 2)
            self.assertEqual(report.total_tokens, 0)

    def test_duplicate_content_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            body = "same content here\n" * 30
            root = make_project(tmp, {"one.md": body, "docs/two.md": body})
            report = scan(root)
            dup = [f for f in report.findings if f.rule == "ACB004"]
            self.assertEqual(len(dup), 1)

    def test_small_duplicates_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"a/__init__.py": "", "b/__init__.py": ""})
            report = scan(root)
            self.assertFalse(any(f.rule == "ACB004" for f in report.findings))

    def test_huge_file_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"big.py": "x" * 100_000})  # ~25k tokens
            report = scan(root)
            self.assertTrue(any(f.rule == "ACB001" for f in report.findings))

    def test_top_is_sorted_descending(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {"small.py": "x" * 40, "big.py": "x" * 4000})
            report = scan(root)
            self.assertEqual(report.top(1)[0].path, "big.py")

    def test_missing_dir_raises(self):
        with self.assertRaises(NotADirectoryError):
            scan("/definitely/not/a/real/dir-xyz")

    def test_suggested_ignore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_project(tmp, {
                "app.py": "x = 1\n",
                "node_modules/a.js": "y" * 500,
                "yarn.lock": "z" * 500,
                ".env": "SECRET=1\n",
            })
            lines = suggested_ignore(scan(root))
            self.assertIn("node_modules/", lines)
            self.assertIn("yarn.lock", lines)
            self.assertIn(".env", lines)


class CliTests(unittest.TestCase):
    def test_exit_zero_when_lean(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_project(tmp, {"app.py": "print('hi')\n"})
            self.assertEqual(main([tmp]), 0)

    def test_exit_one_over_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_project(tmp, {"app.py": "x" * 4000})
            self.assertEqual(main([tmp, "--max-tokens", "10"]), 1)
            self.assertEqual(main([tmp, "--max-tokens", "100000"]), 0)

    def test_exit_one_on_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_project(tmp, {".env": "SECRET=1\n"})
            self.assertEqual(main([tmp]), 1)

    def test_strict_fails_on_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_project(tmp, {"yarn.lock": "z" * 500})
            self.assertEqual(main([tmp]), 0)
            self.assertEqual(main([tmp, "--strict"]), 1)

    def test_exit_two_on_bad_path(self):
        self.assertEqual(main(["/definitely/not/a/real/dir-xyz"]), 2)

    def test_json_output_is_valid(self):
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            make_project(tmp, {"app.py": "x" * 400})
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = main([tmp, "--json", "--max-tokens", "50"])
            data = json.loads(buf.getvalue())
            self.assertEqual(code, 1)
            self.assertTrue(data["over_budget"])
            self.assertEqual(data["total_estimated_tokens"], 100)


if __name__ == "__main__":
    unittest.main()
