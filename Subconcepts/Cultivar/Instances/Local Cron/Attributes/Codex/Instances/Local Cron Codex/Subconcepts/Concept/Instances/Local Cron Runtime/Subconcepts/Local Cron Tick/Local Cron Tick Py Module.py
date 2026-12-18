import os
import pwd
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Protocol

from croniter import croniter

import py_bootstrap

from concept_reference_py_module import CONCEPT_REFERENCE_RE
from mdai_file_py_module import MdaiFile
import system_probe_py_module

import localdb_get_list_py_module
import localdb_update_py_module
import localdb_upsert_py_module

# ---------------------------------------------------------------------------
# Contract constants
# ---------------------------------------------------------------------------

_CRON_RUN_DATABASE_TABLE = "cron_run"
TICK_ROW_KEY = "__tick__"
_FACET_SLUG = "cron_schedule"

# last_status vocabulary (see `@Cron Run LocalDb Table`).
_STATUS_SUCCESS = "success"
STATUS_ERROR = "error"
STATUS_RUNNING = "running"

JOB_TIMEOUT_SECONDS = 3600
_LOGIN_PATH_TIMEOUT_SECONDS = 10
# The owning tick kills its job at the timeout and writes the outcome, so a
# `running` row older than timeout + grace has no owner left.
_STALE_GRACE_SECONDS = 300
_ERROR_TAIL_CHARS = 2000
_ABANDONED_ERROR = (
	"Abandoned: no outcome was written within the job timeout, so the tick "
	"that fired it stopped before finishing."
)

# ---------------------------------------------------------------------------
# `Schedule` + `@Cron Schedule` parsing
# ---------------------------------------------------------------------------

@dataclass
class Schedule:
	concept: str
	schedule: str
	py_cli_command: str
	args: list[str] = field(default_factory=list)
	enabled: bool = True

_SCHEDULE_FIELDS = ("schedule", "py_cli_command", "args", "enabled")


def _parse_cron_schedule(text: str) -> dict[str, str] | None:
	doc = MdaiFile.from_text(text)
	schedule = next(
		(
			mdai_body_section
			for mdai_body_section in doc.mdai_body_sections
			if CONCEPT_REFERENCE_RE.sub(r"\1", mdai_body_section.mdai_heading).strip().endswith("Cron Schedule")
		),
		None,
	)
	if schedule is None:
		return None
	fields: dict[str, str] = {}
	for name in _SCHEDULE_FIELDS:
		mdai_heading_node = schedule.get_mdai_heading(name, required=False)
		if mdai_heading_node is None:
			continue
		fields[name] = mdai_heading_node.mdai_heading_body_text.strip().strip("`").strip()
	return fields

def _parse_enabled(raw: str) -> bool:
	value = raw.strip().lower()
	if value in ("", "true"):
		return True
	if value == "false":
		return False
	raise ValueError(f"enabled must be `true` or `false`, not {raw.strip()!r}.")

def _parse_schedule(concept: str, *, text: str) -> Schedule:
	fields = _parse_cron_schedule(text)
	if fields is None:
		raise ValueError("No H2 ending in `Cron Schedule`.")
	schedule_expr = fields.get("schedule", "").strip()
	py_cli_command = fields.get("py_cli_command", "").strip()
	if not schedule_expr:
		raise ValueError("schedule is empty.")
	# croniter also accepts a sixth (seconds) field and aliases such as @daily,
	# which run differently from the five fields `@Cron Schedule` promises.
	if len(schedule_expr.split()) != 5 or not croniter.is_valid(schedule_expr):
		raise ValueError(f"{schedule_expr!r} is not a valid 5-field cron expression.")
	if not py_cli_command:
		raise ValueError("py_cli_command is empty.")
	args_raw = fields.get("args", "").strip()
	return Schedule(
		concept=concept,
		schedule=schedule_expr,
		py_cli_command=py_cli_command,
		args=args_raw.split() if args_raw else [],
		enabled=_parse_enabled(fields.get("enabled", "")),
	)

# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def discover_schedules() -> tuple[list[Schedule], list[dict]]:
	# Every `@Concept Kind` — schedules live on each `@Instance`, `@Workflow`, and
	# subconcepts (e.g. LocalDb Data Backup).
	payload = system_probe_py_module.probe_system(
		facet=[_FACET_SLUG],
	)
	schedules: list[Schedule] = []
	invalid: list[dict] = []
	for system_probe_record in payload["system_probe_records"]:
		concept = system_probe_record.get("concept")
		problem = system_probe_record.get("structural_error")
		if not problem and not concept:
			problem = "No owning `@Concept`."
		if not problem:
			try:
				text = (py_bootstrap.GROVE_FOLDER_ROOT / system_probe_record["path"]).read_text(encoding="utf-8")
				schedules.append(_parse_schedule(concept, text=text))
				continue
			except (OSError, ValueError) as exc:
				problem = str(exc)
		invalid.append({"concept": concept, "path": system_probe_record["path"], "problem": problem})
	return schedules, invalid

