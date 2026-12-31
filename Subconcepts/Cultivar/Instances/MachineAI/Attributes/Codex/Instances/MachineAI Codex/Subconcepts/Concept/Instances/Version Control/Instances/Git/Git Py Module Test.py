import os
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import TextIO

import pytest

from concept_py_module import Concept
import git_py_module
import py_bootstrap
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Several writers keep their work in separate folders and exchange it
# through a local repository. No network service is needed.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_git_that_exits_non_zero_is_raised_only_by_the_form_that_raises(grove: Path) -> None:
	assert git_py_module.run("rev-parse", "nowhere").returncode != 0
	with pytest.raises(RuntimeError, match="git rev-parse failed"):
		git_py_module.read("rev-parse", "nowhere")


# Git is taking in a letter when somebody presses Ctrl-C, ends the call or closes the terminal. The
# launcher passes the stop on to git as well. Only an exchange with a remote has a time limit.
@pytest.mark.skipif(os.name != "posix", reason="A stop can be held back on Unix")
@pytest.mark.parametrize(("stop", "seconds", "kept"), [
	("SIGINT", None, True), ("SIGTERM", None, True), ("SIGHUP", None, True), ("SIGTERM", 60, False),
])
def test_a_stop_waits_for_git_but_not_for_a_remote(grove: Path, stop: str, seconds: int | None, kept: bool) -> None:
	os.mkfifo(grove / "letter")
	with _calling(f"run('hash-object', '-w', '--', 'letter', seconds={seconds})", root=grove) as call:
		with suppress(BrokenPipeError), _once_git_reads(grove / "letter", call=call) as letter:
			os.killpg(call.pid, signal.Signals[stop])
			letter.write("Dear reader")
		assert call.wait(timeout=20)
	name = subprocess.run(["git", "hash-object", "--stdin"], input="Dear reader", capture_output=True, text=True).stdout.strip()
	assert (git_py_module.run("cat-file", "-e", name).returncode == 0) is kept


# ...But a hook reads the letter before the note is committed, and nobody writes it. Whoever stops
# the call then has the folder back at once.
@pytest.mark.skipif(os.name != "posix", reason="These signals exist on Unix")
@pytest.mark.parametrize("stop", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_a_stop_ends_a_commit_that_waits_for_its_hook(grove: Path, stop: str) -> None:
	os.mkfifo(grove / "letter")
	hook = grove / ".git/hooks/pre-commit"
	hook.parent.mkdir(exist_ok=True)
	# A shell would let a stop reach the program it waits for.
	hook.write_text("#!/bin/sh\nexec cat letter\n", encoding="utf-8")
	hook.chmod(0o755)
	(grove / "note").write_text("Come by on Sunday.\n", encoding="utf-8")
	before = version_control_py_module.current_commit()
	with _calling("commit_paths(['note'], message='Leave a note')", root=grove) as call:
		with _once_git_reads(grove / "letter", call=call):
			os.killpg(call.pid, signal.Signals[stop])
			assert call.wait(timeout=20)
	assert version_control_py_module.current_commit() == before
	assert not (grove / ".git/index.lock").exists()


_CALLS_GIT = """
import sys
from pathlib import Path
import py_bootstrap
import git_py_module
from py_lib_py_module import run_main

def main():
	py_bootstrap.GROVE_FOLDER_ROOT = Path.cwd()
	git_py_module.CALL

sys.exit(run_main(main))
"""


def _calling(call: str, *, root: Path) -> subprocess.Popen:
	return subprocess.Popen(
		[sys.executable, "-c", _CALLS_GIT.replace("CALL", call)], cwd=root, start_new_session=True,
		env={**os.environ, "PYTHONPATH": str(py_bootstrap.CODE_FOLDER)}, stderr=subprocess.DEVNULL,
	)


def _once_git_reads(letter: Path, *, call: subprocess.Popen) -> TextIO:
	while call.poll() is None:
		with suppress(OSError):
			return os.fdopen(os.open(letter, os.O_WRONLY | os.O_NONBLOCK), "w")
		time.sleep(0.01)
	raise AssertionError("the call ended before git read the letter")


# A caller that ran git itself would have to change if another system took its place.
def test_only_version_control_runs_git_through_this_module() -> None:
	home = Concept.parse(value="Version Control").to_folder_path()
	importers = [
		path for rel in version_control_py_module.listed_paths(name="*.py")
		if "import git_py_module\n" in (path := py_bootstrap.GROVE_FOLDER_ROOT / rel).read_text(encoding="utf-8")
	]
	assert importers
	assert [path for path in importers if not path.is_relative_to(home)] == []


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	_git("init", "-q", root=tmp_path)
	(tmp_path / ".gitignore").write_text("ignored/\n", encoding="utf-8")
	_git("add", ".gitignore", root=tmp_path)
	_git("commit", "-q", "-m", "root", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	return tmp_path
