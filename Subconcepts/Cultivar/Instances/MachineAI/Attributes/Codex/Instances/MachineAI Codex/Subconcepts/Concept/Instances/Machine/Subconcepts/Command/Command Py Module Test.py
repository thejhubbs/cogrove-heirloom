import os
from pathlib import Path
from types import SimpleNamespace

import pytest

import command_py_module
import dependency_py_module
import operating_system_py_module


# A shared tool can have several callers with different minimums.
def test_a_broken_minimum_holds_only_that_program_until_repaired(tmp_path: Path, monkeypatch) -> None:
	web = _asked("Web", commands={"caddy": "", "npm": ">=9"})
	broken = web + _asked("Tools", commands={"npm": "wrong", "node": ">=22"})
	monkeypatch.setenv("PATH", str(tmp_path))
	_npm_answering(tmp_path, exit_code=0, said="10.1.0")
	status, detail = command_py_module.check_commands(tmp_path, requests=broken)
	assert status == "fail" and "Tools.mdai declares npm" in detail
	assert "caddy not found on PATH (Web.mdai)" in detail
	assert "node not found on PATH (Tools.mdai)" in detail
	assert not (tmp_path / "asked").exists()
	assert command_py_module.minimums(broken, names=("node",)) == {"node": "22"}
	with pytest.raises(ValueError, match="Tools.mdai declares npm"):
		command_py_module.minimums(broken, names=("node", "npm"))
	repaired = web + _asked("Tools", commands={"npm": ">=11", "node": ">=22"})
	status, detail = command_py_module.check_commands(tmp_path, requests=repaired)
	assert status == "fail"
	assert "npm 10.1.0, 11 or newer is needed (Web.mdai, Tools.mdai)" in detail
	assert (tmp_path / "asked").read_text().strip() == "--version"


def test_each_command_is_held_to_its_highest_floor_with_each_file_that_declares_it() -> None:
	found = command_py_module.combined([
		*_asked("Alpha", commands={"node": ">= 22.9"}),
		*_asked("Beta", commands={"node": ">=22.12", "npm": ""}),
		*_asked("Grove", commands={"node": ">=22.13", "jq": ""}),
	])

	assert [(item.name, item.floor, item.paths) for item in found] == [
		("jq", "", ("Grove.mdai",)),
		("node", "22.13", ("Alpha.mdai", "Beta.mdai", "Grove.mdai")),
		("npm", "", ("Beta.mdai",)),
	]


@pytest.mark.parametrize("body", ["22.12", "^22", "Mac OS", "On Mac OS", "On `@Mac OS` >=22", "On `@Mac OS`\n\nOn `@Ubuntu OS`"])
def test_a_body_that_gives_no_version_or_system_is_refused(body: str) -> None:
	with pytest.raises(ValueError, match="Alpha.mdai declares node with .* or both in that order"):
		command_py_module.combined(_asked("Alpha", commands={"node": body}))


