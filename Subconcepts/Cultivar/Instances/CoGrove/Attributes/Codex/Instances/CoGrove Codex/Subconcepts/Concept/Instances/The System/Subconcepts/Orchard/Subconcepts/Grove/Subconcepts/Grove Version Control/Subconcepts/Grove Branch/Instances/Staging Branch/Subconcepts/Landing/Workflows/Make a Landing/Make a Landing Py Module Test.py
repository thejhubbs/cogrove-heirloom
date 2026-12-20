import base64
import json
import os
import subprocess
import urllib.parse
from collections.abc import Callable
from pathlib import Path

import pytest

import py_bootstrap
import github_forge_py_module
import make_a_landing_py_module
import make_a_landing_py_script
import remote_repository_py_module


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _git("rev-parse", ref, root=root).strip()


def _commit(root: Path, *, rel: str, text: str) -> None:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	_git("add", rel, root=root)
	_git("commit", "-q", "-m", f"write {rel}", root=root)


class _Gate:
	# The real gate takes minutes. A test sets its verdict, and `during`
	# stands for whatever another actor does while it runs.
	def __init__(self) -> None:
		self.ok = True
		self.findings: list[dict] = []
		self.during: Callable[[], object] | None = None
		self.runs = 0

	def run(self) -> dict:
		self.runs += 1
		if self.during is not None:
			self.during()
		return {"ok": self.ok, "tier": "full", "checks": [], "findings": self.findings}


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
	def reached(**_: object) -> None:
		raise AssertionError("a test reached for the network")

	monkeypatch.setattr(github_forge_py_module, "_send", reached)
	# Git is left the one transport that stays on this `@Machine`.
	monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")


@pytest.fixture
def gate(monkeypatch: pytest.MonkeyPatch) -> _Gate:
	stand_in = _Gate()
	monkeypatch.setattr(make_a_landing_py_module.quality_gate_py_module, "run", stand_in.run)
	return stand_in


class _Install:
	# The real install rebuilds `.venv` and runs npm. A test sets what it writes,
	# each as a path in the `@Grove` and its text, and what it fails with.
	def __init__(self, *, gate: _Gate) -> None:
		self.gate = gate
		self.writes: dict[str, str] = {}
		self.fails: str | None = None
		self.runs: list[dict] = []

	def run_py_script(self, name: str, *, root: Path, args=(), python=None) -> dict:
		self.runs.append({"name": name, "root": root, "gate_runs": self.gate.runs})
		for rel, text in self.writes.items():
			path = root / rel
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_text(text, encoding="utf-8")
		if self.fails is not None:
			raise make_a_landing_py_module.create_a_grove_py_module.CreateAGroveError(
				f"{name} failed in {root}: {self.fails}"
			)
		return {"mode": "lock"}


@pytest.fixture(autouse=True)
def install(monkeypatch: pytest.MonkeyPatch, gate: _Gate) -> _Install:
	stand_in = _Install(gate=gate)
	monkeypatch.setattr(make_a_landing_py_module.create_a_grove_py_module, "run_py_script", stand_in.run_py_script)
	return stand_in


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	monkeypatch.setattr(make_a_landing_py_module.readme_py_module, "render", lambda: "root\n")
	root = tmp_path / "grove"
	root.mkdir()
	_git("init", "-q", "-b", "main", root=root)
	_commit(root, rel="README.md", text="root\n")
	_git("branch", "staging", root=root)
	_git("switch", "-q", "-c", "dev", root=root)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	return root


_NAME = "two-letters"
_TITLE = "Add two letters"
_SUMMARY = "Adds a and b.\n\nEach is one letter long."


def _land(
	*, name: str | None = _NAME, title: str | None = _TITLE, summary: str | None = _SUMMARY
) -> dict:
	return make_a_landing_py_module.make_a_landing(name=name, title=title, summary=summary)


def test_a_landing_from_the_dev_branch_is_a_merge_commit_on_the_staging_branch(grove: Path, gate: _Gate) -> None:
	_commit(grove, rel="a.txt", text="a")
	_commit(grove, rel="b.txt", text="b")
	staging_branch = _head(grove, ref="staging")
	dev_branch = _head(grove, ref="dev")
	result = _land()
	assert result["status"] == "landed"
	assert result["ok"] is True
	assert result["name"] == _NAME
	assert [c["subject"] for c in result["waiting"]] == ["write b.txt", "write a.txt"]
	landing = _head(grove, ref="staging")
	assert result["staging_branch"] == landing
	# Its parents are the `@Staging Branch` as it stood and the `@Staging Changeset`, in that order.
	assert _git("rev-list", "--parents", "-n", "1", landing, root=grove).split() == [landing, staging_branch, dev_branch]
	# Its files are those of the `@Staging Changeset` exactly.
	assert _head(grove, ref="staging^{tree}") == _head(grove, ref="dev^{tree}")
	assert _git("log", "-1", "--format=%B", landing, root=grove).strip() == f"{_TITLE}\n\n{_SUMMARY}"
	assert gate.runs == 1


