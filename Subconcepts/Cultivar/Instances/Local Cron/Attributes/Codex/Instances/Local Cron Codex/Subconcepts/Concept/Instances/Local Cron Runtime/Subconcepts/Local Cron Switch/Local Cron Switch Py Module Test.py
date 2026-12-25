import json
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import local_cron_switch_py_module
import local_cron_switch_py_script
import operating_system_timer_py_module


@pytest.fixture
def timers(monkeypatch) -> dict[str, dict]:
	on: dict[str, dict] = {}
	monkeypatch.setattr(operating_system_timer_py_module, "timer_is_on", lambda name: name in on)
	monkeypatch.setattr(operating_system_timer_py_module, "turn_timer_on", lambda name, **runs: on.update({name: runs}))
	monkeypatch.setattr(operating_system_timer_py_module, "turn_timer_off", lambda name: on.pop(name, None))
	return on


def _with_venv(grove: Path) -> Path:
	python = grove / ".venv/bin/python"
	python.parent.mkdir(parents=True)
	python.touch()
	(grove / ".venv/bin/pycli_launcher.py").touch()
	return python


def _git(*args: str, root: Path) -> None:
	subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)


def _grove_with_work_grove(tmp_path: Path, *, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	grove = tmp_path / "grove"
	grove.mkdir()
	_git("init", "-q", root=grove)
	(grove / "file.txt").write_text("base", encoding="utf-8")
	_git("add", ".", root=grove)
	_git("commit", "-q", "-m", "base", root=grove)
	_git("worktree", "add", "-q", "-b", "work/alpha", ".worktrees/alpha", root=grove)
	return grove.resolve(), (grove / ".worktrees" / "alpha").resolve()


def test_the_primary_grove_turns_on_a_timer_that_runs_its_tick(tmp_path, monkeypatch, timers) -> None:
	grove, _ = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	python = _with_venv(grove)
	name = f"CoGrove Local Cron: {grove}"
	assert local_cron_switch_py_module.set_switch(on=True, root=grove) == {"on": True, "name": name, "state": "on"}
	launcher = grove / ".venv/bin/pycli_launcher.py"
	assert timers == {name: {"folder": grove, "command_line": [str(python), "-I", str(launcher), "local_cron_tick_py_script"]}}


def test_turning_off_leaves_the_timer_of_another_grove_of_the_same_name(tmp_path, timers) -> None:
	for home in ("Groves", "Work"):
		grove = tmp_path / home / "Sandbox"
		_with_venv(grove)
		timers[f"CoGrove Local Cron: {grove.resolve()}"] = {}
	gone = tmp_path / "Groves/Sandbox"
	assert local_cron_switch_py_module.set_switch(on=False, root=gone)["on"] is False
	assert local_cron_switch_py_module.switch_state(root=tmp_path / "Work/Sandbox")["on"] is True


def test_turning_on_without_a_venv_turns_no_timer_on(tmp_path, monkeypatch, timers) -> None:
	grove, _ = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	with pytest.raises(ValueError, match="install_dependencies_py_script"):
		local_cron_switch_py_module.set_switch(on=True, root=grove)
	assert timers == {}


def test_turning_on_without_the_launcher_leaves_the_timer_alone(tmp_path, monkeypatch, timers) -> None:
	grove, _ = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	_with_venv(grove)
	(grove / ".venv/bin/pycli_launcher.py").unlink()
	with pytest.raises(ValueError, match="pycli_launcher.py.*install_dependencies_py_script"):
		local_cron_switch_py_module.set_switch(on=True, root=grove)
	assert timers == {}


def test_a_work_grove_refuses_to_turn_on_and_names_the_primary_grove(tmp_path, monkeypatch, timers) -> None:
	grove, work_grove = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	with pytest.raises(ValueError, match="`@Work Grove`") as refused:
		local_cron_switch_py_module.set_switch(on=True, root=work_grove)
	assert str(grove) in str(refused.value)
	assert timers == {}


def test_the_py_script_run_in_a_work_grove_exits_1_and_registers_nothing(tmp_path, monkeypatch, capsys, timers) -> None:
	_, work_grove = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)
	assert local_cron_switch_py_script.main(["on"]) == 1
	assert "`@Grove - Primary`" in json.loads(capsys.readouterr().out)["error"]
	assert timers == {}


def test_a_work_grove_can_still_turn_off(tmp_path, monkeypatch, timers) -> None:
	_, work_grove = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	timers[f"CoGrove Local Cron: {work_grove}"] = {}
	assert local_cron_switch_py_module.set_switch(on=False, root=work_grove)["on"] is False
	assert timers == {}