# The studio rings a bell in its own way on a Mac. Every other machine works without the program.
def test_a_program_for_one_system_is_missed_only_there(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	requests = _asked("Studio", commands={"bell": ">=2.0\n\nOn `@Mac OS`", "loom": ""})
	_on(monkeypatch, systems=["WSL OS", "Ubuntu OS", "Unix OS"])
	status, detail = command_py_module.check_commands(tmp_path, requests=requests)
	assert status == "fail" and "loom not found" in detail and "bell" not in detail
	assert command_py_module.check_commands(tmp_path, requests=requests[:1]) == ("ok", "no program is needed here")
	_on(monkeypatch, systems=["Mac OS", "Unix OS"])
	status, detail = command_py_module.check_commands(tmp_path, requests=requests)
	assert "bell not found on PATH (Studio.mdai)" in detail and "loom not found" in detail


def test_a_system_brings_in_each_variant_of_it(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	requests = _asked("Studio", commands={"bell": "On `@Ubuntu OS`"})
	_on(monkeypatch, systems=["WSL OS", "Ubuntu OS", "Unix OS"])
	assert command_py_module.check_commands(tmp_path, requests=requests)[0] == "fail"
	_on(monkeypatch, systems=["Unix OS"])
	assert command_py_module.check_commands(tmp_path, requests=requests)[0] == "ok"


# The shop rings the same bell on Ubuntu, and each of the two machines misses it.
@pytest.mark.parametrize("system", ["Mac OS", "Ubuntu OS"])
def test_a_program_asked_for_on_two_systems_is_missed_on_each(tmp_path: Path, monkeypatch, system: str) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	_on(monkeypatch, systems=[system, "Unix OS"])
	requests = _asked("Studio", commands={"bell": "On `@Mac OS`"}) + _asked("Shop", commands={"bell": "On `@Ubuntu OS`"})
	status, detail = command_py_module.check_commands(tmp_path, requests=requests)
	assert status == "fail" and "bell not found on PATH (Studio.mdai, Shop.mdai)" in detail


# A shared version file holds one minimum for every machine.
def test_one_file_that_asks_everywhere_outweighs_the_systems_of_the_others() -> None:
	mac = _asked("Bell", commands={"node": ">=24\nOn `@Mac OS`"})
	ubuntu = _asked("Lamp", commands={"node": "On `@Ubuntu OS`"})
	(asked,) = command_py_module.combined(mac + ubuntu)
	assert (asked.systems, asked.floor) == (("Mac OS", "Ubuntu OS"), "24")
	(asked,) = command_py_module.combined(mac + ubuntu + _asked("Desk", commands={"node": ">=22"}))
	assert (asked.systems, asked.floor) == ((), "24")
	anywhere = _asked("Desk", commands={"npm": ""})
	assert command_py_module.minimums(mac + anywhere, names=("node", "npm")) == {"node": "24"}


def test_a_name_that_is_no_system_holds_only_that_program(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	_on(monkeypatch, systems=["Mac OS", "Unix OS"])
	requests = _asked("Studio", commands={"bell": "On `@Grove`", "loom": ""})
	status, detail = command_py_module.check_commands(tmp_path, requests=requests)
	assert status == "fail" and "loom not found" in detail
	assert "Studio.mdai declares bell on `@Grove`, which is no `@Operating System`" in detail


def test_an_unknown_machine_holds_only_the_programs_of_one_system(tmp_path: Path, monkeypatch) -> None:
	def unknown() -> list[str]:
		raise operating_system_py_module.OperatingSystemError("no system matches")

	monkeypatch.setenv("PATH", str(tmp_path))
	_on(monkeypatch, systems=[])
	monkeypatch.setattr(operating_system_py_module, "detected_systems", unknown)
	requests = _asked("Studio", commands={"bell": "On `@Mac OS`", "loom": ""})
	status, detail = command_py_module.check_commands(tmp_path, requests=requests)
	assert status == "fail" and "loom not found" in detail
	assert "cannot tell whether bell is needed here: no system matches (Studio.mdai)" in detail


def test_the_python_command_respects_a_minimum_with_a_patch(tmp_path: Path, monkeypatch) -> None:
	requests = _asked("Tools", commands={"python": ">=3.14.3"})
	monkeypatch.setenv("PATH", str(tmp_path))
	python = tmp_path / "python"
	python.write_text("#!/bin/sh\necho Python 3.14.1\n")
	python.chmod(0o755)
	status, detail = command_py_module.check_commands(tmp_path, requests=requests)
	assert status == "fail" and "python 3.14.1, 3.14.3 or newer is needed" in detail
	python.write_text("#!/bin/sh\necho Python 3.14.3\n")
	assert command_py_module.check_commands(tmp_path, requests=requests) == ("ok", "python 3.14.3")


def test_a_failed_version_check_is_distinct_from_a_missing_command(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	requests = _asked("Ts", commands={"node": ">=22", "npm": ">=10"})
	node = tmp_path / "node"
	node.write_text("#!/bin/sh\necho v22.12.0\n")
	node.chmod(0o755)
	_npm_answering(tmp_path, exit_code=7, said="10.1.0")
	failed = command_py_module.check_commands(tmp_path, requests=requests)
	assert failed[0] == "fail"
	assert f"{tmp_path}/npm --version exited 7" in failed[1]
	assert "not found" not in failed[1]
	assert "install each" not in failed[1]
	(tmp_path / "npm").unlink()
	missing = command_py_module.check_commands(tmp_path, requests=requests)
	assert missing[0] == "fail"
	assert "npm not found on PATH (Ts.mdai)" in missing[1]
	assert "node" not in missing[1]


def test_a_command_with_no_version_counts_once_it_starts(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(tmp_path))
	requests = _asked("Alpha", commands={"usage-only": ""})
	usage_only = tmp_path / "usage-only"
	usage_only.write_text("#!/bin/sh\necho 'usage: usage-only 1003.2' >&2\nexit 1\n", encoding="utf-8")
	usage_only.chmod(0o755)
	assert command_py_module.check_commands(tmp_path, requests=requests)[1] == "usage-only"
	usage_only.write_text("#!/no-such-interpreter\n")
	failed = command_py_module.check_commands(tmp_path, requests=requests)
	assert failed[0] == "fail"
	assert str(usage_only) in failed[1]
	assert "not found on PATH" not in failed[1]


def test_a_version_is_read_from_what_a_command_answers() -> None:
	assert command_py_module._version("git version 2.53.0") == "2.53.0"
	assert command_py_module._version("v22.22.1") == "22.22.1"
	assert command_py_module._version("pip 25.1.1 from /usr/lib/python3/dist-packages/pip (python 3.14)") == "25.1.1"
	assert command_py_module._version("usage") == ""


def test_commands_fail_on_a_command_missing_or_too_old(tmp_path: Path, monkeypatch) -> None:
	assert command_py_module.check_commands(tmp_path, requests=[]) == ("ok", "no program is needed here")
	requests = _asked("Ts", commands={"node": ">=22.12", "npm": ""})
	monkeypatch.setenv("PATH", str(tmp_path))
	node = tmp_path / "node"
	node.write_text("#!/bin/sh\necho v22.12.0\n")
	node.chmod(0o755)
	_npm_answering(tmp_path, exit_code=0, said="9.2.0")
	result = command_py_module.check_commands(tmp_path, requests=requests)
	assert result == ("ok", "node 22.12.0, npm 9.2.0")
	node.write_text("#!/bin/sh\necho v18.19.1\n")
	(tmp_path / "npm").unlink()
	result = command_py_module.check_commands(tmp_path, requests=requests)
	assert result[0] == "fail"
	assert "node 18.19.1" in result[1]
	assert "22.12 or newer" in result[1]
	assert "npm not found on PATH (Ts.mdai)" in result[1]
	node.write_text("#!/bin/sh\necho node\n")
	assert "names no version" in command_py_module.check_commands(tmp_path, requests=requests)[1]


def test_commands_are_asked_of_the_machine_not_the_venv(tmp_path: Path, monkeypatch) -> None:
	inside = tmp_path / ".venv/bin"
	outside = tmp_path / "bin"
	for folder in (inside, outside):
		folder.mkdir(parents=True)
	monkeypatch.setenv("PATH", os.pathsep.join([str(inside), str(outside)]))
	assert command_py_module._machine_path(tmp_path) == str(outside)


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _asked(concept: str, *, commands: dict[str, str]) -> list[dependency_py_module.Requirement]:
	return [
		dependency_py_module.Requirement(name=name, value=body, path=f"{concept}.mdai", line=1)
		for name, body in commands.items()
	]


def _on(monkeypatch: pytest.MonkeyPatch, *, systems: list[str]) -> None:
	records = [SimpleNamespace(name=name) for name in ("Mac OS", "Ubuntu OS", "Unix OS", "WSL OS")]
	monkeypatch.setattr(operating_system_py_module, "system_records", lambda: records)
	monkeypatch.setattr(operating_system_py_module, "detected_systems", lambda: systems)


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
