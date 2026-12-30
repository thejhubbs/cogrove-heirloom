from datetime import datetime, timedelta
from typing import Callable

import grovecron_switch_py_module
import grovecron_tick_py_module
import py_lib_py_module
import py_py_module
import install_dependencies_py_module

# A tick starts every minute while the switch is on; tolerate a missed one.
_ALIVE_WITHIN = timedelta(minutes=3)
_OVERDUE_AFTER = timedelta(minutes=2)
_DETAIL_CHARS = 200

# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _gather(
	*,
	schedules: list[grovecron_tick_py_module.Schedule] | None,
	invalid: list[dict] | None,
	now_function: grovecron_tick_py_module.NowFunction,
) -> tuple[list, list[dict], datetime, dict[str, dict]]:
	if schedules is None:
		schedules, invalid = grovecron_tick_py_module.discover_schedules()
	return schedules, invalid or [], now_function(), grovecron_tick_py_module.run_rows()


def _is_alive(tick_row: dict | None, *, now: datetime) -> bool:
	last_tick_at = grovecron_tick_py_module.parse_iso(tick_row["last_fired_at"]) if tick_row else None
	return last_tick_at is not None and now - last_tick_at <= _ALIVE_WITHIN


def _schedule_row(sched, *, run: dict | None, now: datetime) -> dict:
	run = run or {}
	last_fired = grovecron_tick_py_module.parse_iso(run.get("last_fired_at"))
	running = run.get("last_status") == grovecron_tick_py_module.STATUS_RUNNING
	overdue = (
		sched.enabled
		and not running
		and grovecron_tick_py_module.is_due(sched.schedule, now=now, last_fired_at=last_fired)
		and now - grovecron_tick_py_module.latest_instant(sched.schedule, now=now) >= _OVERDUE_AFTER
	)
	return {
		"concept": sched.concept,
		"schedule": sched.schedule,
		"enabled": sched.enabled,
		"last_fired_at": run.get("last_fired_at"),
		"last_status": run.get("last_status"),
		"last_duration_ms": run.get("last_duration_ms"),
		"last_error": run.get("last_error"),
		"stale_lock": grovecron_tick_py_module.is_stale(run, now=now, timeout_seconds=grovecron_tick_py_module.JOB_TIMEOUT_SECONDS),
		"overdue": overdue,
	}


@install_dependencies_py_module.using_packages(packages=py_py_module.PACKAGES)
def status(
	*,
	schedules: list[grovecron_tick_py_module.Schedule] | None = None,
	invalid: list[dict] | None = None,
	now_function: grovecron_tick_py_module.NowFunction = grovecron_tick_py_module.default_now,
	switch_function: Callable[[], dict] = grovecron_switch_py_module.switch_state,
) -> dict:
	schedules, invalid, now, rows = _gather(schedules=schedules, invalid=invalid, now_function=now_function)
	tick_row = rows.get(grovecron_tick_py_module.TICK_ROW_KEY)

	return {
		"switch": switch_function(),
		"alive": _is_alive(tick_row, now=now),
		"last_tick": None if tick_row is None else {
			"at": tick_row["last_fired_at"],
			"status": tick_row["last_status"],
			"duration_ms": tick_row["last_duration_ms"],
			"error": tick_row["last_error"],
		},
		"schedule_count": len(schedules),
		"schedules": [
			_schedule_row(sched, run=rows.get(sched.concept), now=now) for sched in schedules
		],
		"invalid": invalid,
	}

# ---------------------------------------------------------------------------
# Problems
# ---------------------------------------------------------------------------

def _detail(text: str | None) -> str:
	# Job output ends in its error: the JSON `error` line, or a traceback's last line.
	lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
	return lines[-1][:_DETAIL_CHARS] if lines else "no detail was written"


def _ticking_problems(
	tick_row: dict | None,
	*,
	enabled_count: int,
	switch_function: Callable[[], dict],
) -> list[str]:
	# Only reached when ticks have stopped: asking the `@Operating System` is the
	# slow part, and arriving ticks already show the switch is on.
	if switch_function()["on"]:
		if tick_row is None:
			return ["`@GroveCron`: the switch is on, but no tick has ever run."]
		return [f"`@GroveCron`: the switch is on, but no tick has started since {tick_row['last_fired_at']}."]
	# The switch of a `@Work Grove` is rightly off: the `@Grove` it sits in runs each schedule.
	if enabled_count == 0 or py_lib_py_module.is_work_grove():
		return []
	noun = "schedule" if enabled_count == 1 else "schedules"
	return [
		f"`@GroveCron`: the switch is off, so {enabled_count} enabled {noun} will not run. "
		"Turning it on is `@The User`'s call: `pycli grovecron_switch_py_script on`."
	]


def _schedule_problem(row: dict, *, alive: bool) -> str | None:
	name = f"`@{row['concept']}`"
	if row["stale_lock"]:
		return f"`@GroveCron`: {name} has been running since {row['last_fired_at']}, past its job timeout."
	if row["last_status"] == grovecron_tick_py_module.STATUS_ERROR:
		return f"`@GroveCron`: {name} failed at {row['last_fired_at']}: {_detail(row['last_error'])}"
	# Without arriving ticks every schedule is overdue; the ticking problem says so once.
	if alive and row["overdue"]:
		return f"`@GroveCron`: {name} is overdue: ticks are arriving, but its last scheduled run has not fired."
	return None


@install_dependencies_py_module.using_packages(packages=py_py_module.PACKAGES)
def problems(
	*,
	schedules: list[grovecron_tick_py_module.Schedule] | None = None,
	invalid: list[dict] | None = None,
	now_function: grovecron_tick_py_module.NowFunction = grovecron_tick_py_module.default_now,
	switch_function: Callable[[], dict] = grovecron_switch_py_module.switch_state,
) -> list[str]:
	schedules, invalid, now, rows = _gather(schedules=schedules, invalid=invalid, now_function=now_function)
	tick_row = rows.get(grovecron_tick_py_module.TICK_ROW_KEY)
	alive = _is_alive(tick_row, now=now)
	enabled = [sched for sched in schedules if sched.enabled]

	found = [
		f"`@GroveCron`: `{item['path']}` does not parse: {item['problem']}" for item in invalid
	]
	if not alive:
		found += _ticking_problems(tick_row, enabled_count=len(enabled), switch_function=switch_function)
	if tick_row and tick_row["last_status"] == grovecron_tick_py_module.STATUS_ERROR:
		found.append(f"`@GroveCron`: the last tick failed: {_detail(tick_row['last_error'])}")
	for sched in enabled:
		problem = _schedule_problem(
			_schedule_row(sched, run=rows.get(sched.concept), now=now), alive=alive
		)
		if problem:
			found.append(problem)
	return found
