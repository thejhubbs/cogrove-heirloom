import subprocess
import venv
from datetime import datetime
from functools import cache
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import dependency_py_module
import py_cli_py_module
import py_lib_py_module
import grovedb_connection_py_module
import grovedb_migrate_py_module
import grovedb_upsert_py_module
import grovecron_tick_py_module
import version_control_py_module

DAILY = "0 3 * * *"


@cache
def _cron_run_schema() -> dict[str, dict]:
	return grovedb_connection_py_module.collect_database_table_metadata()["cron_run"]


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch, installed_packages):
	schema = _cron_run_schema()
	monkeypatch.setattr(grovedb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "grovedb.db")
	monkeypatch.setattr(grovedb_connection_py_module, "collect_database_table_metadata", lambda: {"cron_run": schema})
	grovedb_migrate_py_module.migrate()


class Dispatch:
	def __init__(self, outcomes: dict | None = None) -> None:
		self.calls: list[str] = []
		self.outcomes = outcomes or {}

	def __call__(self, py_cli_command: str, *, args: list[str], timeout: float) -> tuple[int, str]:
		self.calls.append(py_cli_command)
		outcome = self.outcomes.get(py_cli_command, (0, ""))
		if isinstance(outcome, BaseException):
			raise outcome
		return outcome


def _sched(concept: str = "Nightly", *, expr: str = DAILY) -> grovecron_tick_py_module.Schedule:
	return grovecron_tick_py_module.Schedule(
		concept=concept, schedule=expr, py_cli_command=f"{concept.lower()}_py_script"
	)


def _tick(now: datetime, *, schedules: list, dispatch: Dispatch | None = None, **kwargs):
	dispatch = dispatch or Dispatch()
	result = grovecron_tick_py_module.tick(
		now_function=lambda: now, dispatch_function=dispatch, schedules=schedules, **kwargs
	)
	return result, dispatch


def _row(concept: str = "Nightly") -> dict:
	return grovecron_tick_py_module.run_rows()[concept]


def _seed(concept: str = "Nightly", **values) -> None:
	grovedb_upsert_py_module.upsert(
		database_table="cron_run", key="concept", row_dict={"concept": concept, **values}
	)


def _outcomes(result: dict) -> list[str]:
	return [r["outcome"] for r in result["results"]]


