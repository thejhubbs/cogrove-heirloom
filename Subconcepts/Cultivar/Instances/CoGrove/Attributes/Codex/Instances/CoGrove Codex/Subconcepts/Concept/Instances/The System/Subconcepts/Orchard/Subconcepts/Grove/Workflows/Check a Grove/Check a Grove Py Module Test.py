import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import py_bootstrap
import orchard_py_module

import check_a_grove_py_module


def _git(*args: str, root: Path) -> None:
	subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	)


def _statuses(report: dict) -> dict[str, str]:
	return {item["name"]: item["status"] for item in report["checks"]}


def _declare(root: Path, *, cultivar: str, packages: list[tuple[str, str]]) -> None:
	folder = root / f"Subconcepts/Cultivar/Instances/{cultivar}/Attributes/Dependency/Instances/{cultivar} Dependency"
	folder.mkdir(parents=True)
	lines = [f"# {cultivar} Dependency", "", "---", "", "## `@Command`s", ""]
	for command, floor in packages:
		lines.extend([f"### {command}", ""])
		if floor:
			lines.extend([floor, ""])
	(folder / f"{cultivar} Dependency.mdai").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_a_command_that_is_absent_has_no_version() -> None:
	assert check_a_grove_py_module._command_version("git").startswith("git version")
	assert check_a_grove_py_module._command_version("no-such-command-here") is None


def test_a_command_with_no_version_counts_once_it_starts(tmp_path: Path) -> None:
	bin_folder = tmp_path / "bin"
	bin_folder.mkdir()
	usage_only = bin_folder / "usage-only"
	usage_only.write_text("#!/bin/sh\necho 'usage: usage-only 1003.2' >&2\nexit 1\n", encoding="utf-8")
	usage_only.chmod(0o755)
	assert check_a_grove_py_module._command_version("usage-only", path=str(bin_folder)) is None
	assert check_a_grove_py_module._command_version("usage-only", path=str(bin_folder), any_exit=True) == ""


def test_a_version_is_read_from_what_a_command_answers() -> None:
	assert check_a_grove_py_module._version_numbers("git version 2.53.0") == (2, 53, 0)
	assert check_a_grove_py_module._version_numbers("v22.22.1") == (22, 22, 1)
	assert check_a_grove_py_module._version_numbers("pip 25.1.1 from /usr/lib/python3/dist-packages/pip (python 3.14)") == (25, 1, 1)
	assert check_a_grove_py_module._version_numbers("usage") == ()


def test_a_body_that_is_no_lowest_version_fails_the_commands_check(tmp_path: Path) -> None:
	_declare(tmp_path, cultivar="Alpha", packages=[("node", "22.12")])
	result = check_a_grove_py_module._guard(name="commands", run=lambda: check_a_grove_py_module._check_commands(tmp_path))
	assert result["status"] == check_a_grove_py_module._FAIL


