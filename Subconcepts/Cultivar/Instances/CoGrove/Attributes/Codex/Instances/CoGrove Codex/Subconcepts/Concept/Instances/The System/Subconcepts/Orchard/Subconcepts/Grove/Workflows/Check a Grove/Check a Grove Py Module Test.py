import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap
import heading_hook_py_module
import orchard_py_module

import dependency_py_module
import check_a_grove_py_module
import py_py_module
import version_control_py_module


pytestmark = pytest.mark.usefixtures("dependency_sections")


def _git(*args: str, root: Path) -> None:
	subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	)


def _statuses(report: dict) -> dict[str, str]:
	return {item["name"]: item["status"] for item in report["checks"]}


def test_git_identity_fails_on_either_key_unset(tmp_path: Path, monkeypatch) -> None:
	# The identity of the `@Machine` itself is kept out of the test.
	for scope in ("GLOBAL", "SYSTEM"):
		monkeypatch.setenv(f"GIT_CONFIG_{scope}", str(tmp_path / "absent"))
	_git("init", "-q", root=tmp_path)
	result = check_a_grove_py_module._check_commit_identity(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert "user.name and user.email unset" in result["detail"]
	_git("config", "user.name", "t", root=tmp_path)
	result = check_a_grove_py_module._check_commit_identity(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert "user.email unset" in result["detail"]
	_git("config", "user.email", "t@t", root=tmp_path)
	assert check_a_grove_py_module._check_commit_identity(tmp_path)["status"] == check_a_grove_py_module._OK


def test_git_needs_a_repository_and_a_head(tmp_path: Path) -> None:
	assert check_a_grove_py_module._check_repository(tmp_path)["status"] == check_a_grove_py_module._FAIL
	_git("init", "-q", "--initial-branch=main", root=tmp_path)
	assert "no commit" in check_a_grove_py_module._check_repository(tmp_path)["detail"]
	_commit(tmp_path)
	_git("branch", "staging", root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=tmp_path)
	result = check_a_grove_py_module._check_repository(tmp_path)
	assert result["status"] == check_a_grove_py_module._OK
	assert result["detail"].endswith(" on dev")


def _commit(root: Path) -> None:
	(root / "file").write_text("", encoding="utf-8")
	_git("add", "file", root=root)
	_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "root", root=root)


# A `@Work Grove` whose `@Grove - Primary` was moved has a repository it cannot reach,
# and planting another `@Grove` would not bring it back.
def test_git_says_why_a_repository_cannot_be_read(tmp_path: Path) -> None:
	grove = tmp_path / "Grove"
	grove.mkdir()
	_git("init", "-q", "--initial-branch=staging", root=grove)
	_commit(grove)
	work_grove = tmp_path / "alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), root=grove)
	grove.rename(tmp_path / "Renamed")
	# Git can name either the missing folder or the file that points to it.
	with pytest.raises(subprocess.CalledProcessError) as failure:
		_git("rev-parse", "--show-toplevel", root=work_grove)
	reason = " ".join(failure.value.stderr.split())
	assert reason
	result = check_a_grove_py_module._check_repository(work_grove)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert reason in result["detail"]
	assert "planted by" not in result["detail"]
	assert "\n" not in result["detail"]


def test_git_warns_of_each_version_control_branch_a_primary_grove_lacks_and_of_one_off_the_dev_branch(tmp_path: Path) -> None:
	_git("init", "-q", "--initial-branch=master", root=tmp_path)
	_commit(tmp_path)
	result = check_a_grove_py_module._check_repository(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "no `@Main Branch`" in result["detail"]
	assert "git branch -m <first branch> main" in result["detail"]
	assert "no `@Staging Branch`" in result["detail"]
	assert "git branch staging main" in result["detail"]
	assert "`@Grove` is on master, not on the `@Dev Branch`" in result["detail"]
	assert "git switch -c dev staging" in result["detail"]
	_git("branch", "-m", "master", "main", root=tmp_path)
	result = check_a_grove_py_module._check_repository(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "no `@Main Branch`" not in result["detail"]
	assert "no `@Staging Branch`" in result["detail"]
	assert "`@Grove` is on main, not on the `@Dev Branch`" in result["detail"]
	_git("branch", "staging", root=tmp_path)
	_git("branch", "dev", root=tmp_path)
	result = check_a_grove_py_module._check_repository(tmp_path)
	assert "no `@Staging Branch`" not in result["detail"]
	assert "(git switch dev)" in result["detail"]
	_git("switch", "-q", "--detach", root=tmp_path)
	assert "`@Grove` is on no `@Version Control Branch`" in check_a_grove_py_module._check_repository(tmp_path)["detail"]


def test_git_gives_a_clone_the_fetch_that_makes_each_version_control_branch_it_lacks(tmp_path: Path) -> None:
	remote = tmp_path / "remote"
	remote.mkdir()
	_git("init", "-q", "--initial-branch=main", root=remote)
	_commit(remote)
	_git("branch", "staging", root=remote)
	clone = tmp_path / "clone"
	_git("clone", "-q", "-b", "staging", str(remote), str(clone), root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=clone)
	result = check_a_grove_py_module._check_repository(clone)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "no `@Main Branch`" in result["detail"]
	assert "(git fetch origin main:main)" in result["detail"]
	assert "no `@Staging Branch`" not in result["detail"]
	_git("fetch", "-q", "origin", "main:main", root=clone)
	assert check_a_grove_py_module._check_repository(clone)["status"] == check_a_grove_py_module._OK
	# A clone onto the `@Main Branch` lacks the `@Staging Branch`, and is told the same way.
	other = tmp_path / "other"
	_git("clone", "-q", str(remote), str(other), root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=other)
	assert "(git fetch origin staging:staging)" in check_a_grove_py_module._check_repository(other)["detail"]


def test_git_passes_a_heirloom_on_the_main_branch_or_the_staging_branch_and_never_on_the_dev_branch(tmp_path: Path) -> None:
	heirloom = orchard_py_module.heirloom_folder(tmp_path / "Orchard")
	planted = orchard_py_module.groves_folder(tmp_path / "Orchard") / "Sandbox"
	for folder in (heirloom, planted):
		folder.mkdir(parents=True)
		_git("init", "-q", "--initial-branch=main", root=folder)
		_commit(folder)
	# An `@Heirloom` left as cloned has the `@Heirloom - Channel`, and needs no other `@Version Control Branch`.
	result = check_a_grove_py_module._check_repository(heirloom)
	assert result["status"] == check_a_grove_py_module._OK
	assert result["detail"].endswith(" on main")
	assert "`@Grove` is on main, not on the `@Dev Branch`" in check_a_grove_py_module._check_repository(planted)["detail"]
	_git("switch", "-q", "-c", "staging", root=heirloom)
	result = check_a_grove_py_module._check_repository(heirloom)
	assert result["status"] == check_a_grove_py_module._OK
	assert result["detail"].endswith(" on staging")
	_git("switch", "-q", "-c", "dev", root=heirloom)
	result = check_a_grove_py_module._check_repository(heirloom)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "`@Heirloom` is on dev, not on the `@Main Branch` or the `@Staging Branch`" in result["detail"]
	_git("switch", "-q", "--detach", root=heirloom)
	assert "`@Heirloom` is on no `@Version Control Branch`" in check_a_grove_py_module._check_repository(heirloom)["detail"]


def test_git_holds_a_work_grove_to_the_staging_branch_alone(tmp_path: Path) -> None:
	grove = tmp_path / "Grove"
	grove.mkdir()
	_git("init", "-q", "--initial-branch=main", root=grove)
	_commit(grove)
	_git("branch", "staging", root=grove)
	_git("switch", "-q", "-c", "dev", root=grove)
	work_grove = grove / ".worktrees/alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	result = check_a_grove_py_module._check_repository(work_grove)
	assert result["status"] == check_a_grove_py_module._OK
	assert result["detail"].endswith(" on work/alpha")
	# Neither the `@Main Branch` nor the `@Dev Branch` is asked of it.
	_git("branch", "-m", "main", "trunk", root=grove)
	assert check_a_grove_py_module._check_repository(work_grove)["status"] == check_a_grove_py_module._OK
	_git("branch", "-m", "staging", "book", root=grove)
	result = check_a_grove_py_module._check_repository(work_grove)
	assert result["status"] == check_a_grove_py_module._WARN
	assert result["detail"].startswith("no `@Staging Branch`")
	assert "no `@Main Branch`" not in result["detail"]
	assert "not on the `@Dev Branch`" not in result["detail"]


def test_report_guards_every_check(test_grove: Path, monkeypatch) -> None:
	def boom(root):
		raise RuntimeError("broken virtual environment")

	monkeypatch.setattr(py_py_module, "_check_venv", boom)
	report = check_a_grove_py_module.check(environ={})
	statuses = _statuses(report)
	assert report["ok"] is False
	assert statuses["venv"] == check_a_grove_py_module._FAIL
	assert "broken virtual environment" in next(
		item["detail"] for item in report["checks"] if item["name"] == "venv"
	)
	assert statuses["git"] != check_a_grove_py_module._FAIL
	json.dumps(report)


def test_the_grove_still_checks_itself_without_participants(monkeypatch) -> None:
	collect = heading_hook_py_module.collect
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [] if "Checks Its Requirements" in hook or "Manages Dependencies" in hook else collect(hook))
	report = check_a_grove_py_module.check(environ={})
	statuses = _statuses(report)
	assert set(statuses) == {"git", "git identity", "dependency declarations"}
	assert statuses["dependency declarations"] == "fail"
	assert statuses["git"] != "fail"


def test_collection_failure_names_the_gap_and_keeps_the_builtin_results(monkeypatch) -> None:
	def unavailable(hook):
		raise RuntimeError("git ls-files failed")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	report = check_a_grove_py_module.check(environ={})
	assert report["ok"] is False
	assert "dependency requirements" in _statuses(report)
	assert "git" in _statuses(report)
	assert _statuses(report)["requirement checks"] == "fail"
	assert "git ls-files failed" in report["checks"][-1]["detail"]


def test_each_check_keeps_its_name_and_severity_even_when_it_cannot_run(monkeypatch) -> None:
	env = {"SESSION": "example"}
	sections = [
		{"concept": "Missing Tool", "answer": "### editor (warn on error)"},
		{"concept": "Broken Tool", "answer": "### service (warn on error)"},
		{"concept": "Working Tool", "answer": "### setup (fail on error)\n\nCheck setup."},
	]
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: sections if "Checks Its Requirements" in hook else [])
	monkeypatch.setitem(sys.modules, "missing_tool_py_module", None)

	def broken(*, root, environ):
		raise RuntimeError("unreadable")

	def working(*, root, environ):
		assert root == py_bootstrap.GROVE_FOLDER_ROOT and environ is env
		return "ok", "ready"

	monkeypatch.setitem(sys.modules, "broken_tool_py_module", SimpleNamespace(check_grove=broken))
	monkeypatch.setitem(sys.modules, "working_tool_py_module", SimpleNamespace(check_grove=working))
	# Isolate the report verdict from the state of this machine.
	monkeypatch.setattr(dependency_py_module, "declaration_problems", lambda: [])
	monkeypatch.setattr(check_a_grove_py_module, "_guard", lambda *, name, run: {"name": name, "status": "ok", "detail": ""})
	report = check_a_grove_py_module.check(environ=env)
	assert report["ok"] is True
	assert _statuses(report)["editor"] == _statuses(report)["service"] == "warn"
	assert "ModuleNotFoundError" in report["checks"][-3]["detail"]
	assert "unreadable" in report["checks"][-2]["detail"]
	assert report["checks"][-1] == {"name": "setup", "status": "ok", "detail": "ready"}


@pytest.mark.parametrize(("answer", "explanation"), [
	("missing heading", "Expected"),
	("### git (warn on error)", "Duplicate"),
	("### setup (fail on error)", "invalid status"),
])
def test_a_bad_contribution_cannot_replace_a_check_or_break_the_report(monkeypatch, answer, explanation) -> None:
	sections = [{"concept": "Example Tool", "answer": answer}]
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: sections if "Checks Its Requirements" in hook else [])
	module = SimpleNamespace(check_grove=lambda **kwargs: ("unknown", object()))
	monkeypatch.setitem(sys.modules, "example_tool_py_module", module)
	monkeypatch.setattr(dependency_py_module, "declaration_problems", lambda: [])
	monkeypatch.setattr(check_a_grove_py_module, "_guard", lambda *, name, run: {"name": name, "status": "ok", "detail": ""})
	report = check_a_grove_py_module.check(environ={})
	assert not report["ok"]
	assert _statuses(report)["git"] == "ok"
	assert report["checks"][-1]["status"] == "fail"
	assert report["checks"][-1]["name"] != "git"
	assert explanation in report["checks"][-1]["detail"]
	json.dumps(report)