def test_make_a_landing_checks_the_staging_branch_out_nowhere_and_leaves_the_folder_and_the_main_branch_alone(
	grove: Path, gate: _Gate
) -> None:
	_commit(grove, rel="a.txt", text="a")
	main_branch = _head(grove, ref="main")
	dev_branch = _head(grove)
	_land()
	assert _git("symbolic-ref", "--short", "HEAD", root=grove).strip() == "dev"
	assert _head(grove) == dev_branch
	assert _git("status", "--porcelain", root=grove) == ""
	assert _head(grove, ref="main") == main_branch


def test_a_folder_that_landed_has_nothing_waiting_until_it_commits_again(
	grove: Path, gate: _Gate
) -> None:
	_commit(grove, rel="a.txt", text="a")
	_land()
	again = _land()
	assert again["status"] == "nothing_waiting"
	# The `@Dev Branch` takes a new commit, and lacks the `@Landing`.
	_commit(grove, rel="b.txt", text="b")
	assert _land()["status"] == "behind"
	assert gate.runs == 1


def test_a_staging_changeset_from_the_dev_branch_with_no_name_is_not_landed(grove: Path, gate: _Gate) -> None:
	_commit(grove, rel="a.txt", text="a")
	staging_branch = _head(grove, ref="staging")
	result = _land(name=None)
	assert result["status"] == "unnamed"
	assert result["ok"] is False
	assert "has no name" in result["reason"]
	assert _land(summary="  ")["status"] == "unnamed"
	assert "has no title" in _land(title=None)["reason"]
	assert "73" in _land(title="t" * 73)["reason"]
	assert _head(grove, ref="staging") == staging_branch
	assert gate.runs == 0


@pytest.mark.parametrize("name", ["main", "staging", "dev", "two words", "ends.lock", "-dash"])
def test_a_name_git_takes_for_no_version_control_branch_or_that_of_the_main_the_staging_or_the_dev_branch_is_refused(
	grove: Path, gate: _Gate, name: str
) -> None:
	_commit(grove, rel="a.txt", text="a")
	result = _land(name=name)
	assert result["status"] == "unnamed"
	assert f"`{name}`" in result["reason"]
	assert gate.runs == 0


def test_a_new_file_withholds_the_landing(grove: Path, gate: _Gate) -> None:
	_commit(grove, rel="a.txt", text="a")
	staging_branch = _head(grove, ref="staging")
	(grove / "new.txt").write_text("nobody committed this", encoding="utf-8")
	result = _land()
	assert result["status"] == "refused"
	assert result["ok"] is False
	assert result["uncommitted"] == ["new.txt"]
	assert "new.txt" in result["reason"]
	assert "1 commit to land" in result["reason"]
	assert _head(grove, ref="staging") == staging_branch
	assert gate.runs == 0


def test_the_readme_has_to_be_in_the_commit_that_lands(grove: Path, gate: _Gate, monkeypatch) -> None:
	_commit(grove, rel="a", text="a")
	before = _git("rev-parse", "staging", root=grove)
	monkeypatch.setattr(make_a_landing_py_module.readme_py_module, "render", lambda: "# Bakery\n")
	result = _land()
	assert result["status"] == "readme_changed"
	assert result["uncommitted"] == ["README.md"]
	assert gate.runs == 0
	assert _git("rev-parse", "staging", root=grove) == before
	assert (grove / "README.md").read_text(encoding="utf-8") == "# Bakery\n"
	_commit(grove, rel="README.md", text="# Bakery\n")
	assert _land()["status"] == "landed"
	assert _git("show", "staging:README.md", root=grove).strip() == "# Bakery"


def test_invalid_spec_stops_before_the_gate(grove: Path, gate: _Gate, monkeypatch) -> None:
	def invalid() -> str:
		raise ValueError("Missing Promises")

	_commit(grove, rel="a", text="a")
	monkeypatch.setattr(make_a_landing_py_module.readme_py_module, "render", invalid)
	result = _land()
	assert result["status"] == "readme_failed"
	assert "Missing Promises" in result["reason"]
	assert gate.runs == 0
	assert (grove / "README.md").read_text(encoding="utf-8") == "root\n"


def test_the_install_runs_in_the_grove_before_the_gate(grove: Path, gate: _Gate, install: _Install) -> None:
	_commit(grove, rel="a.txt", text="a")
	assert _land()["status"] == "landed"
	assert install.runs == [{"name": "install_dependencies_py_script", "root": grove, "gate_runs": 0}]
	assert gate.runs == 1


def test_a_settled_grove_lands_with_the_install_changing_nothing(
	grove: Path, gate: _Gate, install: _Install
) -> None:
	_commit(grove, rel=".gitignore", text=".venv/\n")
	install.writes = {".gitignore": ".venv/\n"}
	result = _land()
	assert result["status"] == "landed"
	assert _git("status", "--porcelain", root=grove) == ""


def test_a_skipped_install_withholds_the_landing_and_leaves_each_file_it_wrote(
	grove: Path, gate: _Gate, install: _Install
) -> None:
	# A declaration was changed and committed, and no install followed it.
	_commit(grove, rel="App Dependency.mdai", text="## Npm Packages\n\n### vitest\n")
	_commit(grove, rel="package.json", text="{}\n")
	install.writes = {"package.json": '{"devDependencies": {"vitest": "*"}}\n', "package-lock.json": "{}\n"}
	staging_branch = _head(grove, ref="staging")
	result = _land()
	assert result["status"] == "install_changed"
	assert result["ok"] is False
	assert result["uncommitted"] == ["package-lock.json", "package.json"]
	assert "package-lock.json, package.json" in result["reason"]
	assert "`@Commit a Writeset`" in result["reason"]
	assert (grove / "package-lock.json").read_text(encoding="utf-8") == "{}\n"
	assert _head(grove, ref="staging") == staging_branch
	assert gate.runs == 0


