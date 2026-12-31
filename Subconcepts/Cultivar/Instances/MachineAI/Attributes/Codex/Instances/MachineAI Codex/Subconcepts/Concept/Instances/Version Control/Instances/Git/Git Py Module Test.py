import os
import signal
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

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


_KEEPS_A_LETTER = """
import sys
from pathlib import Path
import py_bootstrap
import git_py_module
from py_lib_py_module import run_main

def main():
	git_py_module.run("hash-object", "-w", "--", "letter", seconds=SECONDS, root=Path.cwd())

sys.exit(run_main(main))
"""


# Git is taking in a letter when somebody stops the call. The launcher passes the stop on to git
# as well. Only an exchange with a remote has a time limit.
@pytest.mark.skipif(os.name != "posix", reason="A stop can be held back on Unix")
@pytest.mark.parametrize(("seconds", "kept"), [("None", True), ("60", False)])
def test_a_stop_waits_for_git_but_not_for_a_remote(grove: Path, seconds: str, kept: bool) -> None:
	os.mkfifo(grove / "letter")
	with subprocess.Popen(
		[sys.executable, "-c", _KEEPS_A_LETTER.replace("SECONDS", seconds)], cwd=grove, start_new_session=True,
		env={**os.environ, "PYTHONPATH": str(py_bootstrap.CODE_FOLDER)}, stderr=subprocess.DEVNULL,
	) as call:
		with suppress(BrokenPipeError), (grove / "letter").open("w") as letter:
			os.killpg(call.pid, signal.SIGTERM)
			letter.write("Dear reader")
		assert call.wait(timeout=20)
	name = subprocess.run(["git", "hash-object", "--stdin"], input="Dear reader", capture_output=True, text=True).stdout.strip()
	assert (git_py_module.run("cat-file", "-e", name).returncode == 0) is kept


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
