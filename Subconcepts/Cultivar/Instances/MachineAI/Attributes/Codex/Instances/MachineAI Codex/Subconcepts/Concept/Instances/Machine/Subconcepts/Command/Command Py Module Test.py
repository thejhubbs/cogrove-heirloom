import os
from pathlib import Path

import pytest

import command_py_module
import install_dependencies_py_module


pytestmark = pytest.mark.usefixtures("dependency_sections")


# A shared tool can have several callers with different minimums.
def test_a_broken_minimum_holds_only_that_program_until_repaired(tmp_path: Path, monkeypatch) -> None:
	_declare(tmp_path, concept="Web", packages=[("caddy", ""), ("npm", ">=9")])
	_declare(tmp_path, concept="Tools", packages=[("npm", "wrong"), ("node", ">=22")])
	monkeypatch.setenv("PATH", str(tmp_path))
	_npm_answering(tmp_path, exit_code=0, said="10.1.0")
	status, detail = command_py_module.check_commands(tmp_path)
	assert status == "fail" and "Tools.mdai declares npm" in detail
	assert "caddy not found on PATH (Web.mdai)" in detail
	assert "node not found on PATH (Tools.mdai)" in detail
	assert not (tmp_path / "asked").exists()
	assert [item.name for item in command_py_module.declared_commands(tmp_path, names=("node",))] == ["node"]
	with pytest.raises(ValueError, match="Tools.mdai declares npm"):
		command_py_module.declared_commands(tmp_path)
	_declare(tmp_path, concept="Tools", packages=[("npm", ">=11"), ("node", ">=22")])
	status, detail = command_py_module.check_commands(tmp_path)
	assert status == "fail"
	assert "npm 10.1.0, 11 or newer is needed (Tools.mdai, Web.mdai)" in detail
	assert (tmp_path / "asked").read_text().strip() == "--version"


def _declare(root: Path, *, concept: str, packages: list[tuple[str, str]]) -> None:
	lines = [f"# {concept}", "", "---", "", "## Introduces MachineAI Dependencies", "", "### Commands", ""]
	for command, floor in packages:
		lines.extend([f"#### {command}", ""])
		if floor:
			lines.extend([floor, ""])
	(root / f"{concept}.mdai").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_the_python_command_respects_a_minimum_with_a_patch(tmp_path: Path, monkeypatch) -> None:
	_declare(tmp_path, concept="Tools", packages=[("python", ">=3.14.3")])
	monkeypatch.setenv("PATH", str(tmp_path))
	python = tmp_path / "python"
	python.write_text("#!/bin/sh\necho Python 3.14.1\n")
	python.chmod(0o755)
	status, detail = command_py_module.check_commands(tmp_path)
	assert status == "fail" and "python 3.14.1, 3.14.3 or newer is needed" in detail
	python.write_text("#!/bin/sh\necho Python 3.14.3\n")
	assert command_py_module.check_commands(tmp_path) == ("ok", "python 3.14.3")