# A broken launcher and an unavailable service leave the editor free to report.
def test_a_failed_check_does_not_hide_the_next_requirement(monkeypatch) -> None:
	calls = []

	def built_in(*, name, run):
		calls.append(name)
		return {"name": name, "status": "fail" if name == "git" else "ok", "detail": ""}

	def collect(hook):
		if "Manages Dependencies" in hook:
			return []
		calls.append("collect")
		return [
			{"concept": "Service", "answer": "### service (fail on error)"},
			{"concept": "Editor", "answer": "### editor (warn on error)"},
		]

	def editor(**kwargs):
		calls.append("editor")
		return "ok", "ready"

	monkeypatch.setattr(dependency_py_module, "declaration_problems", lambda: [])
	monkeypatch.setattr(check_a_grove_py_module, "_guard", built_in)
	monkeypatch.setattr(heading_hook_py_module, "collect", collect)
	monkeypatch.setitem(sys.modules, "service_py_module", None)
	monkeypatch.setitem(sys.modules, "editor_py_module", SimpleNamespace(check_grove=editor))
	report = check_a_grove_py_module.check(environ={})
	assert calls[-3:] == ["git identity", "collect", "editor"]
	assert not report["ok"]
	statuses = _statuses(report)
	assert statuses["git"] == statuses["service"] == "fail"
	assert statuses["editor"] == "ok"