def test_commands_warn_on_a_command_missing_or_too_old(tmp_path: Path, monkeypatch) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	assert check_a_grove_py_module._check_commands(tmp_path)["detail"] == "nothing declared under `@Dependency - Commands`"
	_declare(tmp_path, cultivar="Ts", packages=[("node", ">=22.12"), ("npm", "")])
	answers = {"node": "v22.12.0", "npm": "9.2.0"}
	monkeypatch.setattr(check_a_grove_py_module, "_command_version", lambda name, *, path, any_exit: answers[name])
	result = check_a_grove_py_module._check_commands(tmp_path)
	assert (result["status"], result["detail"]) == (check_a_grove_py_module._OK, "node 22.12.0, npm 9.2.0")
	answers["node"] = "v18.19.1"
	answers["npm"] = None
	result = check_a_grove_py_module._check_commands(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert result["detail"].startswith(
		"node 18.19.1; 22.12 or newer is needed (Ts); npm not found, or found and unable to run (Ts); install each"
	)
	answers["node"] = "node"
	assert "node names no version; 22.12 or newer is needed" in check_a_grove_py_module._check_commands(tmp_path)["detail"]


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
	result = check_a_grove_py_module._check_git_identity(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert "user.name and user.email unset" in result["detail"]
	_git("config", "user.name", "t", root=tmp_path)
	result = check_a_grove_py_module._check_git_identity(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert "user.email unset" in result["detail"]
	_git("config", "user.email", "t@t", root=tmp_path)
	assert check_a_grove_py_module._check_git_identity(tmp_path)["status"] == check_a_grove_py_module._OK


def test_git_needs_a_repository_and_a_head(tmp_path: Path) -> None:
	assert check_a_grove_py_module._check_git(tmp_path)["status"] == check_a_grove_py_module._FAIL
	_git("init", "-q", "--initial-branch=main", root=tmp_path)
	assert "no commit" in check_a_grove_py_module._check_git(tmp_path)["detail"]
	_commit(tmp_path)
	_git("branch", "staging", root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=tmp_path)
	result = check_a_grove_py_module._check_git(tmp_path)
	assert result["status"] == check_a_grove_py_module._OK
	assert result["detail"].endswith(" on dev")


def _commit(root: Path) -> None:
	(root / "file").write_text("", encoding="utf-8")
	_git("add", "file", root=root)
	_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "root", root=root)


def test_git_warns_of_each_version_control_branch_a_primary_grove_lacks_and_of_one_off_the_dev_branch(tmp_path: Path) -> None:
	_git("init", "-q", "--initial-branch=master", root=tmp_path)
	_commit(tmp_path)
	result = check_a_grove_py_module._check_git(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "no `@Main Branch`" in result["detail"]
	assert "git branch -m <first branch> main" in result["detail"]
	assert "no `@Staging Branch`" in result["detail"]
	assert "git branch staging main" in result["detail"]
	assert "`@Grove` is on master, not on the `@Dev Branch`" in result["detail"]
	assert "git switch -c dev staging" in result["detail"]
	_git("branch", "-m", "master", "main", root=tmp_path)
	result = check_a_grove_py_module._check_git(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "no `@Main Branch`" not in result["detail"]
	assert "no `@Staging Branch`" in result["detail"]
	assert "`@Grove` is on main, not on the `@Dev Branch`" in result["detail"]
	_git("branch", "staging", root=tmp_path)
	_git("branch", "dev", root=tmp_path)
	result = check_a_grove_py_module._check_git(tmp_path)
	assert "no `@Staging Branch`" not in result["detail"]
	assert "(git switch dev)" in result["detail"]
	_git("switch", "-q", "--detach", root=tmp_path)
	assert "`@Grove` is on a detached HEAD" in check_a_grove_py_module._check_git(tmp_path)["detail"]


def test_git_gives_a_clone_the_fetch_that_makes_each_version_control_branch_it_lacks(tmp_path: Path) -> None:
	remote = tmp_path / "remote"
	remote.mkdir()
	_git("init", "-q", "--initial-branch=main", root=remote)
	_commit(remote)
	_git("branch", "staging", root=remote)
	clone = tmp_path / "clone"
	_git("clone", "-q", "-b", "staging", str(remote), str(clone), root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=clone)
	result = check_a_grove_py_module._check_git(clone)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "no `@Main Branch`" in result["detail"]
	assert "(git fetch origin main:main)" in result["detail"]
	assert "no `@Staging Branch`" not in result["detail"]
	_git("fetch", "-q", "origin", "main:main", root=clone)
	assert check_a_grove_py_module._check_git(clone)["status"] == check_a_grove_py_module._OK
	# A clone onto the `@Main Branch` lacks the `@Staging Branch`, and is told the same way.
	other = tmp_path / "other"
	_git("clone", "-q", str(remote), str(other), root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=other)
	assert "(git fetch origin staging:staging)" in check_a_grove_py_module._check_git(other)["detail"]


def test_git_passes_a_heirloom_on_the_main_branch_or_the_staging_branch_and_never_on_the_dev_branch(tmp_path: Path) -> None:
	heirloom = orchard_py_module.heirloom_folder(tmp_path / "Orchard")
	planted = orchard_py_module.groves_folder(tmp_path / "Orchard") / "Sandbox"
	for folder in (heirloom, planted):
		folder.mkdir(parents=True)
		_git("init", "-q", "--initial-branch=main", root=folder)
		_commit(folder)
	# An `@Heirloom` left as cloned has the `@Heirloom - Channel`, and needs no other `@Version Control Branch`.
	result = check_a_grove_py_module._check_git(heirloom)
	assert result["status"] == check_a_grove_py_module._OK
	assert result["detail"].endswith(" on main")
	assert "`@Grove` is on main, not on the `@Dev Branch`" in check_a_grove_py_module._check_git(planted)["detail"]
	_git("switch", "-q", "-c", "staging", root=heirloom)
	result = check_a_grove_py_module._check_git(heirloom)
	assert result["status"] == check_a_grove_py_module._OK
	assert result["detail"].endswith(" on staging")
	_git("switch", "-q", "-c", "dev", root=heirloom)
	result = check_a_grove_py_module._check_git(heirloom)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "`@Heirloom` is on dev, not on the `@Main Branch` or the `@Staging Branch`" in result["detail"]
	_git("switch", "-q", "--detach", root=heirloom)
	assert "`@Heirloom` is on a detached HEAD" in check_a_grove_py_module._check_git(heirloom)["detail"]


def test_git_holds_a_work_grove_to_the_staging_branch_alone(tmp_path: Path) -> None:
	grove = tmp_path / "Grove"
	grove.mkdir()
	_git("init", "-q", "--initial-branch=main", root=grove)
	_commit(grove)
	_git("branch", "staging", root=grove)
	_git("switch", "-q", "-c", "dev", root=grove)
	work_grove = grove / ".worktrees/alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	result = check_a_grove_py_module._check_git(work_grove)
	assert result["status"] == check_a_grove_py_module._OK
	assert result["detail"].endswith(" on work/alpha")
	# Neither the `@Main Branch` nor the `@Dev Branch` is asked of it.
	_git("branch", "-m", "main", "trunk", root=grove)
	assert check_a_grove_py_module._check_git(work_grove)["status"] == check_a_grove_py_module._OK
	_git("branch", "-m", "staging", "book", root=grove)
	result = check_a_grove_py_module._check_git(work_grove)
	assert result["status"] == check_a_grove_py_module._WARN
	assert result["detail"].startswith("no `@Staging Branch`")
	assert "no `@Main Branch`" not in result["detail"]
	assert "not on the `@Dev Branch`" not in result["detail"]


def test_venv_fails_when_missing(tmp_path: Path) -> None:
	result = check_a_grove_py_module._check_venv(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert "install_dependencies_py_script" in result["detail"]


def test_venv_warns_on_a_stale_lock(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(check_a_grove_py_module.install_dependencies_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(check_a_grove_py_module.install_dependencies_py_module, "venv_usable", lambda root: True)
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	assert check_a_grove_py_module._check_venv(tmp_path)["detail"].startswith("no requirements.lock")
	(tmp_path / "requirements.lock").write_text("# declared: pytest\n", encoding="utf-8")
	assert check_a_grove_py_module._check_venv(tmp_path)["status"] == check_a_grove_py_module._WARN
	(tmp_path / "requirements.lock").write_text("# declared:\n", encoding="utf-8")
	assert check_a_grove_py_module._check_venv(tmp_path)["status"] == check_a_grove_py_module._OK


def test_the_pip_command_line_carries_the_override_on_a_managed_python(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(check_a_grove_py_module.sysconfig, "get_path", lambda name: str(tmp_path))
	assert check_a_grove_py_module._pip_install() == "pip install --user ."
	(tmp_path / "EXTERNALLY-MANAGED").write_text("", encoding="utf-8")
	assert check_a_grove_py_module._pip_install() == "pip install --user --break-system-packages ."


def test_launcher_flags_an_editable_leftover(tmp_path: Path, monkeypatch) -> None:
	site_packages = tmp_path / "site-packages"
	site_packages.mkdir()
	(site_packages / "__editable__.py_cli-0.1.0.pth").write_text("", encoding="utf-8")
	monkeypatch.setattr(check_a_grove_py_module, "_site_packages_folders", lambda: [site_packages])
	monkeypatch.setattr(check_a_grove_py_module.shutil, "which", lambda name: "pycli")
	result = check_a_grove_py_module._check_launcher(tmp_path)
	assert result["status"] == check_a_grove_py_module._FAIL
	assert "editable" in result["detail"]


def test_launcher_compares_the_installed_copy(tmp_path: Path, monkeypatch) -> None:
	site_packages = tmp_path / "site-packages"
	site_packages.mkdir()
	(site_packages / check_a_grove_py_module._LAUNCHER_NAME).write_text("old", encoding="utf-8")
	(tmp_path / check_a_grove_py_module._LAUNCHER_NAME).write_text("new", encoding="utf-8")
	monkeypatch.setattr(check_a_grove_py_module, "_site_packages_folders", lambda: [site_packages])
	monkeypatch.setattr(check_a_grove_py_module.shutil, "which", lambda name: None)
	assert check_a_grove_py_module._check_launcher(tmp_path)["status"] == check_a_grove_py_module._FAIL
	monkeypatch.setattr(check_a_grove_py_module.shutil, "which", lambda name: "pycli")
	result = check_a_grove_py_module._check_launcher(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "differs" in result["detail"]
	(site_packages / check_a_grove_py_module._LAUNCHER_NAME).write_text("new", encoding="utf-8")
	assert check_a_grove_py_module._check_launcher(tmp_path)["status"] == check_a_grove_py_module._OK
	(site_packages / check_a_grove_py_module._LAUNCHER_NAME).write_bytes(b"line\r\nnew\r\n")
	(tmp_path / check_a_grove_py_module._LAUNCHER_NAME).write_bytes(b"line\nnew\n")
	assert check_a_grove_py_module._check_launcher(tmp_path)["status"] == check_a_grove_py_module._OK


def _declare_ide_extensions(root: Path, *, cultivar: str, extensions: list[str]) -> None:
	folder = root / f"Subconcepts/Cultivar/Instances/{cultivar}/Attributes/Dependency/Instances/{cultivar} Dependency"
	folder.mkdir(parents=True)
	lines = [f"# {cultivar} Dependency", "", "---", "", "## IDE Extensions", ""]
	for extension in extensions:
		lines.extend([f"### {extension}", ""])
	(folder / f"{cultivar} Dependency.mdai").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_each_declared_ide_extension_is_asked_of_the_ide(tmp_path: Path, monkeypatch) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	result = check_a_grove_py_module._check_ide_extensions(tmp_path)
	assert (result["status"], result["detail"]) == (
		check_a_grove_py_module._OK,
		"nothing declared under `@Dependency - IDE Extensions`",
	)
	_declare_ide_extensions(tmp_path, cultivar="Beta", extensions=["local.cogrove-ide", "pub.tool"])
	_declare_ide_extensions(tmp_path, cultivar="Alpha", extensions=["Pub.Tool"])
	monkeypatch.setattr(check_a_grove_py_module, "_extension_id", lambda: "local.cogrove-ide")
	monkeypatch.setattr(check_a_grove_py_module.extensions, "install_command", lambda name: f"pad --add {name}")
	monkeypatch.setattr(check_a_grove_py_module.extensions, "installed", lambda: {"local.cogrove-ide", "pub.tool", "other.one"})
	result = check_a_grove_py_module._check_ide_extensions(tmp_path)
	assert (result["status"], result["detail"]) == (check_a_grove_py_module._OK, "local.cogrove-ide, Pub.Tool")
	monkeypatch.setattr(check_a_grove_py_module.extensions, "installed", lambda: {"other.one"})
	result = check_a_grove_py_module._check_ide_extensions(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert result["detail"] == (
		"Missing extensions: local.cogrove-ide (Beta): run install_a_cogrove_ide_extension_py_script; "
		"Pub.Tool (Alpha, Beta): `pad --add Pub.Tool`"
	)


def test_an_ide_extension_check_that_breaks_warns_and_leaves_the_report_ok(tmp_path: Path, monkeypatch) -> None:
	for name in dir(check_a_grove_py_module):
		if name.startswith("_check_") and name != "_check_ide_extensions":
			monkeypatch.setattr(
				check_a_grove_py_module, name, lambda *args, _name=name: {"name": _name, "status": "ok", "detail": ""}
			)

	def boom(root, *, environ):
		raise RuntimeError("unreadable")

	monkeypatch.setattr(check_a_grove_py_module, "_check_ide_extensions", boom)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	report = check_a_grove_py_module.check(environ={})
	assert _statuses(report)["ide extensions"] == check_a_grove_py_module._WARN
	assert report["ok"] is True


def test_an_editor_without_a_session_cannot_report_every_extension_missing(tmp_path: Path, monkeypatch) -> None:
	_declare_ide_extensions(tmp_path, cultivar="Alpha", extensions=["pub.tool", "local.cogrove-ide"])

	def _decline(argv, **options):
		return subprocess.CompletedProcess(
			argv, 0, stdout="Command is only available in WSL or inside a Visual Studio Code terminal.\n", stderr=""
		)

	monkeypatch.setattr(check_a_grove_py_module.ide_py_module, "_run", _decline)
	result = check_a_grove_py_module._check_ide_extensions(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "no session" in result["detail"]
	assert "pub.tool" not in result["detail"]
	assert "install_a_cogrove_ide_extension_py_script" not in result["detail"]


def _npm_answering(folder: Path, *, exit_code: int, said: str = "{}") -> None:
	# An `npm` of a few lines, which keeps what it was asked and prints `said`.
	npm = folder / "npm"
	npm.write_text(
		f"#!/bin/sh\necho \"$@\" > \"{folder}/asked\"\nprintf '%s\\n' '{said}'\nexit {exit_code}\n",
		encoding="utf-8",
	)
	npm.chmod(0o755)


def test_node_modules_asks_npm_of_the_whole_tree(tmp_path: Path, monkeypatch) -> None:
	grove, machine = tmp_path / "grove", tmp_path / "machine"
	grove.mkdir()
	machine.mkdir()
	monkeypatch.setenv("PATH", str(machine))
	result = check_a_grove_py_module._check_node_modules(grove)
	assert (result["status"], result["detail"]) == (
		check_a_grove_py_module._WARN,
		"no package.json; run install_dependencies_py_script",
	)
	(grove / "package.json").write_text("{}", encoding="utf-8")
	result = check_a_grove_py_module._check_node_modules(grove)
	assert result["status"] == check_a_grove_py_module._WARN
	assert result["detail"].startswith("npm is not on PATH")
	_npm_answering(machine, exit_code=0)
	assert check_a_grove_py_module._check_node_modules(grove)["status"] == check_a_grove_py_module._OK
	assert (machine / "asked").read_text(encoding="utf-8").split() == ["ls", "--all", "--json"]


def test_node_modules_names_what_npm_finds_and_the_install(tmp_path: Path, monkeypatch) -> None:
	(tmp_path / "package.json").write_text("{}", encoding="utf-8")
	monkeypatch.setenv("PATH", str(tmp_path))
	problems = ["missing: tslib@^2.6.2, required by @azure/core-auth@1.11.0", "missing: tslib@^2.2.0, required by @azure/identity@4.14.1"]
	_npm_answering(tmp_path, exit_code=1, said=json.dumps({"problems": problems}))
	result = check_a_grove_py_module._check_node_modules(tmp_path)
	assert (result["status"], result["detail"]) == (
		check_a_grove_py_module._WARN,
		f"npm ls finds {problems[0]}, and 1 more; run install_dependencies_py_script",
	)
	_npm_answering(tmp_path, exit_code=1, said="not a tree")
	assert check_a_grove_py_module._check_node_modules(tmp_path)["detail"] == (
		"npm ls exits 1 and names no problem; run install_dependencies_py_script"
	)


def test_profile_reads_the_grove_and_harness_the_environment(tmp_path: Path, monkeypatch) -> None:
	assert check_a_grove_py_module._check_profile(tmp_path)["status"] == check_a_grove_py_module._WARN
	profile = check_a_grove_py_module.user_profile_py_module.profile_path(root=tmp_path)
	profile.parent.mkdir(parents=True)
	profile.write_text("# User Profile Artifact\n", encoding="utf-8")
	assert check_a_grove_py_module._check_profile(tmp_path)["status"] == check_a_grove_py_module._OK
	profile.write_text("# User Profile Artifact\n\n---\n\n## Editor\n\nsome editor\n", encoding="utf-8")
	result = check_a_grove_py_module._check_profile(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "'some editor'" in result["detail"]
	profile.write_text("# User Profile Artifact\n\n---\n\n## Editor\n\n`@IDE`\n", encoding="utf-8")
	assert check_a_grove_py_module._check_profile(tmp_path)["status"] == check_a_grove_py_module._OK
	harness_environ = {"IN_THE_HARNESS": "1"}
	monkeypatch.setattr(
		check_a_grove_py_module.harness_detection, "detected_instance",
		lambda environ: Path("Running Harness.mdai") if environ == harness_environ else None,
	)
	assert check_a_grove_py_module._check_harness({})["status"] == check_a_grove_py_module._WARN
	assert check_a_grove_py_module._check_harness(harness_environ)["status"] == check_a_grove_py_module._OK
	assert check_a_grove_py_module._check_harness(harness_environ)["detail"] == "Running Harness"


def test_probe_caches_notice_a_file_without_an_entry(tmp_path: Path) -> None:
	root = py_bootstrap.GROVE_FOLDER_ROOT
	assert check_a_grove_py_module._check_probe_caches(root)["status"] == check_a_grove_py_module._OK
	# A new `@Py Module` file in a scratch `@Grove` built from the caches of this one.
	_git("init", "-q", root=tmp_path)
	for name in ("Module Probe Cache Output.mdai", "Script Probe Cache Output.mdai"):
		(tmp_path / name).write_text(
			(root / name).read_text(encoding="utf-8"), encoding="utf-8"
		)
	extra = tmp_path / "Subconcepts/Cultivar/Instances/New/New Py Module.py"
	extra.parent.mkdir(parents=True)
	extra.write_text("", encoding="utf-8")
	result = check_a_grove_py_module._check_probe_caches(tmp_path)
	assert result["status"] == check_a_grove_py_module._WARN
	assert "without a cache entry" in result["detail"]
	assert "whose file is gone" in result["detail"]


def test_report_guards_every_check(tmp_path: Path, monkeypatch) -> None:
	def boom(root):
		raise RuntimeError("cache is corrupt")

	monkeypatch.setattr(check_a_grove_py_module, "_check_probe_caches", boom)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	report = check_a_grove_py_module.check(environ={})
	statuses = _statuses(report)
	assert report["ok"] is False
	assert statuses["probe caches"] == check_a_grove_py_module._FAIL
	assert "cache is corrupt" in next(
		item["detail"] for item in report["checks"] if item["name"] == "probe caches"
	)
	assert statuses["git"] == check_a_grove_py_module._FAIL
	json.dumps(report)


def test_this_grove_reports_ok(monkeypatch) -> None:
	monkeypatch.setattr(
		check_a_grove_py_module.harness_detection, "detected_instance", lambda environ: Path("Running Harness.mdai")
	)
	_connectors_on(monkeypatch=monkeypatch, on=None)
	report = check_a_grove_py_module.check(environ={})
	statuses = _statuses(report)
	# Warns until the `@Grove` has the `@Main Branch` and its folder is on the `@Dev Branch`.
	assert statuses["git"] != check_a_grove_py_module._FAIL
	assert statuses["venv"] == check_a_grove_py_module._OK
	assert statuses["probe caches"] == check_a_grove_py_module._OK
	assert statuses["node modules"] == check_a_grove_py_module._OK
	assert statuses["harness"] == check_a_grove_py_module._OK



def _gh_answering(folder: Path, *, monkeypatch, logged_in: bool) -> None:
	# A `gh` of a few lines, ahead of the rest of PATH, which keeps what it was asked.
	machine = folder / "machine"
	machine.mkdir(exist_ok=True)
	gh = machine / "gh"
	gh.write_text(
		f'#!/bin/sh\necho "$*" >> "{machine}/asked"\nexit {0 if logged_in else 1}\n', encoding="utf-8"
	)
	gh.chmod(0o755)
	if not os.environ.get("PATH", "").startswith(f"{machine}{os.pathsep}"):
		monkeypatch.setenv("PATH", f"{machine}{os.pathsep}{os.environ.get('PATH', '')}")


def test_gh_login_warns_a_grove_with_a_remote_where_gh_auth_status_fails(tmp_path: Path, monkeypatch) -> None:
	grove = tmp_path / "grove"
	grove.mkdir()
	_git("init", "-q", root=grove)
	_gh_answering(tmp_path, monkeypatch=monkeypatch, logged_in=False)
	result = check_a_grove_py_module._check_gh_login(grove)
	assert (result["status"], result["detail"]) == (
		check_a_grove_py_module._OK,
		"no `@Remote Repository`, so nothing signs in to one",
	)
	_git("remote", "add", "origin", "https://github.com/t/grove.git", root=grove)
	result = check_a_grove_py_module._check_gh_login(grove)
	assert result["status"] == check_a_grove_py_module._WARN
	assert result["detail"].startswith("gh auth status fails")
	assert result["detail"].endswith("; gh auth login --scopes workflow")
	assert (tmp_path / "machine" / "asked").read_text(encoding="utf-8").splitlines() == [
		"auth status --hostname github.com"
	]
	_gh_answering(tmp_path, monkeypatch=monkeypatch, logged_in=True)
	assert check_a_grove_py_module._check_gh_login(grove)["status"] == check_a_grove_py_module._OK


# A `@Grove` with a `@Remote Repository`, every other check passing, and `gh` logged out. The `@Grove`
# is made here, since the one the tests run in may have no `@Remote Repository`.
def test_a_gh_logged_out_warns_and_leaves_the_report_ok(tmp_path: Path, monkeypatch) -> None:
	grove = tmp_path / "grove"
	grove.mkdir()
	_git("init", "-q", root=grove)
	_git("remote", "add", "origin", "https://github.com/t/grove.git", root=grove)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", grove)
	for name in dir(check_a_grove_py_module):
		if name.startswith("_check_") and name != "_check_gh_login":
			monkeypatch.setattr(
				check_a_grove_py_module, name, lambda *args, _name=name: {"name": _name, "status": "ok", "detail": ""}
			)
	_gh_answering(tmp_path, monkeypatch=monkeypatch, logged_in=False)
	report = check_a_grove_py_module.check(environ={})
	assert _statuses(report)["gh login"] == check_a_grove_py_module._WARN
	assert report["ok"] is True


def _declare_connectors(root: Path, *, cultivar: str, connectors: list[str]) -> None:
	folder = root / f"Subconcepts/Cultivar/Instances/{cultivar}/Attributes/Dependency/Instances/{cultivar} Dependency"
	folder.mkdir(parents=True)
	lines = [f"# {cultivar} Dependency", "", "---", "", "## Connectors", ""]
	for connector in connectors:
		lines.extend([f"### {connector}", ""])
	(folder / f"{cultivar} Dependency.mdai").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _connectors_on(*, monkeypatch, on: set[str] | None) -> None:
	monkeypatch.setattr(
		check_a_grove_py_module.coding_agent_harness_py_module, "instance_path", lambda: Path("Default Harness.mdai")
	)
	monkeypatch.setattr(check_a_grove_py_module.harness_connector, "connectors_on", lambda *, preference: on)
	monkeypatch.setattr(
		check_a_grove_py_module.harness_connector, "connectors_address", lambda *, preference: _ADDRESS
	)


_ADDRESS = "https://example.com/connectors"


# Both the result and the directions to connect must belong to the harness checked.
@pytest.mark.parametrize(("running", "expected"), [(None, "Default Harness"), ("Live", "Live Harness")])
def test_the_running_harness_precedes_the_default(tmp_path: Path, monkeypatch, running, expected) -> None:
	_declare_connectors(tmp_path, cultivar="Alpha", connectors=["Gmail"])
	_connectors_on(monkeypatch=monkeypatch, on=None)
	monkeypatch.setattr(
		check_a_grove_py_module.harness_detection, "detected_instance",
		lambda env: Path(f"{running} Harness.mdai") if running else None,
	)
	calls = []
	for name in ("connectors_address", "connectors_on"):
		monkeypatch.setattr(
			check_a_grove_py_module.harness_connector, name, lambda *, preference: calls.append(preference)
		)
	check_a_grove_py_module._check_connectors(tmp_path, environ={})
	assert calls == [expected, expected]


def test_connectors_are_read_from_each_dependency_without_case(tmp_path: Path) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	assert check_a_grove_py_module._declared_connectors(tmp_path) == {}
	_declare_connectors(tmp_path, cultivar="Beta", connectors=["Gmail", "Google Docs"])
	_declare_connectors(tmp_path, cultivar="Alpha", connectors=["gmail"])
	assert check_a_grove_py_module._declared_connectors(tmp_path) == {
		"gmail": ["Alpha", "Beta"],
		"Google Docs": ["Beta"],
	}


def test_connectors_warn_of_each_one_not_on_with_who_declares_it(tmp_path: Path, monkeypatch) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	result = check_a_grove_py_module._check_connectors(tmp_path, environ={})
	assert result["detail"] == "nothing declared under `@Dependency - Connectors`"
	_declare_connectors(tmp_path, cultivar="Alpha", connectors=["Gmail", "Google Calendar", "Google Docs"])
	_connectors_on(monkeypatch=monkeypatch, on={"GMAIL", "Google Calendar"})
	result = check_a_grove_py_module._check_connectors(tmp_path, environ={})
	assert (result["status"], result["detail"]) == (
		check_a_grove_py_module._WARN,
		f"not turned on and connected: Google Docs (Alpha); turn each on at {_ADDRESS}",
	)
	_connectors_on(monkeypatch=monkeypatch, on={"Gmail", "Google Calendar", "Google Docs"})
	result = check_a_grove_py_module._check_connectors(tmp_path, environ={})
	assert (result["status"], result["detail"]) == (check_a_grove_py_module._OK, "Gmail, Google Calendar, Google Docs")


def test_connectors_warn_where_the_harness_cannot_be_asked(tmp_path: Path, monkeypatch) -> None:
	_declare_connectors(tmp_path, cultivar="Alpha", connectors=["Gmail"])
	_connectors_on(monkeypatch=monkeypatch, on=None)
	result = check_a_grove_py_module._check_connectors(tmp_path, environ={})
	assert result["status"] == check_a_grove_py_module._WARN
	assert result["detail"].endswith(f"these go unchecked: Gmail; each is turned on at {_ADDRESS}")


# Every other check passes, and a declared connector is off or its check breaks.
def test_a_connector_off_or_broken_warns_and_leaves_the_report_ok(tmp_path: Path, monkeypatch) -> None:
	for name in dir(check_a_grove_py_module):
		if name.startswith("_check_") and name != "_check_connectors":
			monkeypatch.setattr(
				check_a_grove_py_module, name, lambda *args, _name=name: {"name": _name, "status": "ok", "detail": ""}
			)
	_declare_connectors(tmp_path, cultivar="Alpha", connectors=["Google Docs"])
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	_connectors_on(monkeypatch=monkeypatch, on=set())
	report = check_a_grove_py_module.check(environ={})
	assert _statuses(report)["connectors"] == check_a_grove_py_module._WARN
	assert report["ok"] is True

	def boom(root):
		raise RuntimeError("unreadable")

	monkeypatch.setattr(check_a_grove_py_module, "_check_connectors", boom)
	report = check_a_grove_py_module.check(environ={})
	assert _statuses(report)["connectors"] == check_a_grove_py_module._WARN
	assert report["ok"] is True
