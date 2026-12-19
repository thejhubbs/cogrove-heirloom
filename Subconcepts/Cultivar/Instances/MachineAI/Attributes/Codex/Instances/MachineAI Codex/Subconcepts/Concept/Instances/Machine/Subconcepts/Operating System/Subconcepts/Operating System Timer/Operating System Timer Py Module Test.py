import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import operating_system_py_module
import operating_system_timer_py_module

_BACKUP = "0 9 * * 1 backup.sh\n"
_NAME = "Tea Shop kettle: /home/me/Tea Shop"
_OTHER = "Tea Shop kettle: /home/me/Work/Tea Shop"


@pytest.fixture
def crontab(monkeypatch):
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")
	held = {"text": _BACKUP}

	def _run(command_line: list[str], **options) -> subprocess.CompletedProcess:
		if command_line == ["crontab", "-l"]:
			if not held["text"]:
				return subprocess.CompletedProcess(command_line, 1, stdout="", stderr="no crontab for me\n")
			return subprocess.CompletedProcess(command_line, 0, stdout=held["text"], stderr="")
		assert command_line == ["crontab", "-"]
		if held.get("refuses"):
			return subprocess.CompletedProcess(command_line, 1, stdout="", stderr="you are not allowed\n")
		held["text"] = options["input"]
		return subprocess.CompletedProcess(command_line, 0, stdout="", stderr="")

	monkeypatch.setattr(operating_system_timer_py_module, "subprocess", SimpleNamespace(run=_run))
	return held


def _turn_on(name: str = _NAME) -> None:
	operating_system_timer_py_module.turn_timer_on(
		name, folder=Path("/home/me/Tea Shop"), command_line=["/home/me/Tea Shop/bin/kettle", "--boil"]
	)


def test_a_timer_is_one_line_that_runs_every_minute_in_its_folder(crontab) -> None:
	_turn_on()
	assert crontab["text"] == (
		f"{_BACKUP}* * * * * cd '/home/me/Tea Shop' && '/home/me/Tea Shop/bin/kettle' --boil "
		f">/dev/null 2>&1 # {_NAME}\n"
	)


def test_a_percent_sign_is_kept_from_cron_which_reads_it_as_a_line_break(crontab) -> None:
	name = "Tea Shop kettle: /home/me/100% Tea"
	operating_system_timer_py_module.turn_timer_on(
		name, folder=Path("/home/me/100% Tea"), command_line=["/home/me/100% Tea/bin/kettle", "--label", "%H"]
	)
	assert crontab["text"] == (
		f"{_BACKUP}* * * * * cd '/home/me/100\\% Tea' && '/home/me/100\\% Tea/bin/kettle' --label \\%H "
		">/dev/null 2>&1 # Tea Shop kettle: /home/me/100\\% Tea\n"
	)
	assert operating_system_timer_py_module.timer_is_on(name) is True
	operating_system_timer_py_module.turn_timer_off(name)
	assert crontab["text"] == _BACKUP


def test_turning_one_on_again_leaves_one(crontab) -> None:
	_turn_on()
	once = crontab["text"]
	_turn_on()
	assert crontab["text"] == once


def test_the_first_timer_of_an_account_with_no_crontab(crontab) -> None:
	crontab["text"] = ""
	assert operating_system_timer_py_module.timer_is_on(_NAME) is False
	_turn_on()
	assert operating_system_timer_py_module.timer_is_on(_NAME) is True


def test_turning_one_off_leaves_every_other_line(crontab) -> None:
	_turn_on()
	_turn_on(_OTHER)
	operating_system_timer_py_module.turn_timer_off(_NAME)
	assert operating_system_timer_py_module.timer_is_on(_NAME) is False
	assert operating_system_timer_py_module.timer_is_on(_OTHER) is True
	operating_system_timer_py_module.turn_timer_off(_OTHER)
	assert crontab["text"] == _BACKUP


@pytest.mark.parametrize("reason", ["permission denied", "no crontab for me\npermission denied"])
def test_a_refused_read_never_replaces_the_schedule(crontab, monkeypatch, reason: str) -> None:
	def _refuse(command_line: list[str], **options) -> subprocess.CompletedProcess:
		assert command_line == ["crontab", "-l"]
		return subprocess.CompletedProcess(command_line, 1, stdout="", stderr=reason)

	monkeypatch.setattr(operating_system_timer_py_module, "subprocess", SimpleNamespace(run=_refuse))
	for act in (_turn_on, operating_system_timer_py_module.turn_timer_off, operating_system_timer_py_module.timer_is_on):
		with pytest.raises(operating_system_py_module.OperatingSystemError, match="permission denied"):
			act(_NAME)
	assert crontab["text"] == _BACKUP


def test_a_refused_change_is_raised_and_the_crontab_stands(crontab) -> None:
	crontab["refuses"] = True
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="you are not allowed"):
		_turn_on()
	assert crontab["text"] == _BACKUP


def test_a_machine_whose_cron_was_never_installed_says_so(crontab, monkeypatch) -> None:
	def _missing(command_line: list[str], **options) -> subprocess.CompletedProcess:
		raise FileNotFoundError(2, "No such file or directory")

	monkeypatch.setattr(operating_system_timer_py_module, "subprocess", SimpleNamespace(run=_missing))
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="`crontab` does not run here"):
		_turn_on()


def test_windows_has_no_way_to_run_one(crontab, monkeypatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Windows OS")
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="`@Windows OS` has no way to run a timer"):
		_turn_on()
	assert crontab["text"] == _BACKUP
