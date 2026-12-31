"""Run these acceptance tests from the extension checkout."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL, PACKAGE = "gh-fastapi-worker", "report_jobs"
POSTGRES = "fastapi-postgres-worker"
POSTGRES_CSV = "fastapi-csv-worker"
FULL_STACK = "fastapi-template-reports"
RUNNER = "run_worker.py"
RUNNER_SHA256 = "cd9846c7e926f86e3fa8cca809c81a8e7334b3b74f1caf769b779f4ea1417c98"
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
        self.helper = self.deploy / "compare_background.py"
        shutil.copy2(HERE / self.helper.name, self.helper)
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
            "zipfile",
            "hashlib",
            "json",
            "sqlite3",
            "tempfile",
            "argparse",
            "app_jobs",
            "fastapi",
            "pydantic",
            "compare_background",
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

    def has_fastapi(self):
        """Probe the python3 the tool will use, ignoring caller code."""
        probe = subprocess.run(
            [
                "python3",
                "-IBc",
                "import fastapi, pydantic; assert pydantic.VERSION.startswith('2.')",
            ],
            env=self.env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            timeout=30,
        )
        return probe.returncode == 0

    def compare(self, command="compare"):
        """Run compare beside a hostile package and an inert queue."""
        package = self.cwd / PACKAGE
        package.mkdir(exist_ok=True)
        for name in ("__init__.py", "jobs.py", "routes.py"):
            (package / name).write_text(self.hostile)
        (self.cwd / "jobs.db").write_text(MARKER)
        before = snapshot(self.cwd), snapshot(self.deploy)
        result = self.run_tool(command)
        self.assertEqual((snapshot(self.cwd), snapshot(self.deploy)), before)
        self.assertEqual(list(self.temp.iterdir()), [], "compare data was retained")
        return result

    def compare_fails(self, command="compare"):
        result = self.compare(command)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(len(result.stderr.splitlines()), 1, result.stderr)
        self.assertNotIn("--help", result.stderr, "compare was not recognized")
        self.assertNotRegex(result.stderr, r"\wError|Errno")
        for private in {str(self.root), str(self.root.resolve())}:
            self.assertNotIn(private, result.stderr)
        return result.stderr

    def initialized_copy(self):
        """Return a new caller's package, copied from one init."""
        if not (self.cwd / PACKAGE).exists():
            self.succeeds("init")
        return Path(shutil.copytree(self.cwd / PACKAGE, self.caller() / PACKAGE))

    def install_runner(self):
        """Deploy the optional runner. Other tests run without it."""
        source = self.deploy / RUNNER
        shutil.copy2(HERE / RUNNER, source)
        source.chmod(0o644)  # the project copy must not inherit this mode
        self.assertEqual(snapshot(self.deploy)[RUNNER], RUNNER_SHA256)
        return source

    def refuses(self, command, cwd):
        before = snapshot(self.root)
        self.fails(1, command, cwd=cwd)
        self.assertEqual(snapshot(self.root), before)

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
                self.assertIn("init-full-stack", output)
                self.assertIn("init-invoice-csv", output)
                self.assertIn("init-postgres-csv", output)
                self.assertIn("fastapi-csv-worker-c264b811", output)
                self.assertIn("Jobs.work_approved", output)
                self.assertIn(FULL_STACK + ".zip", output)
                for command in ("demo", "init", "init-postgres", "check", "compare", "recover"):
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
            ("init-postgres", "other.zip"),
            ("init-postgres-csv", "other.zip"),
            ("init-full-stack", "other.zip"),
            ("init-invoice-csv", "other"),
            ("compare", "--json"),
            ("recover", str(self.cwd / MARKER)),
            ("recover", "--work"),
            ("compare", str(self.cwd / MARKER)),
            ("add-runner", str(self.cwd / MARKER)),
            ("check-runner", "--json"),
            ("add-runner", "check-runner"),
            ("add-run",),
            ("check-run",),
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
        self.assertIn("Adapt the calculation", output)
        self.assertTrue(output.replace(PACKAGE, "").strip(" \n./"), "missing next step")
        package = self.cwd / PACKAGE
        self.assertEqual(set(self.cwd.iterdir()) - before, {package})
        self.assertEqual(snapshot(package), self.bundle)
        self.assertEqual(package.stat().st_mode & 0o077, 0)
        self.assertIn("matches", self.succeeds("check"))
        self.assertEqual(snapshot(package), self.bundle)

    def test_invoice_csv_copies_only_the_reviewed_demo(self):
        command = "init-invoice-csv"
        self.refuses(command, self.cwd)  # Optional assets missing.
        scripts = ("invoice_csv.py", "check_invoice_csv.py")
        expected = {PACKAGE: "other", **{f"{PACKAGE}/{n}": h for n, h in self.bundle.items()}}
        for name in scripts:
            source = HERE / (name + ".txt")
            shutil.copy2(source, self.deploy)
            expected[name] = hashlib.sha256(source.read_bytes()).hexdigest()

        for path in (self.deploy / "invoice_csv.py.txt", self.deploy / PACKAGE / "jobs.py"):
            data = path.read_bytes()
            path.write_bytes(data[:-1] + b"!")
            self.refuses(command, self.cwd)
            path.write_bytes(data)

        target = self.cwd / "invoice-demo"
        before = set(self.cwd.iterdir())
        self.assertIn("check_invoice_csv", self.succeeds(command))
        self.assertEqual(set(self.cwd.iterdir()) - before, {target})
        self.assertEqual(snapshot(target), expected)
        self.assertEqual(target.stat().st_mode & 0o077, 0)
        self.assertIn("matches", self.succeeds("check", cwd=target))
        (target / "invoice_csv.py").write_text("edited")
        self.refuses(command, self.cwd)

    def test_init_does_not_hide_an_existing_module(self):
        for suffix in (".py", ".pyc", ".so"):
            with self.subTest(suffix=suffix):
                project = self.caller()
                (project / "pyproject.toml").write_text('[project]\nname = "my-app"\n')
                (project / (PACKAGE + suffix)).write_text(self.hostile)
                self.refuses("init", project)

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

    def test_postgres_requires_the_pinned_local_zip(self):
        self.refuses("init-postgres", self.cwd)
        for label, create in {
            "changed": lambda p: p.write_text(MARKER),
            "link": lambda p: p.symlink_to(self.deploy / TOOL),
            "directory": lambda p: p.mkdir(),
            "fifo": os.mkfifo,
            "oversized": lambda p: p.write_bytes(b"x" * (2 << 20)),
        }.items():
            with self.subTest(label):
                cwd = self.caller()
                create(cwd / (POSTGRES + ".zip"))
                self.refuses("init-postgres", cwd)

    def test_postgres_unpacks_only_once_without_execution(self):
        # Substitute a tiny, locally built fixture in the disposable deployment.
        path = self.cwd / (POSTGRES + ".zip")
        files = {
            "README.md": MARKER,
            "first_worker/__init__.py": self.hostile,
            "first_worker/app_jobs/calculation.py": self.hostile,
            "postgres_reports/preview.py": self.hostile,
        }
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in files.items():
                archive.writestr(f"{POSTGRES}/{name}", data)
        self.refuses("init-postgres", self.cwd)
        script = self.deploy / TOOL
        pin = "33f295d886480f9875ec589d25c84ec0c1721268a368f2a1421452e7db51df2a"
        fixture = hashlib.sha256(path.read_bytes()).hexdigest()
        script.write_text(script.read_text().replace(pin, fixture))
        before = snapshot(self.cwd)
        self.assertIn("README.md", self.succeeds("init-postgres"))
        for name, data in files.items():
            before[f"{POSTGRES}/{name}"] = hashlib.sha256(data.encode()).hexdigest()
        target = self.cwd / POSTGRES
        for item in [target, *target.rglob("*")]:
            self.assertEqual(item.stat().st_mode & 0o077, 0)
            if item.is_dir():
                before[str(item.relative_to(self.cwd))] = "other"
        self.assertEqual(snapshot(self.cwd), before)
        self.refuses("init-postgres", self.cwd)
        target.rename(self.root / "keep")
        target.symlink_to(self.root / "keep")
        self.refuses("init-postgres", self.cwd)

    def test_full_stack_only_unpacks_the_template_layout(self):
        pin = "efa8093893b24998c40e616f5378baa9cd68d4a13e97f493a14586804a6d2f32"
        folders = {
            "": "LICENSE README.md",
            "python/first_worker/": "__init__.py",
            "python/first_worker/app_jobs/": "__init__.py calculation.py jobs.py routes.py",
            "python/postgres_reports/": "__init__.py db.py routes.py schema.sql worker.py",
            "python/postgres_reports/full_stack/": (
                "__init__.py adapter.py approvals.sql check.py SavedMarchReport.tsx"
            ),
        }
        self.check_zip_layout("init-full-stack", FULL_STACK, pin, folders, "README.md")

    def test_postgres_csv_only_unpacks_the_compose_layout(self):
        pin = "e6bd5b07f96bdb5723e55089f719d794dff99fe135cbb967488a91572bce8ac0"
        folders = {
            "": "LICENSE",
            "first_worker/": "__init__.py",
            "first_worker/app_jobs/": "__init__.py calculation.py jobs.py",
            "postgres_reports/": "__init__.py db.py service.py",
            "postgres_reports/readings/": "__init__.py routes.py schema.sql service.py worker.py",
            "postgres_reports/readings/compose/": (
                "Dockerfile Dockerfile.dockerignore README.md api.py compose.yaml "
                "demo.py requirements.txt seed.sql"
            ),
        }
        self.check_zip_layout(
            "init-postgres-csv", POSTGRES_CSV, pin, folders,
            "postgres_reports/readings/compose/README.md",
        )

    def check_zip_layout(self, command, project, pin, folders, readme):
        self.refuses(command, self.cwd)
        path = self.cwd / (project + ".zip")
        files = [folder + name for folder, names in folders.items() for name in names.split()]
        script = self.deploy / TOOL
        original = script.read_text()
        self.assertIn(pin, original)

        def fixture(names):
            with zipfile.ZipFile(path, "w") as archive:
                for name in names:
                    archive.writestr(f"{project}/{name}", self.hostile)
            return hashlib.sha256(path.read_bytes()).hexdigest()

        fixture(files)
        self.refuses(command, self.cwd)
        # A matching checksum cannot admit missing, renamed or extra files.
        last = Path(files[-1])
        other = str(last.with_name("other" + last.suffix))
        for names in (files[:-1], files[:-1] + [other], files + [other]):
            partial = fixture(names)
            script.write_text(original.replace(pin, partial))
            self.refuses(command, self.cwd)

        script.write_text(original.replace(pin, fixture(files)))
        self.assertIn(f"{project}/{readme}", self.succeeds(command))
        target = self.cwd / project
        actual = [str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()]
        self.assertCountEqual(actual, files)
        for name in files:
            self.assertEqual((target / name).read_text(), self.hostile)
        self.refuses(command, self.cwd)
        (target / readme).write_text("local edits")
        self.refuses(command, self.cwd)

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

    def alterations(self):
        def link(path):
            target = path.parent.parent / "identical copy"
            path.rename(target)
            path.symlink_to(target)

        return {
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

    def test_check_rejects_each_altered_file(self):
        for name in self.bundle:
            for label, change in self.alterations().items():
                with self.subTest(name=name, change=label):
                    package = self.initialized_copy()
                    change(package / name)
                    self.fails(1, "check", cwd=package.parent)

    def test_check_rejects_missing_or_linked_package(self):
        self.fails(1, "check")
        package, linked = self.initialized_copy(), self.caller()
        (linked / PACKAGE).symlink_to(package, target_is_directory=True)
        self.fails(1, "check", cwd=linked)

    def test_installer_bytecode_is_not_part_of_the_starter(self):
        cache = self.deploy / PACKAGE / "__pycache__"
        cache.mkdir()
        (cache / "jobs.pyc").write_bytes(b"not bytecode")
        self.succeeds("init")
        self.assertEqual(snapshot(self.cwd / PACKAGE), self.bundle)
        self.assertEqual(json.loads(self.succeeds("demo")), EXPECTED)
        cache.rename(self.root / "other")
        cache.symlink_to(self.root / "other", target_is_directory=True)
        self.fails(1, "demo")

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

    def test_compare_with_fastapi(self):
        if not self.has_fastapi():
            self.skipTest("FastAPI and Pydantic v2 are not installed")
        result = self.compare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(result.stdout.splitlines()), 1)
        self.assertEqual(
            json.loads(result.stdout),
            {
                "backgroundTasks": {"status": 202, "normal": 2, "interrupted": None},
                "worker": {
                    "status": 202,
                    "before": "pending",
                    "after": "succeeded",
                    "minimumInvoices": 2,
                    "otherOwnerStatus": 404,
                },
            },
        )

    def test_recover_one_of_two_identical_requests(self):
        if not self.has_fastapi():
            self.skipTest("FastAPI and Pydantic v2 required")
        result = self.compare("recover")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(json.loads(result.stdout), {
            "id": "march", "lostStatus": 202,
            "owner": 1, "before": "pending", "after": "succeeded", "minimumInvoices": 2,
            "otherOwner": 2, "otherBefore": "pending", "otherAfter": "pending",
        })

    def test_recover_stops_if_approval_no_longer_matches_at_pickup(self):
        from unittest.mock import patch
        from compare_background import BATCH, KEY, finish_one
        from report_jobs.jobs import Conflict, Jobs

        jobs = Jobs(self.root / "jobs.db")
        jobs.init()
        earlier = jobs.submit(2, KEY, BATCH)
        pending = jobs.submit(1, KEY, BATCH)
        with patch.object(Jobs, "work_approved", side_effect=Conflict) as pickup:
            with self.assertRaisesRegex(RuntimeError, "approval no longer matches"):
                finish_one(self.root, jobs.revision)
        pickup.assert_called_once_with(1, KEY, jobs.revision, BATCH)
        self.assertEqual(jobs.read(1, KEY), pending)
        self.assertEqual(jobs.read(2, KEY), earlier)

    def test_recover_checks_approval_before_work(self):
        from compare_background import BATCH, KEY, finish_one
        from report_jobs.jobs import Jobs

        for case in ("missing", "changed", "revision", "finished"):
            with self.subTest(case=case), tempfile.TemporaryDirectory(dir=self.root) as work:
                jobs = Jobs(Path(work, "jobs.db"))
                jobs.init()
                other = jobs.submit(2, KEY, BATCH)
                if case != "missing":
                    batch = dict(BATCH, payment=50) if case == "changed" else BATCH
                    jobs.submit(1, KEY, batch)
                if case == "finished":
                    jobs.work_request(1, KEY)
                before = jobs.read(1, KEY)
                with self.assertRaises(RuntimeError):
                    finish_one(work, "0" * 64 if case == "revision" else jobs.revision)
                self.assertEqual(jobs.read(1, KEY), before)
                self.assertEqual(jobs.read(2, KEY), other)

    def test_compare_without_fastapi(self):
        if self.has_fastapi():
            self.skipTest("FastAPI and Pydantic v2 are installed")
        self.assertIn("FastAPI", self.compare_fails("recover"))
        message = self.compare_fails()
        self.assertIn("FastAPI", message)
        self.assertIn("--with fastapi==0.168.3 before primitive-fastapi-worker", message)

    def test_compare_rejects_broken_helper(self):
        # Order matters: the last two cases replace the file itself.
        for label, change in {
            "raises": lambda p: p.write_text(f"raise RuntimeError({MARKER!r})\n"),
            "syntax error": lambda p: p.write_text(f"def broken( # {MARKER}\n"),
            "empty": lambda p: p.write_text(""),
            "wrong output": lambda p: p.write_text(f"print({MARKER!r})\n"),
            "other report": lambda p: p.write_text("print({})\n"),
            "missing": lambda p: p.unlink(),
            "directory": lambda p: p.mkdir(),
        }.items():
            with self.subTest(label):
                change(self.helper)
                self.compare_fails()
                self.compare_fails("recover")

    def test_other_modes_work_without_helper(self):
        self.helper.unlink()
        self.succeeds("--help")
        self.demo_succeeds()
        self.succeeds("init")
        self.assertIn("matches", self.succeeds("check"))

    def test_runner_add_and_check(self):
        self.install_runner()
        project = self.initialized_copy().parent
        self.assertFalse((self.cwd / RUNNER).exists(), "init added the runner")
        (project / "main.py").write_text(self.hostile)
        (project / "jobs.db").write_text(MARKER)
        target = project / RUNNER
        before = snapshot(self.root)
        self.fails(2, "add-runner", "extra", cwd=project)
        self.assertEqual(snapshot(self.root), before)
        self.succeeds("add-runner", cwd=project)
        before[str(target.relative_to(self.root))] = RUNNER_SHA256
        self.assertEqual(snapshot(self.root), before)
        info = target.stat()
        self.assertEqual(info.st_mode & 0o7777, 0o600)
        self.succeeds("check-runner", cwd=project)
        self.assertEqual(snapshot(self.root), before)
        after = target.stat()
        for field in ("st_ino", "st_mode", "st_mtime_ns"):
            self.assertEqual(getattr(after, field), getattr(info, field))

    def test_add_runner_never_overwrites(self):
        source = self.install_runner()
        for label, create in {
            "identical file": lambda p: shutil.copy2(source, p),
            "user file": lambda p: p.write_text(self.hostile),
            "directory": lambda p: p.mkdir(),
            "link": lambda p: p.symlink_to(source),
            "dangling link": lambda p: p.symlink_to(self.root / "absent"),
        }.items():
            with self.subTest(label):
                project = self.initialized_copy().parent
                create(project / RUNNER)
                self.refuses("add-runner", project)

    def test_runner_commands_require_original_setup(self):
        source, same_size = self.install_runner(), self.alterations()["same size"]
        changes = {n: lambda p, n=n: same_size(p / n) for n in self.bundle}
        changes["missing file"] = lambda p: (p / "README.md").unlink()
        changes["missing setup"] = shutil.rmtree
        changes["linked setup"] = lambda p: p.symlink_to(p.rename(p.parent / "moved"))
        for command in ("add-runner", "check-runner"):
            for label, change in changes.items():
                with self.subTest(command=command, change=label):
                    package = self.initialized_copy()
                    if command == "check-runner":
                        shutil.copy2(source, package.parent / RUNNER)
                    change(package)
                    self.refuses(command, package.parent)

    def test_check_runner_rejects_altered_copy(self):
        self.install_runner()
        for label, change in self.alterations().items():
            with self.subTest(label):
                project = self.initialized_copy().parent
                self.succeeds("add-runner", cwd=project)
                change(project / RUNNER)
                self.refuses("check-runner", project)
        if os.geteuid():  # root can read any mode
            project = self.initialized_copy().parent
            self.succeeds("add-runner", cwd=project)
            (project / RUNNER).chmod(0)
            self.fails(1, "check-runner", cwd=project)

    def test_runner_commands_reject_bad_installed_source(self):
        source = self.install_runner()
        empty, added = (self.initialized_copy().parent for _ in range(2))
        self.succeeds("add-runner", cwd=added)
        for change in (lambda: source.write_text(self.hostile), source.unlink):
            change()
            self.refuses("add-runner", empty)
            self.refuses("check-runner", added)
        # Matching each other is not enough: both differ from the reviewed file.
        for path in (source, added / RUNNER):
            path.write_text(self.hostile)
        self.refuses("check-runner", added)
        self.succeeds("check", cwd=added)

    def test_runner_through_a_link(self):
        self.install_runner()
        self.succeeds("init")
        (self.root / TOOL).symlink_to(self.deploy / TOOL)
        (self.root / RUNNER).write_text(self.hostile)  # decoy beside the link
        self.deploy = self.root
        self.succeeds("add-runner")
        self.assertEqual(snapshot(self.cwd)[RUNNER], RUNNER_SHA256)
        self.succeeds("check-runner")


if __name__ == "__main__":
    unittest.main()