def test_a_failed_version_check_is_distinct_from_a_missing_command(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	_declare(tmp_path, concept="Ts", packages=[("node", ">=22"), ("npm", ">=10")])
	node = tmp_path / "node"
	node.write_text("#!/bin/sh\necho v22.12.0\n")
	node.chmod(0o755)
	_npm_answering(tmp_path, exit_code=7, said="10.1.0")
	failed = command_py_module.check_commands(tmp_path)
	assert failed[0] == "fail"
	assert f"{tmp_path}/npm --version exited 7" in failed[1]
	assert "not found" not in failed[1]
	assert "install each" not in failed[1]
	(tmp_path / "npm").unlink()
	missing = command_py_module.check_commands(tmp_path)
	assert missing[0] == "fail"
	assert "npm not found on PATH (Ts.mdai)" in missing[1]
	assert "node" not in missing[1]


def test_a_command_with_no_version_counts_once_it_starts(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	_declare(tmp_path, concept="Alpha", packages=[("usage-only", "")])
	usage_only = tmp_path / "usage-only"
	usage_only.write_text("#!/bin/sh\necho 'usage: usage-only 1003.2' >&2\nexit 1\n", encoding="utf-8")
	usage_only.chmod(0o755)
	assert command_py_module.check_commands(tmp_path)[1] == "usage-only"
	usage_only.write_text("#!/no-such-interpreter\n")
	failed = command_py_module.check_commands(tmp_path)
	assert failed[0] == "fail"
	assert str(usage_only) in failed[1]
	assert "not found on PATH" not in failed[1]


def test_a_version_is_read_from_what_a_command_answers() -> None:
	assert command_py_module._version_numbers("git version 2.53.0") == (2, 53, 0)
	assert command_py_module._version_numbers("v22.22.1") == (22, 22, 1)
	assert command_py_module._version_numbers("pip 25.1.1 from /usr/lib/python3/dist-packages/pip (python 3.14)") == (25, 1, 1)
	assert command_py_module._version_numbers("usage") == ()


def test_a_body_that_is_no_lowest_version_fails_the_commands_check(tmp_path: Path) -> None:
	_declare(tmp_path, concept="Alpha", packages=[("node", "22.12")])
	result = command_py_module.check_commands(tmp_path)
	assert result[0] == "fail"


@pytest.mark.parametrize(("package", "problem"), [
	("#### typescript\n\nwrong", "invalid npm range"),
	("#### type script\n\n^5.6.0", "valid name under Npm Packages"),
])
def test_a_bad_package_cannot_hide_commands_in_the_same_file(
	tmp_path: Path, monkeypatch, package: str, problem: str,
) -> None:
	_declare(tmp_path, concept="Web", packages=[("caddy", ""), ("node", ">=18")])
	(tmp_path / "Tools.mdai").write_text(
		"# Tools\n\n---\n\n## Introduces Ts Dependencies\n\n"
		f"### Npm Packages\n\n{package}\n\n---\n\n## Introduces MachineAI Dependencies\n\n### `@Command`s\n\n#### node\n\n>=22\n\n#### npm\n\n>=10\n"
	)
	node = tmp_path / "node"
	node.write_text("#!/bin/sh\necho v20.0.0\n")
	node.chmod(0o755)
	with monkeypatch.context() as path:
		path.setenv("PATH", str(tmp_path))
		result = command_py_module.check_commands(tmp_path)
	assert result[0] == "fail"
	assert "caddy not found on PATH (Web.mdai)" in result[1]
	assert "node 20.0.0, 22 or newer is needed (Tools.mdai, Web.mdai)" in result[1]
	assert "npm not found on PATH (Tools.mdai)" in result[1]
	assert problem not in result[1]
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Tools.mdai.*" + problem):
		install_dependencies_py_module.install(tmp_path)
	assert {path.name for path in tmp_path.iterdir()} == {"Tools.mdai", "Web.mdai", "node"}


def test_commands_fail_on_a_command_missing_or_too_old(tmp_path: Path, monkeypatch) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	assert command_py_module.check_commands(tmp_path)[1] == "nothing declared under `@MachineAI - Commands`"
	_declare(tmp_path, concept="Ts", packages=[("node", ">=22.12"), ("npm", "")])
	monkeypatch.setenv("PATH", str(tmp_path))
	node = tmp_path / "node"
	node.write_text("#!/bin/sh\necho v22.12.0\n")
	node.chmod(0o755)
	_npm_answering(tmp_path, exit_code=0, said="9.2.0")
	result = command_py_module.check_commands(tmp_path)
	assert result == ("ok", "node 22.12.0, npm 9.2.0")
	node.write_text("#!/bin/sh\necho v18.19.1\n")
	(tmp_path / "npm").unlink()
	result = command_py_module.check_commands(tmp_path)
	assert result[0] == "fail"
	assert "node 18.19.1" in result[1]
	assert "22.12 or newer" in result[1]
	assert "npm not found on PATH (Ts.mdai)" in result[1]
	node.write_text("#!/bin/sh\necho node\n")
	assert "names no version" in command_py_module.check_commands(tmp_path)[1]


def test_commands_are_asked_of_the_machine_not_the_venv(tmp_path: Path, monkeypatch) -> None:
	inside = tmp_path / ".venv/bin"
	outside = tmp_path / "bin"
	for folder in (inside, outside):
		folder.mkdir(parents=True)
	monkeypatch.setenv("PATH", os.pathsep.join([str(inside), str(outside)]))
	assert command_py_module._machine_path(tmp_path) == str(outside)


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
