from datetime import datetime
from functools import cache

import pytest

import localdb_connection_py_module
import localdb_migrate_py_module
import localdb_upsert_py_module
import local_cron_status_py_module
import local_cron_tick_py_module

NOW = datetime(2026, 10, 30, 9, 0)
SWITCH = {"on": True, "name": "test", "state": "Ready"}


@cache
def _cron_run_schema() -> dict[str, dict]:
	return localdb_connection_py_module.collect_database_table_metadata()["cron_run"]


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch, installed_packages):
	schema = _cron_run_schema()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	monkeypatch.setattr(localdb_connection_py_module, "collect_database_table_metadata", lambda: {"cron_run": schema})
	localdb_migrate_py_module.migrate()


def _seed(concept: str, *, values: dict) -> None:
	localdb_upsert_py_module.upsert(
		database_table="cron_run", key="concept", row_dict={"concept": concept, **values}
	)


def _sched(concept: str) -> local_cron_tick_py_module.Schedule:
	return local_cron_tick_py_module.Schedule(concept=concept, schedule="0 3 * * *", py_cli_command="x")


def _status(schedules: list, *, invalid: list | None = None) -> dict:
	return local_cron_status_py_module.status(
		schedules=schedules, invalid=invalid, now_function=lambda: NOW, switch_function=lambda: SWITCH
	)


def _by_concept(result: dict) -> dict[str, dict]:
	return {row["concept"]: row for row in result["schedules"]}


def test_reports_overdue_and_stuck_schedules() -> None:
	_seed("Done", values={"last_fired_at": "2026-10-30T03:00:00", "last_status": "success"})
	_seed("Stuck", values={"last_fired_at": "2026-10-30T03:00:00", "last_status": "running"})
	rows = _by_concept(_status([_sched("Never"), _sched("Done"), _sched("Stuck")]))
	assert (rows["Never"]["overdue"], rows["Never"]["stale_lock"]) == (True, False)
	assert (rows["Done"]["overdue"], rows["Done"]["stale_lock"]) == (False, False)
	assert (rows["Stuck"]["overdue"], rows["Stuck"]["stale_lock"]) == (False, True)


def test_alive_follows_the_last_tick() -> None:
	assert _status([])["alive"] is False
	local_cron_tick_py_module._write_tick(datetime(2026, 10, 30, 8, 59), duration_ms=900, error=None)
	result = _status([])
	assert result["alive"] is True
	assert result["last_tick"]["at"] == "2026-10-30T08:59:00"
	local_cron_tick_py_module._write_tick(datetime(2026, 10, 30, 9, 0), duration_ms=900, error=None)
	assert local_cron_status_py_module.status(
		schedules=[], now_function=lambda: datetime(2026, 10, 30, 9, 10), switch_function=lambda: SWITCH
	)["alive"] is False


def test_passes_through_the_switch_and_broken_schedule_files() -> None:
	broken = [{"concept": "Typo", "path": "Typo Cron Schedule.mdai", "problem": "py_cli_command is empty."}]
	result = _status([], invalid=broken)
	assert result["switch"] == SWITCH
	assert result["invalid"] == broken


def _problems(schedules: list, *, invalid: list | None = None, switch: dict | None = None) -> list[str]:
	def switch_function() -> dict:
		if switch is None:
			raise AssertionError("the switch was asked while ticks are arriving")
		return switch

	return local_cron_status_py_module.problems(
		schedules=schedules, invalid=invalid, now_function=lambda: NOW, switch_function=switch_function
	)


def _ticking() -> None:
	local_cron_tick_py_module._write_tick(datetime(2026, 10, 30, 8, 59), duration_ms=900, error=None)


def test_both_readings_need_the_packages_in_place(tmp_path, monkeypatch) -> None:
	import py_bootstrap
	import install_dependencies_py_module

	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	with install_dependencies_py_module.changing_packages(tmp_path):
		for read in (_status, _problems):
			with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="changing"):
				read([])


def test_a_healthy_grove_has_no_problems_and_never_asks_the_switch() -> None:
	_ticking()
	_seed("Done", values={"last_fired_at": "2026-10-30T03:00:00", "last_status": "success"})
	assert _problems([_sched("Done")]) == []


def test_stopped_ticks_are_one_problem_not_an_overdue_flag_each() -> None:
	assert _problems([_sched("Never"), _sched("Also Never")], switch=SWITCH) == [
		"`@Local Cron`: the switch is on, but no tick has ever run.",
	]


OFF = {**SWITCH, "on": False, "state": "Missing"}


def _in_work_grove(monkeypatch: pytest.MonkeyPatch, *, answer: bool) -> None:
	monkeypatch.setattr(local_cron_status_py_module.py_lib_py_module, "is_work_grove", lambda **_: answer)


def test_an_off_switch_matters_only_while_an_enabled_schedule_waits(monkeypatch) -> None:
	_in_work_grove(monkeypatch, answer=False)
	waiting = _problems([_sched("Never")], switch=OFF)
	assert len(waiting) == 1
	assert "the switch is off, so 1 enabled schedule will not run" in waiting[0]
	paused = local_cron_tick_py_module.Schedule(concept="Paused", schedule="0 3 * * *", py_cli_command="x", enabled=False)
	assert _problems([paused], switch=OFF) == []


def test_an_off_switch_is_no_problem_in_a_work_grove(monkeypatch) -> None:
	_in_work_grove(monkeypatch, answer=True)
	assert _problems([_sched("Never")], switch=OFF) == []


def test_failed_stuck_and_overdue_schedules_are_named() -> None:
	_ticking()
	_seed(
		"Fails",
		values={
			"last_fired_at": "2026-10-30T03:00:00",
			"last_status": "error",
			"last_error": "Traceback (most recent call last):\n  ...\nRuntimeError: disk full",
		},
	)
	_seed("Stuck", values={"last_fired_at": "2026-10-30T03:00:00", "last_status": "running"})
	assert _problems([_sched("Fails"), _sched("Stuck"), _sched("Never")]) == [
		"`@Local Cron`: `@Fails` failed at 2026-10-30T03:00:00: RuntimeError: disk full",
		"`@Local Cron`: `@Stuck` has been running since 2026-10-30T03:00:00, past its job timeout.",
		"`@Local Cron`: `@Never` is overdue: ticks are arriving, but its last scheduled run has not fired.",
	]


def test_broken_schedule_files_and_a_failed_tick_are_reported() -> None:
	local_cron_tick_py_module._write_tick(datetime(2026, 10, 30, 8, 59), duration_ms=900, error="probe failed")
	broken = [{"concept": "Typo", "path": "Typo Cron Schedule.mdai", "problem": "py_cli_command is empty."}]
	assert _problems([], invalid=broken) == [
		"`@Local Cron`: `Typo Cron Schedule.mdai` does not parse: py_cli_command is empty.",
		"`@Local Cron`: the last tick failed: probe failed",
	]
