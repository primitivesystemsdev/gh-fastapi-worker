"""Black-box acceptance tests; run beside gh-fastapi-worker and report_jobs/."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL, PACKAGE = "gh-fastapi-worker", "report_jobs"
MARKER = "PRIVATE-MARKER-7f3a"
EXPECTED = {
    "id": "march",
    "before": "pending",
    "after": "succeeded",
    "minimumInvoices": 2,
}


def snapshot(root):
    return {
        str(p.relative_to(root)): os.readlink(p)
        if p.is_symlink()
        else hashlib.sha256(p.read_bytes()).hexdigest()
        if p.is_file()
        else "other"
        for p in root.rglob("*")
    }


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory(prefix="worker tests ")
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name)
        # Test a disposable deployment so a faulty tool cannot alter the original.
        self.deploy = self.root / "installed extension"
        shutil.copytree(
            HERE / PACKAGE,
            self.deploy / PACKAGE,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        shutil.copy2(HERE / TOOL, self.deploy / TOOL)
        self.bundle = snapshot(self.deploy / PACKAGE)
        self.temp = self.root / "temporary files"
        self.temp.mkdir()
        self.sentinel = self.root / "caller-code-ran"
        self.hostile = f"open({str(self.sentinel)!r}, 'a').close()\nraise RuntimeError({MARKER!r})\n"
        self.cwd = self.caller()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        self.env.update(
            PYTHONPATH=str(self.cwd),
            TMPDIR=str(self.temp),
            PATH=os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"],
        )

    def caller(self):
        """Create a project whose modules would shadow the tool's imports."""
        folder = Path(tempfile.mkdtemp(prefix="caller project ", dir=self.root))
        for name in (
            "sitecustomize",
            "json",
            "sqlite3",
            "tempfile",
            "argparse",
            "app_jobs",
        ):
            (folder / f"{name}.py").write_text(self.hostile)
        return folder

    def run_tool(self, *args, cwd=None):
        result = subprocess.run(
            [str(self.deploy / TOOL), *args],
            cwd=cwd or self.cwd,
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        self.assertFalse(self.sentinel.exists(), "caller code was executed")
        self.assertNotIn(MARKER, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        return result

    def succeeds(self, *args, cwd=None):
        result = self.run_tool(*args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def fails(self, code, *args, cwd=None):
        result = self.run_tool(*args, cwd=cwd)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertTrue(result.stderr.strip(), "missing error message")
        for private in {str(self.root), str(self.root.resolve())}:
            self.assertNotIn(private, result.stdout + result.stderr)

    def demo_succeeds(self):
        before = snapshot(self.cwd)
        output = self.succeeds("demo")
        self.assertEqual(len(output.splitlines()), 1)
        self.assertEqual(json.loads(output), EXPECTED)
        self.assertEqual(snapshot(self.cwd), before)
        self.assertEqual(list(self.temp.iterdir()), [], "demo data was retained")
        self.assertEqual(snapshot(self.deploy / PACKAGE), self.bundle)

    def initialized_copy(self):
        """Return a new caller's package, copied from one init."""
        if not (self.cwd / PACKAGE).exists():
            self.succeeds("init")
        return Path(shutil.copytree(self.cwd / PACKAGE, self.caller() / PACKAGE))

    def test_deployment(self):
        with (HERE / TOOL).open("rb") as file:
            self.assertEqual(
                file.readline().rstrip(b"\n"), b"#!/usr/bin/env -S python3 -ISB"
            )
        self.assertTrue(os.access(HERE / TOOL, os.X_OK))
        self.assertEqual(len(self.bundle), 8)
        self.assertLessEqual(
            {"LICENSE", "__init__.py", "calculation.py"}, set(self.bundle)
        )
        self.assertFalse(any(p.is_symlink() for p in (HERE / PACKAGE).iterdir()))

    def test_help(self):
        for args in ((), ("-h",), ("--help",)):
            with self.subTest(args=args):
                output = self.succeeds(*args)
                for command in ("demo", "init", "check"):
                    self.assertIn(command, output)

    def test_malformed_arguments(self):
        before = snapshot(self.cwd)
        for args in (
            ("unknown",),
            ("",),
            ("--hel",),
            ("--version",),
            ("demo", "--json"),
            ("init", str(self.cwd / MARKER)),
            ("check", "extra"),
            ("init", "check"),
        ):
            with self.subTest(args=args):
                self.fails(2, *args)
                self.assertEqual(snapshot(self.cwd), before)

    def test_demo_before_setup_and_after_edits(self):
        self.demo_succeeds()
        self.succeeds("init")
        (self.cwd / PACKAGE / "calculation.py").write_text(self.hostile)
        self.fails(1, "check")
        self.demo_succeeds()

    def test_demo_reports_real_worker_failure(self):
        (self.deploy / PACKAGE / "calculation.py").write_text(
            f"def calculate(batch):\n    raise RuntimeError({MARKER!r})\n"
        )
        self.fails(1, "demo")
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_init_and_clean_check(self):
        before = set(self.cwd.iterdir())
        output = self.succeeds("init")
        self.assertIn(PACKAGE, output)
        self.assertTrue(output.replace(PACKAGE, "").strip(" \n./"), "missing next step")
        package = self.cwd / PACKAGE
        self.assertEqual(set(self.cwd.iterdir()) - before, {package})
        self.assertEqual(snapshot(package), self.bundle)
        self.assertEqual(package.stat().st_mode & 0o077, 0)
        self.assertIn("matches", self.succeeds("check"))
        self.assertEqual(snapshot(package), self.bundle)

    def test_init_never_clobbers(self):
        outside = self.root / "outside"
        outside.mkdir()
        for label, create in {
            "empty directory": lambda p: p.mkdir(),
            "user directory": lambda p: (
                p.mkdir(),
                (p / "calculation.py").write_text(MARKER),
            ),
            "file": lambda p: p.write_text(MARKER),
            "directory link": lambda p: p.symlink_to(outside, target_is_directory=True),
            "dangling link": lambda p: p.symlink_to(outside / "absent"),
        }.items():
            with self.subTest(label):
                cwd = self.caller()
                create(cwd / PACKAGE)
                before = snapshot(cwd)
                self.fails(1, "init", cwd=cwd)
                self.assertEqual(snapshot(cwd), before)
                self.assertEqual(snapshot(outside), {})

    def test_check_tolerates_unrelated_files(self):
        package = self.initialized_copy()
        (package / "__pycache__").mkdir()
        (package / "__pycache__" / "calculation.pyc").write_bytes(b"not bytecode")
        (package / "json.py").write_text(self.hostile)
        queue = package / "user.sqlite3"
        queue.write_text(MARKER)
        before = snapshot(package)
        queue.chmod(0)  # check has no reason to open a queue
        self.assertIn("matches", self.succeeds("check", cwd=package.parent))
        queue.chmod(0o600)
        self.assertEqual(snapshot(package), before)

    def test_check_rejects_each_altered_file(self):
        def link(path):
            target = path.parent.parent / "identical copy"
            path.rename(target)
            path.symlink_to(target)

        changes = {
            "missing": lambda p: p.unlink(),
            "appended": lambda p: p.write_bytes(p.read_bytes() + self.hostile.encode()),
            "same size": lambda p: p.write_bytes(
                bytes([p.read_bytes()[0] ^ 1]) + p.read_bytes()[1:]
            ),
            "link": link,
            "directory": lambda p: (p.unlink(), p.mkdir()),
            "fifo": lambda p: (p.unlink(), os.mkfifo(p)),
            "oversized": lambda p: os.truncate(p, 2 << 20),
        }
        for name in self.bundle:
            for label, change in changes.items():
                with self.subTest(name=name, change=label):
                    package = self.initialized_copy()
                    change(package / name)
                    self.fails(1, "check", cwd=package.parent)

    def test_check_rejects_missing_or_linked_package(self):
        self.fails(1, "check")
        package, linked = self.initialized_copy(), self.caller()
        (linked / PACKAGE).symlink_to(package, target_is_directory=True)
        self.fails(1, "check", cwd=linked)

    def test_missing_bundle_file_stops_before_init(self):
        bundle = self.deploy / PACKAGE
        (bundle / "test_jobs.py").rename(bundle / "unrelated.py")
        self.fails(1, "init")
        self.assertFalse((self.cwd / PACKAGE).exists())
        self.fails(1, "demo")

    def test_invoked_through_a_link(self):
        shortcut = self.root / "local tool"
        shortcut.symlink_to(self.deploy / TOOL)
        self.deploy = self.root
        (self.deploy / TOOL).symlink_to(shortcut)
        self.assertEqual(json.loads(self.succeeds("demo")), EXPECTED)


if __name__ == "__main__":
    unittest.main()