# ---------------------------------------------------------------------------
# Clock + dispatch seams
# ---------------------------------------------------------------------------

NowFunction = Callable[[], datetime]
# (py_cli_command, args, timeout_seconds) -> (return code, combined output)
class DispatchFunction(Protocol):
	def __call__(self, py_cli_command: str, *, args: list[str], timeout: float) -> tuple[int, str]: ...

def default_now() -> datetime:
	return datetime.now()

def _login_path() -> str | None:
	# cron starts a tick with a bare `PATH`. The login shell of `@The User` reads
	# their profile, so its `PATH` finds a `@Command` installed under their home.
	shell = pwd.getpwuid(os.getuid()).pw_shell
	try:
		result = subprocess.run(
			# A profile may print, and the newline keeps that off the `PATH`.
			[shell, "-lc", "printf '\\n%s' \"$PATH\""],
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			stdin=subprocess.DEVNULL,
			timeout=_LOGIN_PATH_TIMEOUT_SECONDS,
		)
	except (OSError, subprocess.TimeoutExpired):
		return None
	return result.stdout.rpartition("\n")[2].strip() or None

def _job_environment() -> dict[str, str] | None:
	# A shell that gives no `PATH` leaves a job the tick's own.
	path = _login_path()
	return {**os.environ, "PATH": path} if path else None

def default_dispatch(py_cli_command: str, *, args: list[str], timeout: float) -> tuple[int, str]:
	result = subprocess.run(
		[
			sys.executable,
			str(py_bootstrap.GROVE_FOLDER_ROOT / "py_entry.py"),
			py_cli_command,
			*args,
		],
		capture_output=True,
		text=True,
		encoding="utf-8",
		errors="replace",
		stdin=subprocess.DEVNULL,
		timeout=timeout,
		env=_job_environment(),
	)
	return result.returncode, (result.stdout or "") + (result.stderr or "")

# ---------------------------------------------------------------------------
# cron_run row access
# ---------------------------------------------------------------------------

def run_rows() -> dict[str, dict]:
	rows = localdb_get_list_py_module.get_list(database_table=_CRON_RUN_DATABASE_TABLE, limit=0)
	return {row["concept"]: row for row in rows}

def _claim_row(
	concept: str,
	*,
	values: dict[str, object],
	where_sql: str,
	where_params: list,
) -> bool:
	# Each write holds LocalDb's write lock from check to write, so two ticks
	# racing on one row cannot both pass the condition.
	return localdb_upsert_py_module.upsert(
		database_table=_CRON_RUN_DATABASE_TABLE,
		key="concept",
		row_dict={"concept": concept, **values},
		where_sql=where_sql,
		where_params=where_params,
	)

def _update_row(concept: str, *, values: dict[str, object], filter: dict | None = None) -> None:
	localdb_update_py_module.update_matching(
		database_table=_CRON_RUN_DATABASE_TABLE,
		filter={"concept": concept, **(filter or {})},
		row_dict=values,
	)

def _iso(dt: datetime) -> str:
	return dt.isoformat(timespec="seconds")

def parse_iso(value: str | None) -> datetime | None:
	if not value:
		return None
	try:
		return datetime.fromisoformat(value)
	except ValueError:
		return None

def _tail(text: str) -> str:
	return text.strip()[-_ERROR_TAIL_CHARS:]

# ---------------------------------------------------------------------------
# Due evaluation
# ---------------------------------------------------------------------------

def latest_instant(expr: str, *, now: datetime) -> datetime:
	# croniter's get_prev excludes its start instant, so start just past `now`.
	start = now.replace(microsecond=0) + timedelta(seconds=1)
	return croniter(expr, start).get_prev(datetime)

def is_due(expr: str, *, now: datetime, last_fired_at: datetime | None) -> bool:
	return last_fired_at is None or latest_instant(expr, now=now) > last_fired_at

def is_stale(row: dict, *, now: datetime, timeout_seconds: float) -> bool:
	if row.get("last_status") != STATUS_RUNNING:
		return False
	fired_at = parse_iso(row.get("last_fired_at"))
	stale_before = now - timedelta(seconds=timeout_seconds + _STALE_GRACE_SECONDS)
	return fired_at is None or fired_at < stale_before

# ---------------------------------------------------------------------------
# tick
# ---------------------------------------------------------------------------