def test_a_tick_cannot_dispatch_while_the_packages_change(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	dispatch = Dispatch()
	with dependency_py_module.changing_packages(tmp_path):
		with pytest.raises(dependency_py_module.DependencyError, match="changing"):
			_tick(datetime(2026, 10, 30, 9, 0), schedules=[_sched()], dispatch=dispatch)
	assert dispatch.calls == []


# `@GroveCron Tick Standard - Job Environment`
def test_an_install_waits_for_the_job_that_is_running(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(dependency_py_module, "_CHANGE_SECONDS", 0)

	def install(py_cli_command: str, *, args: list[str], timeout: float) -> tuple[int, str]:
		with dependency_py_module.changing_packages(tmp_path):
			return 0, ""

	result, _ = _tick(datetime(2026, 10, 30, 9, 0), schedules=[_sched()], dispatch=install)
	assert "still in use" in result["results"][0]["error"]


def test_a_schedule_that_never_fired_fires_on_its_first_tick() -> None:
	result, dispatch = _tick(datetime(2026, 10, 30, 9, 0), schedules=[_sched()])
	assert dispatch.calls == ["nightly_py_script"]
	row = _row()
	assert (row["last_fired_at"], row["last_status"]) == ("2026-10-30T09:00:00", "success")


def test_downtime_collapses_into_one_catch_up_fire() -> None:
	_seed(last_fired_at="2026-10-27T03:00:00", last_status="success")
	first, dispatch = _tick(datetime(2026, 10, 30, 9, 0), schedules=[_sched()])
	second, _ = _tick(datetime(2026, 10, 30, 9, 1), schedules=[_sched()], dispatch=dispatch)
	assert _outcomes(first) == ["success"]
	assert _outcomes(second) == ["not-due"]
	assert len(dispatch.calls) == 1


def test_waits_for_the_next_scheduled_instant() -> None:
	_seed(last_fired_at="2026-10-30T03:00:05", last_status="success")
	before, _ = _tick(datetime(2026, 10, 31, 2, 59, 59), schedules=[_sched()])
	on_time, _ = _tick(datetime(2026, 10, 31, 3, 0, 0), schedules=[_sched()])
	assert _outcomes(before) == ["not-due"]
	assert _outcomes(on_time) == ["success"]


def test_a_live_running_lock_is_respected() -> None:
	_seed(last_fired_at="2026-10-29T03:00:00", last_status="running")
	result, dispatch = _tick(datetime(2026, 10, 29, 3, 30), schedules=[_sched()])
	assert _outcomes(result) == ["running"]
	assert dispatch.calls == []


def test_an_abandoned_lock_is_released_as_an_error_without_refiring() -> None:
	_seed(last_fired_at="2026-10-30T03:00:00", last_status="running")
	result, dispatch = _tick(datetime(2026, 10, 30, 5, 0), schedules=[_sched()])
	assert _outcomes(result) == ["not-due"]
	assert dispatch.calls == []
	row = _row()
	assert row["last_status"] == "error"
	assert row["last_error"].startswith("Abandoned")


def test_an_abandoned_lock_from_an_earlier_instant_still_lets_today_fire() -> None:
	_seed(last_fired_at="2026-10-29T03:00:00", last_status="running")
	result, _ = _tick(datetime(2026, 10, 30, 9, 0), schedules=[_sched()])
	assert _outcomes(result) == ["success"]


def test_a_job_past_the_timeout_is_written_as_an_error() -> None:
	dispatch = Dispatch({"nightly_py_script": subprocess.TimeoutExpired("job", 5)})
	_tick(datetime(2026, 10, 30, 9, 0), schedules=[_sched()], dispatch=dispatch, timeout_seconds=5)
	row = _row()
	assert (row["last_status"], row["last_error"]) == ("error", "Timed out after 5 seconds.")


def test_one_failing_schedule_does_not_block_the_others() -> None:
	dispatch = Dispatch(
		{
			"crashes_py_script": RuntimeError("boom"),
			"fails_py_script": (1, '{"error": "disk full"}'),
		}
	)
	schedules = [_sched("Crashes"), _sched("Fails"), _sched("Works")]
	result, _ = _tick(datetime(2026, 10, 30, 9, 0), schedules=schedules, dispatch=dispatch)
	assert _outcomes(result) == ["error", "error", "success"]
	assert _row("Crashes")["last_error"] == "boom"
	assert "disk full" in _row("Fails")["last_error"]
	assert _row("Works")["last_error"] is None


def test_a_claim_loses_to_a_tick_that_fired_first() -> None:
	_seed(last_fired_at="2026-10-29T03:00:00", last_status="success")
	seen = _row()
	_seed(last_fired_at="2026-10-30T03:00:00", last_status="success")
	dispatch = Dispatch()
	result = grovecron_tick_py_module._evaluate_one(
		_sched(),
		now=datetime(2026, 10, 30, 3, 0, 1),
		row=seen,
		dispatch_function=dispatch,
		timeout_seconds=60,
	)
	assert result["outcome"] == "claimed-elsewhere"
	assert dispatch.calls == []


def test_the_tick_row_keeps_the_newest_start() -> None:
	_tick(datetime(2026, 10, 30, 9, 1), schedules=[])
	grovecron_tick_py_module._write_tick(datetime(2026, 10, 30, 9, 0), duration_ms=61_000, error=None)
	row = _row("__tick__")
	assert (row["last_fired_at"], row["last_status"]) == ("2026-10-30T09:01:00", "success")


def test_a_failed_discovery_is_written_on_the_tick_row(monkeypatch) -> None:
	def broken():
		raise RuntimeError("probe failed")

	monkeypatch.setattr(grovecron_tick_py_module, "discover_schedules", broken)
	with pytest.raises(RuntimeError):
		grovecron_tick_py_module.tick(now_function=lambda: datetime(2026, 10, 30, 9, 0), dispatch_function=Dispatch())
	row = _row("__tick__")
	assert (row["last_status"], row["last_error"]) == ("error", "probe failed")


def test_a_job_runs_with_the_login_shell_path(monkeypatch) -> None:
	seen: dict[str, object] = {}

	def run(name, **kwargs):
		seen.update(kwargs)
		return subprocess.CompletedProcess([name], 7, stdout="out", stderr="err")

	monkeypatch.setattr(py_cli_py_module, "run_command", run)
	monkeypatch.setattr(grovecron_tick_py_module, "_login_path", lambda: "/home/me/.local/bin:/usr/bin")
	assert grovecron_tick_py_module.default_dispatch("some_py_script", args=["two words"], timeout=5) == (7, "outerr")
	assert seen["path"] == "/home/me/.local/bin:/usr/bin"
	assert (seen["root"], seen["args"], seen["timeout"]) == (py_bootstrap.GROVE_FOLDER_ROOT, ["two words"], 5)
	monkeypatch.setattr(grovecron_tick_py_module, "_login_path", lambda: None)
	grovecron_tick_py_module.default_dispatch("some_py_script", args=[], timeout=5)
	assert seen["path"] is None


def test_a_job_uses_the_commit_made_after_the_tick_began(test_grove: Path, monkeypatch) -> None:
	venv.EnvBuilder(symlinks=True).create(test_grove / ".venv")
	source = py_lib_py_module.CommittedFiles()
	script = source.named("Assemble Files Py Script.py")
	script.write_text(
		"import py_bootstrap\nprint(py_bootstrap.CALL_COMMIT)\n",
		encoding="utf-8",
	)
	next_commit = version_control_py_module.commit_paths([py_lib_py_module.grove_path(script)], message="Change the job")
	script.unlink()
	(test_grove / "py_entry.py").unlink()
	monkeypatch.setattr(grovecron_tick_py_module, "_login_path", lambda: None)
	monkeypatch.setattr(py_bootstrap, "CALL_COMMIT", source.commit)
	result = grovecron_tick_py_module.default_dispatch("assemble_files_py_script", args=[], timeout=30)
	assert result == (0, next_commit + "\n")
	assert py_lib_py_module.CommittedFiles().commit == source.commit
	assert not any((test_grove / ".cache/pycli").iterdir())


def _login_shell_is_sh(monkeypatch: pytest.MonkeyPatch, *, home) -> None:
	monkeypatch.setattr(grovecron_tick_py_module.pwd, "getpwuid", lambda uid: SimpleNamespace(pw_shell="/bin/sh"))
	monkeypatch.setenv("HOME", str(home))


def test_the_login_path_is_the_one_the_profile_sets(tmp_path, monkeypatch) -> None:
	# A profile that prints must not leak into the `PATH`.
	(tmp_path / ".profile").write_text(
		'echo "Welcome back"\nprintf "no newline"\nPATH="/opt/tool/bin:$PATH"\n',
		encoding="utf-8",
	)
	_login_shell_is_sh(monkeypatch, home=tmp_path)
	monkeypatch.setenv("PATH", "/usr/bin:/bin")
	path = grovecron_tick_py_module._login_path() or ""
	# The `@Machine` orders the rest: a Mac puts folders of its own ahead of `/usr/bin`.
	assert path.split(":")[0] == "/opt/tool/bin"
	assert "Welcome back" not in path
	assert "no newline" not in path


@pytest.mark.parametrize(
	"failure",
	[FileNotFoundError("no such shell"), subprocess.TimeoutExpired("sh", 10)],
)
def test_a_login_shell_that_fails_gives_no_path(monkeypatch, failure: Exception) -> None:
	def broken(cmd, **kwargs):
		raise failure

	monkeypatch.setattr(grovecron_tick_py_module.subprocess, "run", broken)
	assert grovecron_tick_py_module._login_path() is None


_SCHEDULE_TEXT = """# Nightly Cron Schedule

---

## `@Nightly` Cron Schedule

### schedule

{schedule}

### py_cli_command

{py_cli_command}

### args

--keep 3

### enabled

{enabled}
"""


def test_the_time_a_job_is_due_changes_when_the_schedule_is_committed(test_grove: Path) -> None:
	folder = next(test_grove.rglob("GroveCron Tick.mdai")).parent
	path = folder / "GroveCron Tick Cron Schedule.mdai"
	rel = path.relative_to(test_grove).as_posix()
	path.write_text(
		"# GroveCron Tick Cron Schedule\n\n---\n\n## `@GroveCron Tick` Cron Schedule\n\n"
		"### schedule\n\n* * * * *\n\n### py_cli_command\n\ncheck_time_py_script\n"
	)
	version_control_py_module.commit_paths([rel], message="Check every minute")

	def due() -> bool:
		schedules, _ = grovecron_tick_py_module.discover_schedules()
		job = next(s for s in schedules if s.concept == "GroveCron Tick")
		return grovecron_tick_py_module.is_due(
			job.schedule, now=datetime(2026, 11, 10, 11, 2), last_fired_at=datetime(2026, 11, 10, 11, 1)
		)

	assert due()
	path.write_text(path.read_text().replace("* * * * *", "*/5 * * * *"))
	assert due()
	version_control_py_module.commit_paths([rel], message="Check every five minutes")
	assert not due()


def test_a_schedule_file_parses() -> None:
	text = _SCHEDULE_TEXT.format(schedule=DAILY, py_cli_command="nightly_py_script", enabled="true")
	sched = grovecron_tick_py_module._parse_schedule("Nightly", text=text)
	assert (sched.schedule, sched.py_cli_command, sched.args, sched.enabled) == (
		DAILY, "nightly_py_script", ["--keep", "3"], True,
	)


@pytest.mark.parametrize(
	("fields", "problem"),
	[
		({"schedule": "every day", "py_cli_command": "x", "enabled": "true"}, "not a valid"),
		({"schedule": "0 0 3 * * *", "py_cli_command": "x", "enabled": "true"}, "not a valid"),
		({"schedule": "@daily", "py_cli_command": "x", "enabled": "true"}, "not a valid"),
		({"schedule": DAILY, "py_cli_command": "", "enabled": "true"}, "py_cli_command is empty"),
		({"schedule": DAILY, "py_cli_command": "x", "enabled": "ture"}, "enabled must be"),
	],
)
def test_a_broken_schedule_file_names_its_problem(fields: dict, problem: str) -> None:
	with pytest.raises(ValueError, match=problem):
		grovecron_tick_py_module._parse_schedule("Nightly", text=_SCHEDULE_TEXT.format(**fields))