def test_an_install_that_fails_withholds_the_landing_in_its_own_words(
	grove: Path, gate: _Gate, install: _Install
) -> None:
	_commit(grove, rel="a.txt", text="a")
	install.fails = "npm is not on PATH; install Node.js"
	staging_branch = _head(grove, ref="staging")
	result = _land()
	assert result["status"] == "install_failed"
	assert result["ok"] is False
	assert result["reason"].endswith("npm is not on PATH; install Node.js")
	assert _head(grove, ref="staging") == staging_branch
	assert gate.runs == 0


def test_a_landing_held_back_before_the_install_runs_no_install(
	grove: Path, gate: _Gate, install: _Install
) -> None:
	assert _land()["status"] == "nothing_waiting"
	_commit(grove, rel="a.txt", text="a")
	assert _land(name=None)["status"] == "unnamed"
	(grove / "new.txt").write_text("nobody committed this", encoding="utf-8")
	assert _land()["status"] == "refused"
	assert install.runs == []


def test_a_red_gate_holds_the_staging_branch_still(grove: Path, gate: _Gate) -> None:
	_commit(grove, rel="a.txt", text="a")
	staging_branch = _head(grove, ref="staging")
	gate.ok = False
	error = {
		"gate": "Mdai Gate",
		"check": "Mdai Linter",
		"path": "Shelf/Book.mdai",
		"message": "`@Shelf` names nothing",
		"code": "concept-reference-broken",
		"severity": "error",
		"start_line": 4,
		"end_line": 4,
	}
	gate.findings = [error, {**error, "code": "soft", "severity": "warning"}]
	result = _land()
	assert result["status"] == "red"
	assert result["findings"] == [error]
	assert _head(grove, ref="staging") == staging_branch


def test_a_commit_made_while_the_gate_runs_refuses_the_landing(
	grove: Path, gate: _Gate
) -> None:
	_commit(grove, rel="a.txt", text="a")
	staging_branch = _head(grove, ref="staging")
	gate.during = lambda: _commit(grove, rel="late.txt", text="late")
	result = _land()
	assert result["status"] == "changed"
	assert _head(grove, ref="staging") == staging_branch


def test_staging_moving_onto_part_of_the_reviewed_work_invalidates_a_local_landing(
	grove: Path, gate: _Gate
) -> None:
	_commit(grove, rel="first.txt", text="first")
	earlier = _head(grove)
	_commit(grove, rel="second.txt", text="second")
	gate.during = lambda: _git("update-ref", "refs/heads/staging", earlier, root=grove)

	assert _land()["status"] == "push_refused"
	assert _head(grove, ref="staging") == earlier


def test_an_edit_made_while_the_gate_runs_refuses_the_landing(
	grove: Path, gate: _Gate
) -> None:
	_commit(grove, rel="a.txt", text="a")
	staging_branch = _head(grove, ref="staging")
	gate.during = lambda: (grove / "a.txt").write_text("edited", encoding="utf-8")
	result = _land()
	assert result["status"] == "changed"
	assert result["uncommitted"] == ["a.txt"]
	assert _head(grove, ref="staging") == staging_branch


def test_a_folder_behind_the_staging_branch_is_told_to_run_bring_staging_in(grove: Path, gate: _Gate) -> None:
	_commit(grove, rel="a.txt", text="a")
	_git("branch", "-f", "staging", "HEAD", root=grove)
	side = grove.parent / "side"
	_git("worktree", "add", "-q", str(side), "staging", root=grove)
	_commit(side, rel="m.txt", text="m")
	_git("worktree", "remove", str(side), root=grove)
	_commit(grove, rel="b.txt", text="b")
	staging_branch = _head(grove, ref="staging")
	result = _land()
	assert result["status"] == "behind"
	assert "Run `@Bring Staging In`" in result["reason"]
	assert _head(grove, ref="staging") == staging_branch
	assert gate.runs == 0


def test_nothing_waiting_is_not_a_refusal(grove: Path, gate: _Gate) -> None:
	result = _land()
	assert result["status"] == "nothing_waiting"
	assert result["ok"] is True
	assert result["waiting"] == []
	assert gate.runs == 0


def test_the_staging_branch_open_in_a_folder_refuses_the_move(
	grove: Path, gate: _Gate, tmp_path: Path
) -> None:
	_commit(grove, rel="a.txt", text="a")
	_git("worktree", "add", "-q", str(tmp_path / "holds-staging"), "staging", root=grove)
	staging_branch = _head(grove, ref="staging")
	result = _land()
	assert result["status"] == "push_refused"
	assert _head(grove, ref="staging") == staging_branch


