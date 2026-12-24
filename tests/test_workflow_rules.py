"""Checks of the GitHub Actions workflows.

The rules are text checks, so no YAML package is needed. The shell steps are
also run for real, with ``python``, ``curl`` and the network parts of ``git``
replaced by stubs.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from support import ROOT, fixture_rows, run_build_script

from ahd.arcgis import LAYERS

WORKFLOWS = ROOT / ".github" / "workflows"
BUILD = "build-states.yml"
KEEPALIVE = "keepalive.yml"
BASH = shutil.which("bash")
GIT = shutil.which("git")


def read(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def steps(name: str) -> dict[str, str]:
    """Return the text of every step by step name."""
    _, *parts = re.split(r"(?m)^      - name: ", read(name))
    return {part.split("\n", 1)[0]: part for part in parts}


def shell_script(step: str) -> str:
    """Return the ``run`` block of a step."""
    block = re.search(r"(?m)^        run: \|\n((?:          .*\n|\n)+)", step + "\n")
    assert block is not None
    return textwrap.dedent(block.group(1))


class WorkflowRulesTest(unittest.TestCase):
    def test_actions_pinned_by_sha(self) -> None:
        uses = re.findall(r"uses:\s*(\S+)", read(BUILD) + read(KEEPALIVE))
        self.assertEqual(len(uses), 2)
        for ref in uses:
            self.assertRegex(ref, r"@[0-9a-f]{40}$")

    def test_checkout_no_persisted_credentials(self) -> None:
        self.assertIn("uses: actions/checkout@", steps(BUILD)["Check out"])
        self.assertIn("persist-credentials: false", steps(BUILD)["Check out"])

    def test_monthly_schedule(self) -> None:
        text = read(BUILD)
        self.assertEqual(re.findall(r'cron: (".*?")', text), ['"37 18 2 * *"'])
        inputs = text[text.index("workflow_dispatch:") : text.index("permissions:")]
        self.assertRegex(inputs, r"force_fail:\n(?:.*\n)*?\s+type: boolean")
        self.assertRegex(inputs, r'accept_drop:\n(?:.*\n)*?\s+default: ""')

    def test_no_secrets_but_telegram(self) -> None:
        for name in (BUILD, KEEPALIVE):
            text = read(name)
            allowed = {"TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"}
            self.assertLessEqual(set(re.findall(r"secrets\.(\w+)", text)), allowed)
            self.assertNotRegex(text, r"secrets\[|toJSON\(secrets|secrets: inherit")
        users = [name for name, step in steps(BUILD).items() if "secrets." in step]
        self.assertEqual(users, ["Telegram notice"])

    def test_minimal_permissions_and_no_tracing(self) -> None:
        grants = {BUILD: "contents: write", KEEPALIVE: "actions: write"}
        for name, granted in grants.items():
            text = read(name)
            self.assertRegex(text, r"(?m)^permissions: \{\}$")
            self.assertEqual(re.findall(r"\w+: write", text), [granted])
            self.assertNotIn("write-all", text)
            self.assertNotRegex(text, r"set -\w*x|xtrace")

    def test_no_expressions_inside_shell_scripts(self) -> None:
        for name in (BUILD, KEEPALIVE):
            for title, step in steps(name).items():
                if "run: |" in step:
                    self.assertNotIn("${{", shell_script(step), title)

    def test_only_the_notice_runs_after_a_failure(self) -> None:
        conditions = {
            name: re.findall(r"(?m)^        if: (.*)$", step)
            for name, step in steps(BUILD).items()
        }
        self.assertEqual(conditions.pop("Forced failure"), ["inputs.force_fail"])
        self.assertEqual(conditions.pop("Telegram notice"), ["always()"])
        self.assertEqual({name: c for name, c in conditions.items() if c}, {})
        self.assertNotIn("continue-on-error", read(BUILD))

    def test_step_order(self) -> None:
        self.assertEqual(
            list(steps(BUILD)),
            [
                "Forced failure",
                "Check branch",
                "Check out",
                "Set up Python",
                "Unit tests",
                "Download Gazetteer",
                "Build states",
                "Commit data if changed",
                "Telegram notice",
            ],
        )
        self.assertIn("python -I -m unittest discover -s tests", read(BUILD))

    def test_gazetteer_is_checked_before_use(self) -> None:
        step = steps(BUILD)["Download Gazetteer"]
        self.assertRegex(step, r"GAZETTEER_SHA256: [0-9a-f]{64}\n")
        script = shell_script(step)
        for option in ("--fail", "--retry"):
            self.assertIn(option, script)
        self.assertLess(script.index("sha256sum --check"), script.index("unzip"))

    def test_keepalive_targets(self) -> None:
        self.assertIn(f"{BUILD} {KEEPALIVE}", read(KEEPALIVE))
        self.assertRegex(read(KEEPALIVE), r'cron: "\d+ \d+ \* \* 1"')


@unittest.skipUnless(BASH and GIT, "needs bash and git")
class ShellStepTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.temp = Path(folder.name)
        self.bin = self.temp / "bin"
        self.bin.mkdir()
        self.work = self.temp / "work"
        self.work.mkdir()

    def stub(self, name: str, body: str) -> None:
        """Put a command on the PATH that logs its arguments, one per line."""
        path = self.bin / name
        log = f'printf "%s\\n" "$@" >> "{self.temp}/{name}.log"'
        path.write_text(f"#!{BASH}\n{log}\n{body}\n")
        path.chmod(0o755)

    def logged(self, name: str) -> list[str]:
        path = self.temp / f"{name}.log"
        return path.read_text().splitlines() if path.exists() else []

    def outputs(self) -> dict[str, str]:
        path = self.temp / "output"
        lines = path.read_text().splitlines() if path.exists() else []
        return dict(line.split("=", 1) for line in lines)

    def run_step(self, name: str, **env: str) -> subprocess.CompletedProcess[str]:
        # The same shell options as a GitHub runner; no inherited variables.
        return subprocess.run(
            [str(BASH), "-e", "-c", shell_script(steps(BUILD)[name])],
            cwd=self.work,
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "HOME": str(self.temp),
                "RUNNER_TEMP": str(self.temp),
                "GITHUB_OUTPUT": str(self.temp / "output"),
                "GIT_CONFIG_NOSYSTEM": "1",
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def build_step(self, output: str = "", code: int = 0, accept_drop: str = ""):
        (self.temp / "canned.txt").write_text(output)
        self.stub("python", f'cat "{self.temp}/canned.txt"\nexit {code}')
        return self.run_step("Build states", ACCEPT_DROP=accept_drop)

    def test_summary_matches_what_the_script_prints(self) -> None:
        rows = {spec.name: fixture_rows(f"{k}_page.json") for k, spec in LAYERS.items()}
        summaries = []
        for word in ("wrote", "unchanged"):
            code, output = run_build_script(self.temp / "docs", rows)
            self.assertEqual(code, 0)
            self.assertTrue(output.splitlines()[-1].startswith(word))
            self.assertEqual(self.build_step(output).returncode, 0)
            summaries.append(self.outputs()["summary"])
        self.assertRegex(summaries[0], r"^states=3 places=[1-9]\d+$")
        self.assertEqual(summaries[0], summaries[1])

    def test_failed_build_fails_the_step(self) -> None:
        result = self.build_step("failed: GuardError: CA: no records", code=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.outputs(), {})

    def test_accept_drop_becomes_arguments(self) -> None:
        for value, expected in (
            ("", []),
            ("AS", ["--accept-drop", "AS"]),
            (" AS  MP ", ["--accept-drop", "AS", "--accept-drop", "MP"]),
        ):
            with self.subTest(value=value):
                (self.temp / "python.log").unlink(missing_ok=True)
                self.assertEqual(self.build_step(accept_drop=value).returncode, 0)
                arguments = self.logged("python")
                self.assertEqual(arguments[:2], ["-I", "scripts/build_states.py"])
                start = arguments.index("--verbose") + 1
                self.assertEqual(arguments[start:], expected)

    def test_bad_accept_drop_stops_before_the_build(self) -> None:
        bad = ("as", "ASX", "A", "AS,MP", "--docs", "*", "$(id)", "AS;id", "AS\nid")
        for value in bad:
            with self.subTest(value=value):
                self.assertNotEqual(self.build_step(accept_drop=value).returncode, 0)
                self.assertEqual(self.logged("python"), [])

    def test_only_the_main_branch_may_run(self) -> None:
        self.assertIn("REF: ${{ github.ref }}\n", steps(BUILD)["Check branch"])
        for ref, allowed in (
            ("refs/heads/main", True),
            ("refs/heads/feature", False),
            ("refs/heads/main2", False),
            ("refs/tags/main", False),
            ("", False),
        ):
            with self.subTest(ref=ref):
                result = self.run_step("Check branch", REF=ref)
                self.assertEqual(result.returncode == 0, allowed, result.stdout)

    def test_bad_gazetteer_checksum_stops_before_unzip(self) -> None:
        self.stub("curl", "")
        self.stub("unzip", "")
        for code, unzipped in ((1, False), (0, True)):
            with self.subTest(checksum_exit=code):
                # cat records the checksum line that the step pipes in.
                self.stub("sha256sum", f'cat > "{self.temp}/checked"\nexit {code}')
                result = self.run_step(
                    "Download Gazetteer",
                    GAZETTEER_URL="https://example.org/g.zip",
                    GAZETTEER_SHA256="abc123",
                )
                self.assertEqual(result.returncode == 0, unzipped, result.stderr)
                self.assertEqual(bool(self.logged("unzip")), unzipped)
                self.assertEqual(
                    (self.temp / "checked").read_text(),
                    f"abc123  {self.temp}/gazetteer.zip\n",
                )
        self.assertIn("https://example.org/g.zip", self.logged("curl"))

    def git(self, *arguments: str) -> str:
        identity = ("-c", "user.name=t", "-c", "user.email=t@example.org")
        return subprocess.run(
            [str(GIT), *identity, *arguments],
            cwd=self.work,
            capture_output=True,
            text=True,
            check=True,
        ).stdout

    def commit_step(self, failing: str = "none") -> int:
        # Only local git commands are real: nothing is pulled or pushed.
        self.stub(
            "git",
            f'case "$1" in {failing}) exit 1 ;; pull|push) ;; '
            f'*) exec "{GIT}" "$@" ;; esac',
        )
        return self.run_step(
            "Commit data if changed",
            GITHUB_TOKEN="test-token",
            GITHUB_REPOSITORY="owner/repo",
        ).returncode

    def make_repository(self) -> Path:
        """Create a repository with two published files; return its docs folder."""
        docs = self.work / "docs"
        docs.mkdir()
        for name in ("AS", "CA"):
            (docs / f"{name}.json").write_text("old")
        self.git("init", "--quiet")
        self.git("add", "docs")
        self.git("commit", "--quiet", "-m", "first")
        return docs

    def test_failed_pull_or_push_fails_the_step(self) -> None:
        docs = self.make_repository()
        for command in ("pull", "push"):
            with self.subTest(command=command):
                (docs / "CA.json").write_text(f"before failed {command}")
                self.assertNotEqual(self.commit_step(failing=command), 0)
                self.assertIn(command, self.logged("git"))
                self.assertNotIn("changed", self.outputs())
        # Nothing may be pushed after a failed pull.
        (self.temp / "git.log").unlink()
        (docs / "CA.json").write_text("again")
        self.commit_step(failing="pull")
        self.assertNotIn("push", self.logged("git"))

    def test_commit_includes_removed_files_and_only_docs(self) -> None:
        docs = self.make_repository()
        self.assertEqual(self.commit_step(), 0)
        self.assertEqual(self.outputs(), {"changed": "false"})
        self.assertNotIn("push", self.logged("git"))

        (docs / "AS.json").unlink()
        (docs / "CA.json").write_text("new")
        (docs / "TX.json").write_text("added")
        (self.work / "stray.txt").write_text("not data")
        self.assertEqual(self.commit_step(), 0)
        self.assertEqual(self.outputs()["changed"], "true")
        changes = self.git("show", "--name-status", "--format=", "HEAD").split()
        self.assertEqual(
            changes, ["D", "docs/AS.json", "M", "docs/CA.json", "A", "docs/TX.json"]
        )
        self.assertIn("HEAD:main", self.logged("git"))

    def notice(self, **env: str) -> str:
        """Run the Telegram step with a stub curl and return its output."""
        self.stub("curl", "")
        defaults = {
            "TELEGRAM_BOT_TOKEN": "fake-token",
            "TELEGRAM_CHAT_ID": "1",
            "STATUS": "success",
            "SUMMARY": "states=55 places=74100",
            "CHANGED": "true",
            "TRIGGER": "schedule",
            "RUN_URL": "https://github.com/owner/repo/actions/runs/1",
        }
        result = self.run_step("Telegram notice", **{**defaults, **env})
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_success_notice_is_short_and_complete(self) -> None:
        text = self.notice()
        for part in ("affordable-housing-data", "states=55 places=74100", "true"):
            self.assertIn(part, text)
        self.assertLess(len(text), 300)
        self.assertIn("text=affordable-housing-data", "\n".join(self.logged("curl")))

    def test_failure_notice_links_the_run(self) -> None:
        text = self.notice(STATUS="failure", SUMMARY="", CHANGED="")
        self.assertIn("affordable-housing-data", text)
        self.assertIn("https://github.com/owner/repo/actions/runs/1", text)

    def test_missing_telegram_secret_only_warns(self) -> None:
        self.assertIn("::warning::", self.notice(TELEGRAM_BOT_TOKEN=""))
        self.assertEqual(self.logged("curl"), [])

    def test_scripts_have_valid_syntax(self) -> None:
        for name in (BUILD, KEEPALIVE):
            for title, step in steps(name).items():
                if "run: |" in step:
                    result = subprocess.run(
                        [str(BASH), "-n", "-c", shell_script(step)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, f"{title}: {result.stderr}")


if __name__ == "__main__":
    unittest.main()