def _evaluate_one(
	sched: Schedule,
	*,
	now: datetime,
	row: dict | None,
	dispatch_function: DispatchFunction,
	timeout_seconds: float,
) -> dict:
	base = {"concept": sched.concept, "py_cli_command": sched.py_cli_command}
	if not sched.enabled:
		return {**base, "outcome": "disabled"}

	seen_fired_at = row.get("last_fired_at") if row else None
	if row is not None and row.get("last_status") == STATUS_RUNNING:
		if not is_stale(row, now=now, timeout_seconds=timeout_seconds):
			return {**base, "outcome": "running"}
		_update_row(
			sched.concept,
			values={"last_status": STATUS_ERROR, "last_error": _ABANDONED_ERROR},
			filter={"last_status": STATUS_RUNNING, "last_fired_at": seen_fired_at},
		)

	if not is_due(sched.schedule, now=now, last_fired_at=parse_iso(seen_fired_at)):
		return {**base, "outcome": "not-due"}

	# Compare-and-set on the fire this tick saw: a concurrent tick that fired
	# this schedule in the meantime makes the claim lose.
	claimed = _claim_row(
		sched.concept,
		values={
			"last_fired_at": _iso(now),
			"last_status": STATUS_RUNNING,
			"last_duration_ms": None,
			"last_error": None,
		},
		where_sql="last_fired_at IS ? AND last_status IS NOT ?",
		where_params=[seen_fired_at, STATUS_RUNNING],
	)
	if not claimed:
		return {**base, "outcome": "claimed-elsewhere"}

	start = time.monotonic()
	return_code: int | None = None
	try:
		return_code, output = dispatch_function(sched.py_cli_command, args=sched.args, timeout=timeout_seconds)
		status = _STATUS_SUCCESS if return_code == 0 else STATUS_ERROR
		error = None if return_code == 0 else _tail(output) or f"Exit code {return_code}."
	except subprocess.TimeoutExpired:
		status = STATUS_ERROR
		error = f"Timed out after {timeout_seconds:g} seconds."
	except Exception as exc:
		status = STATUS_ERROR
		error = str(exc) or type(exc).__name__
	duration_ms = int((time.monotonic() - start) * 1000)

	_update_row(
		sched.concept,
		values={"last_status": status, "last_duration_ms": duration_ms, "last_error": error},
	)
	result = {**base, "outcome": status, "return_code": return_code}
	return {**result, "error": error} if error else result

def _write_tick(started_at: datetime, *, duration_ms: int, error: str | None) -> None:
	stamp = _iso(started_at)
	# Ticks overlap while a long job runs; the newest start wins.
	_claim_row(
		TICK_ROW_KEY,
		values={
			"last_fired_at": stamp,
			"last_status": STATUS_ERROR if error else _STATUS_SUCCESS,
			"last_duration_ms": duration_ms,
			"last_error": error,
		},
		where_sql="last_fired_at IS NULL OR last_fired_at <= ?",
		where_params=[stamp],
	)

def _run_tick(
	*,
	now: datetime,
	dispatch_function: DispatchFunction,
	schedules: list[Schedule] | None,
	timeout_seconds: float,
) -> dict:
	invalid: list[dict] = []
	if schedules is None:
		schedules, invalid = discover_schedules()
	rows = run_rows()
	results = []
	for sched in schedules:
		try:
			results.append(
				_evaluate_one(
					sched,
					now=now,
					row=rows.get(sched.concept),
					dispatch_function=dispatch_function,
					timeout_seconds=timeout_seconds,
				)
			)
		except Exception as exc:
			results.append(
				{
					"concept": sched.concept,
					"py_cli_command": sched.py_cli_command,
					"outcome": STATUS_ERROR,
					"error": str(exc) or type(exc).__name__,
				}
			)
	return {
		"now": _iso(now),
		"discovered": len(schedules),
		"fired": sum(1 for r in results if "return_code" in r),
		"results": results,
		"invalid": invalid,
	}

def tick(
	*,
	now_function: NowFunction = default_now,
	dispatch_function: DispatchFunction = default_dispatch,
	schedules: list[Schedule] | None = None,
	timeout_seconds: float = JOB_TIMEOUT_SECONDS,
) -> dict:
	now = now_function()
	start = time.monotonic()
	try:
		result = _run_tick(
			now=now,
			dispatch_function=dispatch_function,
			schedules=schedules,
			timeout_seconds=timeout_seconds,
		)
	except Exception as exc:
		duration_ms = int((time.monotonic() - start) * 1000)
		_write_tick(now, duration_ms=duration_ms, error=str(exc) or type(exc).__name__)
		raise
	_write_tick(now, duration_ms=int((time.monotonic() - start) * 1000), error=None)
	return result