def test_a_work_grove_lands_and_the_primary_grove_stays_as_it_was(
	grove: Path, gate: _Gate, monkeypatch: pytest.MonkeyPatch
) -> None:
	(grove / "dirty.txt").write_text("the `@Grove`'s own edit", encoding="utf-8")
	grove_head = _head(grove)
	work_grove = grove.parent / "alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	_commit(work_grove, rel="w.txt", text="w")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)

	staging_branch = _head(grove, ref="staging")
	result = _land(name=None)
	assert result["status"] == "landed"
	assert result["version_control_branch"] == "work/alpha"
	# The `@Staging Changeset` of a `@Work Grove` is named by the `@Work Grove - Branch`.
	assert result["name"] == "work/alpha"
	landing = _head(grove, ref="staging")
	assert _git("rev-list", "--parents", "-n", "1", landing, root=grove).split() == [
		landing, staging_branch, _head(work_grove)
	]
	assert _git("log", "-1", "--format=%s", landing, root=grove).strip() == _TITLE
	assert _head(grove) == grove_head
	assert _git("status", "--porcelain", root=grove) == "?? dirty.txt\n"


def test_a_work_grove_takes_no_other_name_than_its_work_grove_branch(
	grove: Path, gate: _Gate, monkeypatch: pytest.MonkeyPatch
) -> None:
	work_grove = grove.parent / "alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	_commit(work_grove, rel="w.txt", text="w")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)
	result = _land(name="another-name")
	assert result["status"] == "unnamed"
	assert "`work/alpha`" in result["reason"]
	assert _land(name=None, summary=None)["status"] == "unnamed"
	assert gate.runs == 0


def test_a_trial_makes_no_landing(grove: Path, gate: _Gate, monkeypatch: pytest.MonkeyPatch) -> None:
	_commit(grove, rel="direct.txt", text="direct")
	staging_branch = _head(grove, ref="staging")
	trial = grove.parent / "alpha"
	_git("worktree", "add", "-q", "-b", "trial/alpha", str(trial), "dev", root=grove)
	_commit(trial, rel="tried.txt", text="tried")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", trial)

	result = _land()
	assert result["status"] == "refused"
	assert "a trial makes no `@Landing`" in result["reason"]
	assert result["ok"] is False
	assert result["version_control_branch"] == "trial/alpha"
	assert gate.runs == 0
	assert _head(grove, ref="staging") == staging_branch


# ---------------------------------------------------------------------------
# A `@Grove` with a remote
# ---------------------------------------------------------------------------

# The `origin` of the `@Grove` is an address on GitHub, which git is told to find in a
# bare `@Version Control Repository` on this `@Machine`. GitHub's API is a stand-in that keeps each
# pull request and its runs, and merges in that bare `@Version Control Repository`, so
# `@Make a Landing` runs whole and reaches nothing.


