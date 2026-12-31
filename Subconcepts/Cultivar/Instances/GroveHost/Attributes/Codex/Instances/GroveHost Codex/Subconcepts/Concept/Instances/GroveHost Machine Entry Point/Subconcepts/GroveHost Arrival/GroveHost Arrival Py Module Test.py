from pathlib import Path

import pytest

import py_bootstrap
import orchard_py_module
import py_cli_py_module
import grovehost_arrival_py_module


# An `@Orchard` whose `@Heirloom` holds the entry point, and a bakery in the same `@Orchard`
# that new work has just arrived in. Each `@Command - Run` is stood in for.

_SYNC = "sync_a_grovehost_machine_entry_point_py_script"
_RESTART = "restart_a_grovehost_program_py_script"
_UNIT = "grovehost-program@Bakery.service"


class _Served:
	def __init__(self, orchard: Path) -> None:
		self.heirloom = orchard_py_module.heirloom_folder(orchard)
		self.bakery = orchard_py_module.groves_folder(orchard) / "Bakery"
		self.entry_point = True
		self.unit: str | None = None
		self.started: list[str] = []
		self.fails: str | None = None
		self.running = True
		self.answering = True
		self.ran: list[str] = []
		self.ran_in: list[Path] = []

	def run_py_script(self, name: str, *, root: Path, args=()) -> dict:
		self.ran.append(" ".join([name, *args]))
		self.ran_in.append(root)
		if self.fails is not None:
			raise RuntimeError(self.fails)
		if name == _SYNC:
			return {
				"ok": True,
				"units": {"started": self.started, "restarted": []},
				"groves": [
					{"grove": self.heirloom.name, "root": str(self.heirloom), "unit": None},
					{"grove": self.bakery.name, "root": str(self.bakery), "unit": self.unit, "running": self.running, "port_answered": self.answering},
				],
			}
		return {"running": self.running}

	def address(self, *, root: Path) -> str:
		assert root == self.heirloom
		if not self.entry_point:
			raise ValueError("unfilled")
		return "localhost"

	def install(self) -> dict[str, dict]:
		return {step["step"]: step for step in grovehost_arrival_py_module.install()}


@pytest.fixture
def served(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Served:
	orchard = tmp_path / "Orchard"
	served = _Served(orchard)
	served.heirloom.mkdir(parents=True)
	served.bakery.mkdir(parents=True)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", served.bakery)
	monkeypatch.setattr(py_cli_py_module, "run_py_script", served.run_py_script)
	monkeypatch.setattr(grovehost_arrival_py_module.orchard_py_module, "orchard_place", lambda: ("inside_groves", orchard))
	monkeypatch.setattr(grovehost_arrival_py_module.py_lib_py_module, "is_work_grove", lambda: False)
	monkeypatch.setattr(grovehost_arrival_py_module.grovehost_machine_entry_point_py_module, "orchard_address", served.address)
	return served


def test_new_code_arrives_without_stopping_a_running_program(served: _Served) -> None:
	served.unit = _UNIT
	steps = served.install()
	assert served.ran == [_SYNC]
	assert served.ran_in == [served.heirloom]
	assert steps["grovehost_sites"]["state"] == "done"
	assert (steps["grovehost_program"]["state"], steps["grovehost_program"]["unit"]) == ("done", _UNIT)
	assert f'-C "{served.heirloom}"' in steps["grovehost_sites"]["command_line"]


def test_a_restart_follows_the_root_when_both_copies_have_one_name(served: _Served, monkeypatch: pytest.MonkeyPatch) -> None:
	served.bakery = served.bakery.with_name(served.heirloom.name)
	served.bakery.mkdir()
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", served.bakery)
	served.unit, served.running = _UNIT, False
	step = served.install()["grovehost_program"]
	assert served.ran == [_SYNC, f"{_RESTART} --primary-grove Subconcepts/Grove/Instances/Heirloom Grove"]
	assert served.ran_in == [served.heirloom, served.heirloom]
	assert '--primary-grove "Subconcepts/Grove/Instances/Heirloom Grove"' in step["command_line"]


def test_a_program_the_sync_just_started_is_not_restarted_again(served: _Served) -> None:
	served.unit, served.started = _UNIT, [_UNIT]
	assert served.install()["grovehost_program"]["state"] == "done"
	assert served.ran == [_SYNC]


def test_a_grove_that_runs_no_program_restarts_none(served: _Served) -> None:
	assert served.install()["grovehost_program"]["state"] == "not_needed"
	assert served.ran == [_SYNC]


def test_a_sync_that_fails_holds_the_program(served: _Served) -> None:
	served.fails = "Caddy did not reload"
	steps = served.install()
	assert (steps["grovehost_sites"]["state"], steps["grovehost_sites"]["reason"]) == ("failed", "Caddy did not reload")
	assert steps["grovehost_program"]["state"] == "held"


def test_a_listener_that_cannot_reach_the_service_reports_the_failure_without_a_restart(served: _Served) -> None:
	served.unit, served.answering = _UNIT, False
	step = served.install()["grovehost_program"]
	assert step["state"] == "failed"
	assert "did not answer" in step["reason"]
	assert served.ran == [_SYNC]


def test_a_program_that_does_not_come_back_is_said(served: _Served) -> None:
	served.unit, served.running = _UNIT, False
	step = served.install()["grovehost_program"]
	assert step["state"] == "failed"
	assert "is not running" in step["reason"]


@pytest.mark.parametrize("why", ["no entry point", "no orchard", "a work grove"])
def test_a_grove_that_is_not_served_needs_nothing(served: _Served, monkeypatch: pytest.MonkeyPatch, why: str) -> None:
	served.entry_point = why != "no entry point"
	if why == "no orchard":
		monkeypatch.setattr(grovehost_arrival_py_module.orchard_py_module, "orchard_place", lambda: ("no_orchard", None))
	monkeypatch.setattr(grovehost_arrival_py_module.py_lib_py_module, "is_work_grove", lambda: why == "a work grove")
	assert {step["state"] for step in served.install().values()} == {"not_needed"}
	assert served.ran == []