def test_the_first_read_stops_before_an_older_launcher_can_open_a_draft(test_grove: Path) -> None:
	launcher = test_grove / "pycli_launcher.py"
	launcher.write_text('exec(open("py_entry.py").read())\n', encoding="utf-8")
	version_control_py_module.commit_paths([launcher.name], message="Use an earlier launcher")
	(test_grove / "py_entry.py").write_text('print("ran the draft")\n', encoding="utf-8")
	result = subprocess.run(
		["bash", "-c", py_py_module.before_install("check_a_grove_py_script")],
		cwd=test_grove, capture_output=True, text=True, timeout=30,
	)
	assert result.returncode == 1 and not result.stdout
	assert "incompatible launcher" in result.stderr and str(test_grove) in result.stderr


def _only_python_and_git(tmp_path: Path) -> Path:
	machine = tmp_path / "bin"
	machine.mkdir()
	(machine / "git").symlink_to(shutil.which("git"))
	(machine / "python").symlink_to(sys.executable)
	return machine


def test_the_report_keeps_the_command_and_package_failures_separate(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	machine = _only_python_and_git(tmp_path)
	monkeypatch.setenv("PATH", str(machine))
	path = next(test_grove.rglob("Ts Language.mdai"))
	path.write_text(path.read_text().replace("#### typescript\n", "#### type script\n"))
	version_control_py_module.commit_paths([path.relative_to(test_grove).as_posix()], message="Break the TypeScript name")
	report = check_a_grove_py_module.check(environ={})
	details = {item["name"]: item["detail"] for item in report["checks"]}
	statuses = _statuses(report)
	assert statuses["commands"] == statuses["node modules"] == "fail"
	for name in ("caddy", "node", "npm"):
		assert f"{name} not found on PATH" in details["commands"]
	assert "type script" not in details["commands"]
	assert "Ts Language.mdai" in details["node modules"] and "type script" in details["node modules"]
	assert statuses["connectors"] == statuses["ignore files"] == "ok"
	assert statuses["ide extensions"] == "warn"
	assert not (test_grove / ".venv").exists()
	assert not version_control_py_module.uncommitted_paths()


def test_a_broken_exclusion_and_a_missing_command_each_reach_the_report(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	machine = _only_python_and_git(tmp_path)
	monkeypatch.setenv("PATH", str(machine))
	path = next(test_grove.rglob("GroveDb Data.mdai"))
	path.write_text(path.read_text().replace("```\n*.db\n*.db.tmp\n```", "*.db\n*.db.tmp"))
	version_control_py_module.commit_paths([path.relative_to(test_grove).as_posix()], message="Lose the fence")
	report = check_a_grove_py_module.check(environ={})
	details = {item["name"]: item["detail"] for item in report["checks"]}
	assert _statuses(report)["ignore files"] == "fail"
	assert "GroveDb Data.mdai needs a closed fence" in details["ignore files"]
	assert [name for name, detail in details.items() if "closed fence" in detail] == ["ignore files"]
	assert "caddy not found on PATH" in details["commands"]
	assert "npm is not on PATH" in details["node modules"]
	assert ".venv" in details["venv"]
	assert not (test_grove / ".venv").exists()
	assert not version_control_py_module.uncommitted_paths()


def test_all_checks_run_before_installation(test_grove: Path, tmp_path: Path) -> None:
	# With just Python and git on PATH, no editor, harness or remote service can be contacted.
	machine = _only_python_and_git(tmp_path)
	assert not (test_grove / ".venv").exists()
	for name in ("py_entry.py", "py_bootstrap.py", "pycli_launcher.py"):
		(test_grove / name).write_text('raise AssertionError("ran the draft")', encoding="utf-8")
	env = {**os.environ, "PATH": str(machine), "PYTHONPATH": ""}
	result = subprocess.run(
		[shutil.which("bash"), "-c", py_py_module.before_install("check_a_grove_py_script")],
		env=env, cwd=test_grove, capture_output=True, text=True, check=True,
	)
	report = json.loads(result.stdout)
	statuses = _statuses(report)
	assert report["ok"] is False
	assert statuses["venv"] == statuses["launcher"] == "fail"
	assert "harness" not in statuses and "user profile" not in statuses
	assert statuses["forge sign-in"] == "ok"
	assert statuses["connectors"] == "ok"
	assert statuses["commands"] == "fail"
	assert statuses["ide extensions"] == "warn"
	assert statuses["ignore files"] == "ok"
	assert statuses["cultivars"] == "ok"
	details = {item["name"]: item["detail"] for item in report["checks"]}
	assert py_py_module._pip_install() in details["launcher"]
	install = py_py_module.before_install("install_dependencies_py_script")
	assert install in details["venv"]
	assert "npm is not on PATH" in details["node modules"]
	help_text = subprocess.run(
		[shutil.which("bash"), "-c", install + " --help"],
		env=env, cwd=test_grove, capture_output=True, text=True, check=True,
	).stdout
	assert "install_dependencies_py_script" in help_text
	assert not (test_grove / ".venv").exists()
	assert "Could not check installed extensions" in details["ide extensions"]
	assert "nothing declared" in details["connectors"]
	assert "claude" not in details["commands"] and "codex" not in details["commands"]
	assert "requirement checks" not in statuses
	assert all(set(check) == {"name", "status", "detail"} for check in report["checks"])