def test_a_green_remote_quality_gate_lands_on_the_remote_and_the_local_staging_branch_follows(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	_commit(remote_grove, rel="b.txt", text="b")
	staging_branch = _head(remote_grove, ref="staging")
	dev_branch = _head(remote_grove)
	result = _land()
	assert result["status"] == "landed"
	assert result["ok"] is True
	assert result["name"] == _NAME
	assert result["staging_pull_request"] == "https://github.com/t/grove/pull/1"
	assert result["fetched"] is True
	assert result["reopened"] is False
	landing = _head(github.bare, ref="staging")
	assert result["staging_branch"] == landing
	# The `@Landing` on the `@Remote Repository` has the `@Staging Branch` as it stood and the
	# `@Staging Changeset` as parents.
	assert _git("rev-list", "--parents", "-n", "1", landing, root=github.bare).split() == [
		landing, staging_branch, dev_branch
	]
	assert _git("log", "-1", "--format=%B", landing, root=github.bare).strip() == f"{_TITLE} (#1)\n\n{_SUMMARY}"
	# The `@Staging Branch` on this `@Machine` followed by a fetch, and the `@Grove` stayed as it was.
	assert _head(remote_grove, ref="staging") == landing
	assert _git("symbolic-ref", "--short", "HEAD", root=remote_grove).strip() == "dev"
	assert _head(remote_grove) == dev_branch
	assert _git("status", "--porcelain", root=remote_grove) == ""
	# The `@Staging Pull Request` carries the title and the summary, and leaves its commits to GitHub.
	(pull_request,) = github.pull_requests
	assert (pull_request["title"], pull_request["base"], pull_request["head"]) == (_TITLE, "staging", _NAME)
	assert pull_request["body"] == _SUMMARY
	# The merge named the commit the `@Staging Changeset` was expected to hold.
	assert github.merges == [
		{"commit_title": f"{_TITLE} (#1)", "commit_message": _SUMMARY, "sha": dev_branch, "merge_method": "merge"}
	]
	assert gate.runs == 1


def test_a_remote_landing_makes_no_merge_commit_on_the_machine(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	staging_branch = _head(remote_grove, ref="staging")
	github.conclusion = "failure"
	_land()
	assert _head(remote_grove, ref="staging") == staging_branch
	assert _head(github.bare, ref="staging") == staging_branch


def test_a_red_remote_quality_gate_stops_make_a_landing_and_names_each_failed_step(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	staging_branch = _head(remote_grove, ref="staging")
	github.conclusion = "failure"
	result = _land()
	assert result["status"] == "remote_quality_gate_red"
	assert result["ok"] is False
	assert result["conclusion"] == "failure"
	assert result["failed_steps"] == [
		{"job": "gate", "step": "Quality Gate", "lines": ["file-title-mismatch in Broken.mdai"]}
	]
	assert "gate, Quality Gate" in result["reason"]
	assert result["run"] == "https://github.com/t/grove/actions/runs/1"
	assert result["staging_pull_request"] == "https://github.com/t/grove/pull/1"
	assert github.merges == []
	assert _head(github.bare, ref="staging") == staging_branch
	# The `@Staging Changeset` stays pushed and its `@Staging Pull Request` open, for the fix to land on.
	assert github.pull_requests[0]["state"] == "open"
	assert _head(github.bare, ref=f"refs/heads/{_NAME}") == _head(remote_grove)


def test_a_fix_lands_on_the_staging_pull_request_the_red_run_left_open(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	github.conclusion = "failure"
	assert _land()["status"] == "remote_quality_gate_red"
	_commit(remote_grove, rel="a.txt", text="fixed")
	github.conclusion = "success"
	result = _land()
	assert result["status"] == "landed"
	assert result["staging_pull_request"] == "https://github.com/t/grove/pull/1"
	assert len(github.pull_requests) == 1


def test_a_remote_quality_gate_that_has_not_started_is_started_by_reopening_once(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	github.starts_on = "reopen"
	result = _land()
	assert result["status"] == "landed"
	assert result["reopened"] is True
	assert github.pull_requests[0]["reopened"] == 1


def test_a_remote_quality_gate_that_never_starts_is_reported_and_nothing_lands(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	staging_branch = _head(remote_grove, ref="staging")
	github.starts_on = "never"
	result = _land()
	assert result["status"] == "refused"
	assert result["reopened"] is True
	assert "closed and reopened once" in result["reason"]
	assert github.pull_requests[0]["reopened"] == 1
	assert github.merges == []
	assert _head(github.bare, ref="staging") == staging_branch


def test_a_remote_quality_gate_still_running_when_the_wait_ends_is_reported_and_nothing_lands(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	github.conclusion = None
	result = _land()
	assert result["status"] == "remote_quality_gate_running"
	assert github.clock == 15 * 60
	assert github.merges == []


def test_a_staging_branch_another_machine_moved_sends_the_folder_to_bring_staging_in(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	github.land_elsewhere()
	result = _land()
	assert result["status"] == "behind"
	assert result["ok"] is False
	assert "Run `@Bring Staging In`" in result["reason"]
	# Seen before a `@Staging Pull Request` is opened.
	assert github.pull_requests == []
	assert github.merges == []


def test_a_staging_branch_that_moves_while_the_remote_quality_gate_runs_is_not_landed_on(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	github.during_remote_quality_gate = github.land_elsewhere
	result = _land()
	assert result["status"] == "behind"
	assert result["staging_pull_request"] == "https://github.com/t/grove/pull/1"
	assert github.merges == []
	assert _git("log", "-1", "--format=%s", "staging", root=github.bare).strip() == "landed elsewhere"


# The repository has a remote but cannot report it. A local landing would go to the wrong place.
def test_a_failed_remote_lookup_cannot_land_locally(
	remote_grove: Path, github: _GitHub, gate: _Gate, monkeypatch: pytest.MonkeyPatch
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	before = _head(remote_grove, ref="staging")

	def unreadable() -> bool:
		raise RuntimeError("cannot read remotes")

	monkeypatch.setattr(make_a_landing_py_module.version_control_remote_py_module, "has_remote", unreadable)
	result = _land()
	assert result["status"] == "refused"
	assert "cannot read remotes" in result["reason"]
	assert _head(remote_grove, ref="staging") == _head(github.bare, ref="staging") == before
	assert not github.asked and not gate.runs


def test_a_grove_with_a_remote_and_no_token_stops_before_anything_is_pushed(
	remote_grove: Path, gate: _Gate, github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	_gh_answering(remote_grove.parent, monkeypatch=monkeypatch, token=None)
	result = _land()
	assert result["status"] == "refused"
	assert result["ok"] is False
	assert "gh auth login --scopes workflow" in result["reason"]
	assert "Nothing was pushed" in result["reason"]
	assert _git("branch", "--list", _NAME, root=github.bare) == ""
	assert github.asked == []
	assert gate.runs == 0


def test_an_install_that_fails_on_a_grove_with_a_remote_pushes_nothing(
	remote_grove: Path, gate: _Gate, github: _GitHub, install: _Install
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	install.fails = "pip could not reach the index"
	result = _land()
	assert result["status"] == "install_failed"
	assert _git("branch", "--list", _NAME, root=github.bare) == ""
	assert github.asked == []
	assert gate.runs == 0


def test_a_remote_on_another_host_stops_before_anything_is_pushed(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	_git("remote", "set-url", "origin", "https://gitlab.com/t/grove.git", root=remote_grove)
	result = _land()
	assert result["status"] == "refused"
	assert "takes no `@Staging Pull Request` from here" in result["reason"]
	assert github.asked == []
	assert gate.runs == 0


def test_a_merge_github_refuses_leaves_the_staging_branch_where_it_was(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	staging_branch = _head(remote_grove, ref="staging")
	github.before_merge = lambda: github.add_to_staging_changeset(_NAME)
	result = _land()
	assert result["status"] == "refused"
	assert result["ok"] is False
	assert "Head branch was modified" in result["reason"]
	assert _head(github.bare, ref="staging") == staging_branch
	assert _head(remote_grove, ref="staging") == staging_branch


def test_a_push_the_remote_refuses_opens_no_staging_pull_request(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	github.refuse_pushes()
	result = _land()
	assert result["status"] == "not_pushed"
	assert "no room" in result["reason"]
	assert github.asked == []


def test_a_call_github_refuses_stops_make_a_landing_with_what_github_said(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	staging_branch = _head(remote_grove, ref="staging")
	github.refuse_opening = True
	result = _land()
	assert result["status"] == "refused"
	assert "GitHub answered 422: Validation Failed" in result["reason"]
	assert _head(github.bare, ref="staging") == staging_branch


def test_an_answer_in_a_shape_not_expected_stops_make_a_landing(
	remote_grove: Path, gate: _Gate, github: _GitHub
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	github.runs_shape = {"runs": []}
	result = _land()
	assert result["status"] == "refused"
	assert "a shape that is not known here" in result["reason"]
	assert github.merges == []


def test_a_local_staging_branch_that_cannot_follow_does_not_take_the_landing_back(
	remote_grove: Path, gate: _Gate, github: _GitHub, tmp_path: Path
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	staging_branch = _head(remote_grove, ref="staging")
	# Git moves no `@Version Control Branch` that a folder has open.
	_git("worktree", "add", "-q", str(tmp_path / "holds-staging"), "staging", root=remote_grove)
	result = _land()
	assert result["status"] == "landed"
	assert result["ok"] is True
	assert result["fetched"] is False
	assert "did not follow" in result["fetch_error"]
	assert result["staging_branch"] == _head(github.bare, ref="staging")
	assert _head(remote_grove, ref="staging") == staging_branch


def test_a_work_grove_lands_on_the_remote_under_its_work_grove_branch(
	remote_grove: Path, gate: _Gate, github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
	work_grove = remote_grove.parent / "alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=remote_grove)
	_commit(work_grove, rel="w.txt", text="w")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)
	result = _land(name=None)
	assert result["status"] == "landed"
	assert result["name"] == "work/alpha"
	assert github.pull_requests[0]["head"] == "work/alpha"
	landing = _head(github.bare, ref="staging")
	assert _git("log", "-1", "--format=%s", landing, root=github.bare).strip() == f"{_TITLE} (#1)"
	assert _head(remote_grove, ref="staging") == landing


@pytest.mark.parametrize("ending", ["green", "red", "refused_call", "refused_push", "no_run"])
def test_the_token_appears_in_nothing_the_py_script_prints(
	remote_grove: Path,
	gate: _Gate,
	github: _GitHub,
	capsys: pytest.CaptureFixture[str],
	ending: str,
) -> None:
	_commit(remote_grove, rel="a.txt", text="a")
	# GitHub and git each repeat the sign-in they were sent, wherever they can.
	github.repeats_the_sign_in = True
	if ending == "red":
		github.conclusion = "failure"
	if ending == "refused_call":
		github.refuse_opening = True
	if ending == "refused_push":
		github.refuse_pushes()
	if ending == "no_run":
		github.starts_on = "never"
	code = make_a_landing_py_script.main(["--name", _NAME, "--title", _TITLE, "--summary", _SUMMARY])
	printed = capsys.readouterr()
	status = json.loads(printed.out)["status"]
	assert (code, status) == {
		"green": (0, "landed"),
		"red": (1, "remote_quality_gate_red"),
		"refused_call": (1, "refused"),
		"refused_push": (1, "not_pushed"),
		"no_run": (1, "refused"),
	}[ending]
	for text in (printed.out, printed.err):
		assert _TOKEN not in text
		assert _BASIC not in text
	# The stand-in did repeat it, so the scrub is what kept it out.
	assert github.repeated or ending in ("green", "no_run")


_TOKEN = "github_pat_STANDIN0123456789"
_BASIC = base64.b64encode(f"x-access-token:{_TOKEN}".encode()).decode()
_API = "https://api.github.com/repos/t/grove"
_LOG_ADDRESS = "https://logs.example.invalid/job/1"


@pytest.fixture(autouse=True)
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_gh_answering(tmp_path, monkeypatch=monkeypatch, token=_TOKEN)


def _gh_answering(folder: Path, *, monkeypatch: pytest.MonkeyPatch, token: str | None) -> None:
	# A `gh` of one line, ahead of the rest of PATH: logged in where it has a token
	# to give, and logged out where `token` is None.
	machine = folder / "machine"
	machine.mkdir(exist_ok=True)
	gh = machine / "gh"
	gh.write_text("#!/bin/sh\n" + ("exit 1\n" if token is None else f"printf '%s\\n' '{token}'\n"), encoding="utf-8")
	gh.chmod(0o755)
	if not os.environ.get("PATH", "").startswith(f"{machine}{os.pathsep}"):
		monkeypatch.setenv("PATH", f"{machine}{os.pathsep}{os.environ.get('PATH', '')}")


@pytest.fixture
def remote_grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	monkeypatch.setattr(make_a_landing_py_module.readme_py_module, "render", lambda: "root\n")
	root = tmp_path / "grove"
	root.mkdir()
	_git("init", "-q", "-b", "main", root=root)
	_commit(root, rel=".gitignore", text=".env\n")
	_commit(root, rel="README.md", text="root\n")
	_git("branch", "staging", root=root)
	_git("switch", "-q", "-c", "dev", root=root)
	_git("clone", "-q", "--bare", str(root), str(tmp_path / "remote.git"), root=root)
	_git("remote", "add", "origin", "https://github.com/t/grove.git", root=root)
	_git(
		"config", f"url.{tmp_path / 'remote'}.insteadOf", "https://github.com/t/grove", root=root
	)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	return root


@pytest.fixture
def github(remote_grove: Path, monkeypatch: pytest.MonkeyPatch) -> _GitHub:
	stand_in = _GitHub(remote_grove.parent / "remote.git")
	monkeypatch.setattr(github_forge_py_module, "_send", stand_in.send)
	monkeypatch.setattr(remote_repository_py_module, "_sleep", stand_in.sleep)
	monkeypatch.setattr(remote_repository_py_module, "_now", lambda: stand_in.clock)
	return stand_in


class _GitHub:
	# GitHub as `@Make a Landing` meets it: each pull request, the runs of the `@Remote Quality Gate` with
	# their jobs and log, a comparison, and a merge. Its `@Version Control Repository` is the bare
	# one the `@Grove` pushes to, so what it merges is what was pushed.
	def __init__(self, bare: Path) -> None:
		self.bare = bare
		self.clock = 0
		self.asked: list[dict] = []
		self.pull_requests: list[dict] = []
		self.runs: list[dict] = []
		self.merges: list[dict] = []
		# How the `@Remote Quality Gate` goes: what starts its run, how many times it reads
		# as running, and how it ends. `None` is a run that never ends.
		self.starts_on = "open"
		self.running_for = 2
		self.conclusion: str | None = "success"
		self.during_remote_quality_gate: Callable[[], object] | None = None
		self.before_merge: Callable[[], object] | None = None
		self.refuse_opening = False
		self.runs_shape: object = None
		self.repeats_the_sign_in = False
		self.repeated = False

	def sleep(self, seconds: int) -> None:
		self.clock += seconds

	def land_elsewhere(self) -> None:
		# A `@Landing` from another `@Machine`: the `@Staging Branch` gains a commit the `@Staging Changeset` lacks.
		landed = _git(
			"commit-tree", "staging^{tree}", "-p", "staging", "-m", "landed elsewhere",
			root=self.bare,
		).strip()
		_git("update-ref", "refs/heads/staging", landed, root=self.bare)

	def add_to_staging_changeset(self, name: str) -> None:
		ref = f"refs/heads/{name}"
		added = _git(
			"commit-tree", f"{ref}^{{tree}}", "-p", ref, "-m", "pushed meanwhile", root=self.bare
		).strip()
		_git("update-ref", ref, added, root=self.bare)

	def refuse_pushes(self) -> None:
		hook = self.bare / "hooks" / "pre-receive"
		hook.parent.mkdir(exist_ok=True)
		hook.write_text(
			'#!/bin/sh\necho "no room, $GIT_CONFIG_VALUE_0" >&2\nexit 1\n', encoding="utf-8"
		)
		hook.chmod(0o755)
		self.repeated = True

	def send(
		self, *, method: str, url: str, headers: dict[str, str], body: bytes | None, limit: int
	) -> github_forge_py_module._Answer:
		self.asked.append({"method": method, "url": url})
		if url == _LOG_ADDRESS:
			# The log's own address refuses a request that carries a sign-in.
			if "Authorization" in headers:
				return self._answer(status=403, body={"message": "refused"})
			said = f", sent by {_TOKEN}" if self.repeats_the_sign_in else ""
			self.repeated = self.repeated or self.repeats_the_sign_in
			log = f"2026-11-24T18:00:21.0000000Z file-title-mismatch in Broken.mdai{said}"
			return github_forge_py_module._Answer(status=200, headers={}, body=log.encode("utf-8"))
		assert url.startswith(_API), url
		assert headers["Authorization"] == f"Bearer {_TOKEN}"
		path, _, query = url.removeprefix(_API).partition("?")
		asked = dict(urllib.parse.parse_qsl(query))
		sent = json.loads(body) if body else {}
		parts = path.strip("/").split("/")
		if parts[0] == "compare":
			return self._compare(parts[1])
		if parts == ["pulls"] and method == "GET":
			name = asked["head"].partition(":")[2]
			return self._answer(status=200, body=[
				self._shown(pull_request)
				for pull_request in self.pull_requests
				if pull_request["state"] == "open" and pull_request["head"] == name
			])
		if parts == ["pulls"] and method == "POST":
			return self._open(sent, authorization=headers["Authorization"])
		if parts[0] == "pulls" and len(parts) == 2 and method == "PATCH":
			return self._patch(self._pull_request(parts[1]), sent=sent)
		if parts[0] == "pulls" and parts[2:] == ["merge"] and method == "PUT":
			return self._merge(self._pull_request(parts[1]), sent=sent)
		if parts == ["actions", "runs"]:
			return self._list_runs(asked["head_sha"])
		if parts[:2] == ["actions", "runs"] and parts[3:] == ["jobs"]:
			return self._answer(status=200, body={"jobs": [self._job()]})
		if parts[:2] == ["actions", "jobs"] and parts[3:] == ["logs"]:
			return github_forge_py_module._Answer(
				status=302, headers={"location": _LOG_ADDRESS}, body=b""
			)
		raise AssertionError(f"the stand-in knows no {method} {path}")

	def _answer(self, *, status: int, body: object) -> github_forge_py_module._Answer:
		return github_forge_py_module._Answer(
			status=status, headers={}, body=json.dumps(body).encode("utf-8")
		)

	def _pull_request(self, number: str) -> dict:
		return next(pull_request for pull_request in self.pull_requests if pull_request["number"] == int(number))

	def _compare(self, basehead: str) -> github_forge_py_module._Answer:
		base, _, head = basehead.partition("...")
		behind = _git("rev-list", "--count", f"{head}..{base}", root=self.bare).strip()
		ahead = _git("rev-list", "--count", f"{base}..{head}", root=self.bare).strip()
		return self._answer(status=200, body={"behind_by": int(behind), "ahead_by": int(ahead)})

	def _open(self, sent: dict, *, authorization: str) -> github_forge_py_module._Answer:
		if self.refuse_opening:
			said = f" for {authorization}" if self.repeats_the_sign_in else ""
			self.repeated = self.repeated or self.repeats_the_sign_in
			return self._answer(
				status=422, body={"message": "Validation Failed", "errors": [{"message": f"No commits{said}"}]}
			)
		number = len(self.pull_requests) + 1
		pull_request = {
			"number": number,
			"html_url": f"https://github.com/t/grove/pull/{number}",
			"state": "open",
			"title": sent["title"],
			"body": sent["body"],
			"base": sent["base"],
			"head": sent["head"],
			"reopened": 0,
		}
		self.pull_requests.append(pull_request)
		if self.starts_on == "open":
			self._start_run(pull_request)
		return self._answer(status=201, body=self._shown(pull_request))

	def _shown(self, pull_request: dict) -> dict:
		return {**pull_request, "head": {"ref": pull_request["head"]}, "base": {"ref": pull_request["base"]}}

	def _patch(self, pull_request: dict, *, sent: dict) -> github_forge_py_module._Answer:
		if sent.get("state") == "open" and pull_request["state"] == "closed":
			pull_request["reopened"] += 1
			if self.starts_on in ("open", "reopen"):
				self._start_run(pull_request)
		pull_request.update(sent)
		return self._answer(status=200, body=self._shown(pull_request))

	def _start_run(self, pull_request: dict) -> None:
		number = len(self.runs) + 1
		self.runs.append({
			"id": number,
			"head_sha": _head(self.bare, ref=f"refs/heads/{pull_request['head']}"),
			"asked": 0,
			"html_url": f"https://github.com/t/grove/actions/runs/{number}",
		})

	def _list_runs(self, head: str) -> github_forge_py_module._Answer:
		if self.runs_shape is not None:
			return self._answer(status=200, body=self.runs_shape)
		# While a `@Staging Pull Request` is open, a push to the `@Staging Changeset - Branch` starts a run for the new commit.
		for pull_request in self.pull_requests:
			pushed = pull_request["state"] == "open" and self.starts_on == "open"
			if pushed and _head(self.bare, ref=f"refs/heads/{pull_request['head']}") == head:
				if not any(run["head_sha"] == head for run in self.runs):
					self._start_run(pull_request)
		listed = []
		for run in self.runs:
			if run["head_sha"] != head:
				continue
			run["asked"] += 1
			if run["asked"] == 1 and self.during_remote_quality_gate is not None:
				self.during_remote_quality_gate()
			done = self.conclusion is not None and run["asked"] > self.running_for
			listed.append({
				"id": run["id"],
				"head_sha": run["head_sha"],
				"html_url": run["html_url"],
				"path": ".github/workflows/quality-gate.yml",
				"status": "completed" if done else "in_progress",
				"conclusion": self.conclusion if done else None,
			})
		return self._answer(status=200, body={"workflow_runs": listed})

	def _job(self) -> dict:
		return {
			"id": 1,
			"name": "gate",
			"conclusion": "failure",
			"steps": [
				{"name": "Install", "conclusion": "success"},
				{"name": "Quality Gate", "conclusion": "failure"},
			],
		}

	def _merge(self, pull_request: dict, *, sent: dict) -> github_forge_py_module._Answer:
		if self.before_merge is not None:
			self.before_merge()
		ref = f"refs/heads/{pull_request['head']}"
		if sent["sha"] != _head(self.bare, ref=ref):
			return self._answer(
				status=409, body={"message": "Head branch was modified. Review and try the merge again."}
			)
		self.merges.append(sent)
		tree = _git("merge-tree", "--write-tree", "staging", ref, root=self.bare).strip()
		merge = _git(
			"commit-tree", tree, "-p", "staging", "-p", ref,
			"-m", sent["commit_title"], "-m", sent["commit_message"],
			root=self.bare,
		).strip()
		_git("update-ref", "refs/heads/staging", merge, root=self.bare)
		# The `@Remote Repository` is set to delete the `@Staging Changeset - Branch` once it is merged.
		_git("update-ref", "-d", ref, root=self.bare)
		pull_request["state"] = "closed"
		return self._answer(status=200, body={"sha": merge, "merged": True, "message": "Pull Request successfully merged"})
