import json
import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap
import heading_hook_py_module
import orchard_py_module

import check_a_grove_py_module
import install_dependencies_py_module
import version_control_py_module
import version_control_repository_py_module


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


def _declare(root: Path, *, concept: str, packages: list[tuple[str, str]]) -> None:
	lines = [f"# {concept}", "", "---", "", "## Depends On", "", "### Commands", ""]
	for command, floor in packages:
		lines.extend([f"#### {command}", ""])
		if floor:
			lines.extend([floor, ""])
	(root / f"{concept}.mdai").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_a_failed_version_check_is_distinct_from_a_missing_command(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	_declare(tmp_path, concept="Ts", packages=[("node", ">=22"), ("npm", ">=10")])
	node = tmp_path / "node"
	node.write_text("#!/bin/sh\necho v22.12.0\n")
	node.chmod(0o755)
	_npm_answering(tmp_path, exit_code=7, said="10.1.0")
	failed = check_a_grove_py_module._check_commands(tmp_path)
	assert failed["status"] == "fail"
	assert f"{tmp_path}/npm --version exited 7" in failed["detail"]
	assert "not found" not in failed["detail"]
	assert "install each" not in failed["detail"]
	(tmp_path / "npm").unlink()
	missing = check_a_grove_py_module._check_commands(tmp_path)
	assert missing["status"] == "fail"
	assert "npm not found on PATH (Ts.mdai)" in missing["detail"]
	assert "node" not in missing["detail"]


def test_a_command_with_no_version_counts_once_it_starts(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	_declare(tmp_path, concept="Alpha", packages=[("usage-only", "")])
	usage_only = tmp_path / "usage-only"
	usage_only.write_text("#!/bin/sh\necho 'usage: usage-only 1003.2' >&2\nexit 1\n", encoding="utf-8")
	usage_only.chmod(0o755)
	assert check_a_grove_py_module._check_commands(tmp_path)["detail"] == "usage-only"
	usage_only.write_text("#!/no-such-interpreter\n")
	failed = check_a_grove_py_module._check_commands(tmp_path)
	assert failed["status"] == "fail"
	assert str(usage_only) in failed["detail"]
	assert "not found on PATH" not in failed["detail"]


def test_a_version_is_read_from_what_a_command_answers() -> None:
	assert check_a_grove_py_module._version_numbers("git version 2.53.0") == (2, 53, 0)
	assert check_a_grove_py_module._version_numbers("v22.22.1") == (22, 22, 1)
	assert check_a_grove_py_module._version_numbers("pip 25.1.1 from /usr/lib/python3/dist-packages/pip (python 3.14)") == (25, 1, 1)
	assert check_a_grove_py_module._version_numbers("usage") == ()


def test_a_body_that_is_no_lowest_version_fails_the_commands_check(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Alpha", packages=[("node", "22.12")])
	result = check_a_grove_py_module._guard(name="commands", run=lambda: check_a_grove_py_module._check_commands(tmp_path))
	assert result["status"] == check_a_grove_py_module._FAIL


@pytest.mark.parametrize(("package", "problem"), [
	("#### typescript\n\nwrong", "invalid npm range"),
	("#### type script\n\n^5.6.0", "valid name under Npm Packages"),
])
def test_a_bad_package_cannot_hide_commands_in_the_same_file(
	tmp_path: Path, monkeypatch, package: str, problem: str,
) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	_declare(tmp_path, concept="Web", packages=[("caddy", ""), ("node", ">=18")])
	(tmp_path / "Tools.mdai").write_text(
		"# Tools\n\n---\n\n## Depends On\n\n"
		f"### Npm Packages\n\n{package}\n\n### `@Command`s\n\n#### node\n\n>=22\n\n#### npm\n\n>=10\n"
	)
	node = tmp_path / "node"
	node.write_text("#!/bin/sh\necho v20.0.0\n")
	node.chmod(0o755)
	result = check_a_grove_py_module._check_commands(tmp_path)
	assert result["status"] == "fail"
	assert "caddy not found on PATH (Web.mdai)" in result["detail"]
	assert "node 20.0.0, 22 or newer is needed (Tools.mdai, Web.mdai)" in result["detail"]
	assert "npm not found on PATH (Tools.mdai)" in result["detail"]
	assert problem not in result["detail"]
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Tools.mdai.*" + problem):
		install_dependencies_py_module.install(tmp_path)
	assert {path.name for path in tmp_path.iterdir()} == {"Tools.mdai", "Web.mdai", "node"}


def test_commands_fail_on_a_command_missing_or_too_old(tmp_path: Path, monkeypatch) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	assert check_a_grove_py_module._check_commands(tmp_path)["detail"] == "nothing declared under `@Dependency - Commands`"
	_declare(tmp_path, concept="Ts", packages=[("node", ">=22.12"), ("npm", "")])
	monkeypatch.setenv("PATH", str(tmp_path))
	node = tmp_path / "node"
	node.write_text("#!/bin/sh\necho v22.12.0\n")
	node.chmod(0o755)
	_npm_answering(tmp_path, exit_code=0, said="9.2.0")
	result = check_a_grove_py_module._check_commands(tmp_path)
	assert (result["status"], result["detail"]) == (check_a_grove_py_module._OK, "node 22.12.0, npm 9.2.0")
	node.write_text("#!/bin/sh\necho v18.19.1\n")
	(tmp_path / "npm").unlink()
	result = check_a_grove_py_module._check_commands(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert "node 18.19.1" in result["detail"]
	assert "22.12 or newer" in result["detail"]
	assert "npm not found on PATH (Ts.mdai)" in result["detail"]
	node.write_text("#!/bin/sh\necho node\n")
	assert "names no version" in check_a_grove_py_module._check_commands(tmp_path)["detail"]


def test_commands_are_asked_of_the_machine_not_the_venv(tmp_path: Path, monkeypatch) -> None:
	inside = tmp_path / ".venv/bin"
	outside = tmp_path / "bin"
	for folder in (inside, outside):
		folder.mkdir(parents=True)
	monkeypatch.setenv("PATH", os.pathsep.join([str(inside), str(outside)]))
	assert check_a_grove_py_module._machine_path(tmp_path) == str(outside)


def test_missing_modules_are_named_by_the_python_asked() -> None:
	assert check_a_grove_py_module._missing_modules(Path(sys.executable), names=("json", "no_such_module_here")) == [
		"no_such_module_here"
	]


def test_python_venv_names_the_part_missing(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(check_a_grove_py_module, "_missing_modules", lambda python, *, names: [])
	assert check_a_grove_py_module._check_python_venv(tmp_path)["status"] == check_a_grove_py_module._OK
	monkeypatch.setattr(check_a_grove_py_module, "_missing_modules", lambda python, *, names: ["ensurepip"])
	result = check_a_grove_py_module._check_python_venv(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "lacks venv;" in result["detail"]


def test_python_venv_asks_the_python_outside_the_venv(tmp_path: Path, monkeypatch) -> None:
	assert check_a_grove_py_module._machine_python(tmp_path) == Path(sys.executable)
	outside = tmp_path / "base/python3"
	outside.parent.mkdir()
	outside.write_text("", encoding="utf-8")
	(tmp_path / ".venv").mkdir()
	(tmp_path / ".venv/pyvenv.cfg").write_text(f"executable = {outside}\n", encoding="utf-8")
	assert check_a_grove_py_module._machine_python(tmp_path) == outside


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


def test_a_missing_environment_names_the_committed_version(tmp_path: Path) -> None:
	_package(tmp_path, file="Web", kind="Python", name="uvicorn", version=">=0.54,<1")
	lock = tmp_path / "requirements.lock"
	lock.write_text("# declared: uvicorn>=0.54,<1\nuvicorn==0.58.0\n")
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	version_control_py_module.commit_paths([lock.name], message="Keep the version", root=tmp_path)
	lock.unlink()
	result = check_a_grove_py_module._check_venv(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert "install_dependencies_py_script" in result["detail"]
	assert "uvicorn==0.58.0 (Web.mdai)" in result["detail"]


def _install_venv_launcher(root: Path) -> Path:
	version_control_repository_py_module.start_repository("dev", root=root)
	launcher = root / "pycli_launcher.py"
	launcher.write_text("# Grove Python launcher 1\n", encoding="utf-8")
	names = [launcher.name]
	if (root / "requirements.lock").is_file():
		names.append("requirements.lock")
	version_control_py_module.commit_paths(names, message="Record the launcher", root=root)
	local = root / ".venv/bin/pycli_launcher.py"
	local.parent.mkdir(parents=True)
	local.write_bytes(launcher.read_bytes())
	return local


def test_venv_warns_when_the_local_launcher_needs_installing(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(install_dependencies_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(install_dependencies_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(install_dependencies_py_module, "_pip_problem", lambda root, **kwargs: None)
	monkeypatch.setattr(install_dependencies_py_module, "_distribution_versions", lambda python: {})
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	(tmp_path / "requirements.lock").write_text("# declared:\n", encoding="utf-8")
	local = _install_venv_launcher(tmp_path)
	working = tmp_path / "pycli_launcher.py"
	working.write_text("# draft\n", encoding="utf-8")
	assert check_a_grove_py_module._check_venv(tmp_path)["status"] == "ok"
	local.write_bytes(working.read_bytes())
	stale = check_a_grove_py_module._check_venv(tmp_path)
	assert stale["status"] == "warn" and "differs" in stale["detail"]
	local.unlink()
	missing = check_a_grove_py_module._check_venv(tmp_path)
	assert missing["status"] == "warn" and str(local) in missing["detail"]
	assert "install_dependencies_py_script" in missing["detail"]


def test_venv_follows_the_committed_lock_even_with_a_saved_correction(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(install_dependencies_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(install_dependencies_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(install_dependencies_py_module, "_pip_problem", lambda root, **kwargs: None)
	monkeypatch.setattr(install_dependencies_py_module, "_distribution_versions", lambda python: {})
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	_install_venv_launcher(tmp_path)
	lock = tmp_path / "requirements.lock"
	lock.write_text("# declared: pytest\n", encoding="utf-8")
	assert "requirements.lock, which is missing" in check_a_grove_py_module._check_venv(tmp_path)["detail"]
	version_control_py_module.commit_paths([lock.name], message="Declare pytest", root=tmp_path)
	lock.write_text("# declared:\n", encoding="utf-8")
	broken = check_a_grove_py_module._check_venv(tmp_path)
	assert broken["status"] == "fail" and "--resolve python" in broken["detail"]
	version_control_py_module.commit_paths([lock.name], message="Remove pytest", root=tmp_path)
	lock.unlink()
	assert check_a_grove_py_module._check_venv(tmp_path)["status"] == "ok"


def _package(root: Path, *, file: str, kind: str, name: str, version: str) -> None:
	(root / f"{file}.mdai").write_text(
		f"# {file}\n\n---\n\n## Depends On\n\n### {kind} Packages\n\n#### {name}\n\n{version}\n"
	)


def test_a_lock_alone_cannot_supply_a_missing_or_incompatible_distribution(tmp_path: Path, monkeypatch) -> None:
	for file in ("Alpha", "Beta"):
		_package(tmp_path, file=file, kind="Python", name="croniter", version=">=6,<7")
	(tmp_path / "requirements.lock").write_text("# declared: croniter>=6,<7\ncroniter==6.2.4\n")
	monkeypatch.setattr(install_dependencies_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(install_dependencies_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(install_dependencies_py_module, "_pip_problem", lambda root, **kwargs: None)
	_install_venv_launcher(tmp_path)
	held = {}
	monkeypatch.setattr(install_dependencies_py_module, "_distribution_versions", lambda python: held)
	for versions in ({}, {"croniter": "5.0.0"}):
		held.update(versions)
		result = check_a_grove_py_module._check_venv(tmp_path)
		assert result["status"] == "fail"
		for part in ("croniter", "Alpha.mdai", "Beta.mdai", "install_dependencies_py_script"):
			assert part in result["detail"]
	held["croniter"] = "6.2.4"
	assert check_a_grove_py_module._check_venv(tmp_path)["status"] == "ok"


def test_an_indirect_pin_must_be_present_in_both_places(tmp_path: Path, monkeypatch) -> None:
	_package(tmp_path, file="Web", kind="Python", name="uvicorn", version=">=0.54,<1")
	lock = tmp_path / "requirements.lock"
	direct = "# declared: uvicorn>=0.54,<1\nuvicorn==0.54.0\n"
	lock.write_text(direct + "Click==8.5.1\n")
	_install_venv_launcher(tmp_path)
	installed = {"uvicorn": "0.54.0", "click": "8.5.0", "pip": "25.1"}
	monkeypatch.setattr(install_dependencies_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(install_dependencies_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(install_dependencies_py_module, "_distribution_versions", lambda python: installed)
	lock.write_text(direct + "click==8.5.0\n")
	check = check_a_grove_py_module._check_venv
	assert "click installed at 8.5.0, locked at 8.5.1" in check(tmp_path)["detail"]
	del installed["click"]
	assert "click missing from .venv, locked at 8.5.1" in check(tmp_path)["detail"]
	installed["click"] = "8.5.1"
	lock.write_text(direct)
	version_control_py_module.commit_paths([lock.name], message="Omit Click", root=tmp_path)
	assert "click installed at 8.5.1, missing from requirements.lock" in check(tmp_path)["detail"]


def test_pip_finds_a_requirement_missing_from_both_the_lock_and_the_environment(tmp_path: Path, monkeypatch) -> None:
	# Only distribution metadata is needed. This installation fetches no packages.
	monkeypatch.setenv("PIP_NO_INDEX", "1")
	_package(tmp_path, file="Web", kind="Python", name="server", version=">=1,<2")
	lock = tmp_path / "requirements.lock"
	lock.write_text("# declared: server>=1,<2\nserver==1.5\n")
	_install_venv_launcher(tmp_path)
	venv.EnvBuilder(with_pip=True, symlinks=True).create(tmp_path / ".venv")
	site = next((tmp_path / ".venv/lib").glob("python*/site-packages"))
	metadata = site / "server-1.5.dist-info"
	metadata.mkdir()
	(metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: server\nVersion: 1.5\nRequires-Dist: helper\n")
	result = check_a_grove_py_module._check_venv(tmp_path)
	assert result["status"] == "fail" and "helper" in result["detail"]
	(metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: server\nVersion: 1.5\n")
	assert check_a_grove_py_module._check_venv(tmp_path)["status"] == "ok"


def test_the_probe_asks_the_target_environment_for_distribution_names() -> None:
	versions = install_dependencies_py_module._distribution_versions(Path(sys.executable))
	assert versions["pytest"] == pytest.__version__


def test_the_install_command_offers_the_override_only_on_a_managed_python(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(check_a_grove_py_module.sysconfig, "get_path", lambda name: str(tmp_path))
	command = check_a_grove_py_module._pip_install()
	assert command.endswith(" --install-launcher")
	assert "pip install --user ." not in command
	(tmp_path / "EXTERNALLY-MANAGED").write_text("", encoding="utf-8")
	assert check_a_grove_py_module._pip_install() == command + " --break-system-packages"


def test_launcher_flags_an_editable_leftover(tmp_path: Path, monkeypatch) -> None:
	site_packages = tmp_path / "site-packages"
	site_packages.mkdir()
	(site_packages / "__editable__.py_cli-0.1.0.pth").write_text("", encoding="utf-8")
	monkeypatch.setattr(check_a_grove_py_module, "_site_packages_folders", lambda: [site_packages])
	monkeypatch.setattr(check_a_grove_py_module.shutil, "which", lambda name: "pycli")
	result = check_a_grove_py_module._check_launcher(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert "editable" in result["detail"]


def test_launcher_compares_the_installed_copy_to_the_commit_of_this_call(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	site_packages = tmp_path / "site-packages"
	site_packages.mkdir()
	working = test_grove / "pycli_launcher.py"
	installed = site_packages / working.name
	original = working.read_bytes()
	installed.write_bytes(original.replace(b"\n", b"\r\n"))
	monkeypatch.setattr(check_a_grove_py_module, "_site_packages_folders", lambda: [site_packages])
	monkeypatch.setattr(check_a_grove_py_module.shutil, "which", lambda name: None)
	missing = check_a_grove_py_module._check_launcher(test_grove)
	assert missing["status"] == "fail"
	install = check_a_grove_py_module._pip_install()
	assert install in missing["detail"]
	monkeypatch.setattr(check_a_grove_py_module.shutil, "which", lambda name: "pycli")
	working.write_text("draft", encoding="utf-8")
	assert check_a_grove_py_module._check_launcher(test_grove)["status"] == "ok"
	first = version_control_py_module.current_commit()
	version_control_py_module.commit_paths([working.name], message="Change the launcher")
	working.unlink()
	with monkeypatch.context() as patch:
		patch.setattr(py_bootstrap, "CALL_COMMIT", first)
		assert check_a_grove_py_module._check_launcher(test_grove)["status"] == "ok"
	changed = check_a_grove_py_module._check_launcher(test_grove)
	assert changed["status"] == "warn"
	assert "differs" in changed["detail"] and install in changed["detail"]
	installed.write_text("draft", encoding="utf-8")
	assert check_a_grove_py_module._check_launcher(test_grove)["status"] == "ok"
	installed.unlink()
	unknown = check_a_grove_py_module._check_launcher(test_grove)
	assert unknown["status"] == "warn" and install in unknown["detail"]


def _node_files(root: Path, *, pins: dict | None = None) -> None:
	version_control_repository_py_module.start_repository("dev", root=root)
	declarations = install_dependencies_py_module.collect_declarations(root)
	text = install_dependencies_py_module._package_json_text(install_dependencies_py_module.npm_ranges(declarations), floors={})
	(root / "package.json").write_text(text)
	(root / "package-lock.json").write_text(json.dumps({"packages": {"": json.loads(text), **(pins or {})}}))
	version_control_py_module.commit_paths(["package.json", "package-lock.json"], message="Keep the npm choices", root=root)
	(root / "node_modules").mkdir()


def _npm_answering(folder: Path, *, exit_code: int, said: str = "{}") -> None:
	# npm gives each installed copy a path under the project it was asked about.
	npm = folder / "npm"
	npm.write_text(
		f'#!/bin/sh\necho "$@" > "{folder}/asked"\n'
		'case "$*" in *--package-lock-only*) echo "{}"; exit 0 ;; esac\n'
		f"echo '{said}'\nexit {exit_code}\n".replace("<root>", "'\"$PWD\"'"),
		encoding="utf-8",
	)
	npm.chmod(0o755)


def test_node_modules_asks_npm_of_the_whole_tree(tmp_path: Path, monkeypatch) -> None:
	grove, machine = tmp_path / "grove", tmp_path / "machine"
	grove.mkdir()
	machine.mkdir()
	_node_files(grove)
	(machine / "git").symlink_to(shutil.which("git"))
	monkeypatch.setenv("PATH", str(machine))
	result = check_a_grove_py_module._check_node_modules(grove)
	assert result["status"] == check_a_grove_py_module._WARN
	assert result["detail"].startswith("npm is not on PATH")
	_npm_answering(machine, exit_code=0)
	assert check_a_grove_py_module._check_node_modules(grove)["status"] == check_a_grove_py_module._OK
	assert (machine / "asked").read_text(encoding="utf-8").split() == ["ls", "--all", "--include=dev", "--json", "--long"]


def test_node_modules_names_what_npm_finds_and_the_install(tmp_path: Path, monkeypatch) -> None:
	_node_files(tmp_path)
	monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
	problems = ["missing: tslib@^2.6.2, required by @azure/core-auth@1.11.0", "missing: tslib@^2.2.0, required by @azure/identity@4.14.1"]
	_npm_answering(tmp_path, exit_code=1, said=json.dumps({"problems": problems}))
	result = check_a_grove_py_module._check_node_modules(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert f"npm ls finds {problems[0]}, and 1 more" in result["detail"]
	assert check_a_grove_py_module._before_install("install_dependencies_py_script") in result["detail"]
	_npm_answering(tmp_path, exit_code=1, said="not a tree")
	assert "npm ls exits 1" in check_a_grove_py_module._check_node_modules(tmp_path)["detail"]


def test_a_stale_manifest_and_an_incomplete_install_both_name_every_file(tmp_path: Path, monkeypatch) -> None:
	for file in ("Alpha", "Beta"):
		_package(tmp_path, file=file, kind="Npm", name="esbuild", version="^0.28.1")
	_node_files(tmp_path, pins={"node_modules/esbuild": {"version": "0.28.1"}})
	manifest = tmp_path / "package.json"
	monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
	saved = manifest.read_bytes()
	manifest.write_text("{}")
	version_control_py_module.commit_paths([manifest.name], message="Stale manifest", root=tmp_path)
	manifest.write_bytes(saved)
	_npm_answering(tmp_path, exit_code=0)
	for installed in (None, {"missing": True}, {"version": "0.18.0", "invalid": "^0.28.1"}):
		if installed is not None:
			_npm_answering(tmp_path, exit_code=1, said=json.dumps({"dependencies": {"esbuild": installed}}))
		result = check_a_grove_py_module._check_node_modules(tmp_path)
		assert result["status"] == "fail"
		for part in ("esbuild", "Alpha.mdai", "Beta.mdai", "install_dependencies_py_script"):
			assert part in result["detail"]
		if installed is None:
			assert "--resolve npm" in result["detail"]
			version_control_py_module.commit_paths([manifest.name], message="Restore the manifest", root=tmp_path)
		else:
			assert "esbuild@0.28.1" in result["detail"]
	manifest.unlink()
	lock = tmp_path / "package-lock.json"
	lock.write_text(lock.read_text().replace("0.28.1", "0.28.2"))
	for version in ("0.28.2", "0.28.1"):
		tree = {"dependencies": {"esbuild": {"version": version, "path": "<root>/node_modules/esbuild"}}}
		_npm_answering(tmp_path, exit_code=0, said=json.dumps(tree))
		result = check_a_grove_py_module._check_node_modules(tmp_path)
		if version == "0.28.1":
			assert result["status"] == "ok"
		else:
			assert result["status"] == "fail"
			assert "esbuild installed at 0.28.2, locked at 0.28.1" in result["detail"]


def test_nested_copies_have_separate_versions_and_npm_can_skip_an_optional_package(tmp_path: Path, monkeypatch) -> None:
	_package(tmp_path, file="Alpha", kind="Npm", name="one", version="^1")
	_node_files(tmp_path, pins={
		"node_modules/one": {"version": "1.0.0"},
		"node_modules/one/node_modules/two": {"version": "1.1.0"},
		"node_modules/two": {"version": "2.0.0"},
		"node_modules/elsewhere": {"version": "3.0.0", "optional": True},
	})
	monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
	copy = {"version": "1.1.0", "path": "<root>/node_modules/one/node_modules/two"}
	tree = {"dependencies": {
		"one": {"version": "1.0.0", "path": "<root>/node_modules/one", "dependencies": {"two": copy, "elsewhere": {}}},
		"two": {"version": "2.0.0", "path": "<root>/node_modules/two"},
	}}
	_npm_answering(tmp_path, exit_code=0, said=json.dumps(tree))
	assert check_a_grove_py_module._check_node_modules(tmp_path)["status"] == "ok"
	copy["version"] = "1.2.0"
	_npm_answering(tmp_path, exit_code=0, said=json.dumps(tree))
	result = check_a_grove_py_module._check_node_modules(tmp_path)
	assert "one/node_modules/two installed at 1.2.0, locked at 1.1.0" in result["detail"]


def test_report_guards_every_check(tmp_path: Path, monkeypatch) -> None:
	def boom(root):
		raise RuntimeError("broken virtual environment")

	monkeypatch.setattr(check_a_grove_py_module, "_check_venv", boom)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	report = check_a_grove_py_module.check(environ={})
	statuses = _statuses(report)
	assert report["ok"] is False
	assert statuses["venv"] == check_a_grove_py_module._FAIL
	assert "broken virtual environment" in next(
		item["detail"] for item in report["checks"] if item["name"] == "venv"
	)
	assert statuses["git"] == check_a_grove_py_module._FAIL
	json.dumps(report)


def test_the_grove_still_checks_itself_without_participants(monkeypatch) -> None:
	collect = heading_hook_py_module.collect
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [] if "Checks Its Requirements" in hook or "Manages Dependencies" in hook else collect(hook))
	report = check_a_grove_py_module.check(environ={})
	statuses = _statuses(report)
	assert set(statuses) == {
		"commands", "python venv", "launcher", "git", "git identity", "venv", "node modules",
	}
	assert statuses["git"] != "fail"
	assert statuses["node modules"] == "ok"
	# An older environment can still run this check before its next install.
	if statuses["venv"] == "warn":
		assert ".venv/bin/pycli_launcher.py" in next(item["detail"] for item in report["checks"] if item["name"] == "venv")
	else:
		assert statuses["venv"] == "ok"


def test_collection_failure_names_the_gap_and_keeps_the_builtin_results(monkeypatch) -> None:
	def unavailable(hook):
		raise RuntimeError("git ls-files failed")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	report = check_a_grove_py_module.check(environ={})
	assert report["ok"] is False
	assert "commands" in _statuses(report)
	assert "node modules" in _statuses(report)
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
		return {"name": name, "status": "fail" if name == "launcher" else "ok", "detail": ""}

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

	monkeypatch.setattr(check_a_grove_py_module, "_guard", built_in)
	monkeypatch.setattr(heading_hook_py_module, "collect", collect)
	monkeypatch.setitem(sys.modules, "service_py_module", None)
	monkeypatch.setitem(sys.modules, "editor_py_module", SimpleNamespace(check_grove=editor))
	report = check_a_grove_py_module.check(environ={})
	assert calls[-3:] == ["node modules", "collect", "editor"]
	assert not report["ok"]
	statuses = _statuses(report)
	assert statuses["launcher"] == statuses["service"] == "fail"
	assert statuses["editor"] == "ok"


def test_the_first_read_stops_before_an_older_launcher_can_open_a_draft(test_grove: Path) -> None:
	launcher = test_grove / "pycli_launcher.py"
	launcher.write_text('exec(open("py_entry.py").read())\n', encoding="utf-8")
	version_control_py_module.commit_paths([launcher.name], message="Use an earlier launcher")
	(test_grove / "py_entry.py").write_text('print("ran the draft")\n', encoding="utf-8")
	result = subprocess.run(
		["bash", "-c", check_a_grove_py_module._before_install("check_a_grove_py_script")],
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
		[shutil.which("bash"), "-c", check_a_grove_py_module._before_install("check_a_grove_py_script")],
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
	assert check_a_grove_py_module._pip_install() in details["launcher"]
	install = check_a_grove_py_module._before_install("install_dependencies_py_script")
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
