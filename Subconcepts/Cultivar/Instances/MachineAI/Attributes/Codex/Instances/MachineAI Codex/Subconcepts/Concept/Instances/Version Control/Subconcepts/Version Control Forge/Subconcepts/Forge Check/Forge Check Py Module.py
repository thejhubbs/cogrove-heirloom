import re
import urllib.parse
from datetime import datetime, timedelta

import github_forge_py_module
from version_control_forge_py_module import Remote


USAGE = "Every run on a private repository draws on this account's own allowance of minutes."

_LOG_LINES = 80
# GitHub's own mark for an error. The last one in a failed step is where it ended.
_ERROR_MARK = "##[error]"
_LOG_LINE_LIMIT = 400
_STAMP = re.compile(r"^\ufeff?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z) ?")
_PASSED = (None, "success", "skipped")
# GitHub lists at most this many of anything in one answer.
_PAGE = 100


def read(remote: Remote, *, name: str, commit: str, pull_request: bool) -> dict:
	event = "pull_request" if pull_request else "push"
	run = _newest_run(remote, commit=commit, event=event, file=f".github/workflows/{name}.yml")
	if run is None:
		return {"state": "missing", "run": None, "conclusion": None, "failed_steps": []}
	report = {"run": run["address"], "conclusion": run["conclusion"], "failed_steps": []}
	if run["status"] != "completed":
		return {**report, "state": "running"}
	if run["conclusion"] == "success":
		return {**report, "state": "green"}
	return {**report, "state": "red", "failed_steps": _failed_steps(remote, run_id=run["id"])}


def _newest_run(remote: Remote, *, commit: str, event: str, file: str) -> dict | None:
	# Read from the run of the file for the commit. The state of a pull request
	# itself reads `unstable` both while a check runs and after it failed.
	query = urllib.parse.urlencode({"head_sha": commit, "event": event, "per_page": _PAGE})
	listed = github_forge_py_module.api(remote, method="GET", path=f"/actions/runs?{query}")
	runs = []
	for workflow_run in github_forge_py_module.value(listed, key="workflow_runs", kind=list, what="the list of runs"):
		run = {
			"id": github_forge_py_module.value(workflow_run, key="id", kind=int, what="a run"),
			"status": github_forge_py_module.value(workflow_run, key="status", kind=str, what="a run"),
			"conclusion": github_forge_py_module.value(workflow_run, key="conclusion", kind=(str, type(None)), what="a run"),
			"address": github_forge_py_module.value(workflow_run, key="html_url", kind=str, what="a run"),
		}
		path = github_forge_py_module.value(workflow_run, key="path", kind=str, what="a run").partition("@")[0]
		if path == file and github_forge_py_module.value(workflow_run, key="head_sha", kind=str, what="a run") == commit:
			runs.append(run)
	# The newest run speaks: a reopened pull request starts a run of its own.
	return max(runs, key=lambda run: run["id"], default=None)


def _failed_steps(remote: Remote, *, run_id: int) -> list[dict]:
	listed = github_forge_py_module.api(remote, method="GET", path=f"/actions/runs/{run_id}/jobs?per_page={_PAGE}")
	failed = []
	for job in github_forge_py_module.value(listed, key="jobs", kind=list, what="the list of jobs"):
		if github_forge_py_module.value(job, key="conclusion", kind=(str, type(None)), what="a job") in _PASSED:
			continue
		name = github_forge_py_module.value(job, key="name", kind=str, what="a job")
		steps = [
			step
			for step in job.get("steps") or []
			if github_forge_py_module.value(step, key="conclusion", kind=(str, type(None)), what="a step") not in _PASSED
		]
		lines, log_error = github_forge_py_module.job_log(remote, job_id=github_forge_py_module.value(job, key="id", kind=int, what="a job"))
		# A failed job with no failed step is one GitHub ended before a
		# step ran, and its entry names no step.
		for step in steps or [None]:
			entry = {
				"job": name,
				"step": github_forge_py_module.value(step, key="name", kind=str, what="a step") if step else None,
				"lines": _step_lines(lines, step=step, remote=remote),
			}
			if log_error is not None:
				entry["log_error"] = log_error
			failed.append(entry)
	return failed


def _step_lines(lines: list[str], *, step: dict | None, remote: Remote) -> list[str]:
	# A job has one log for all its steps. Each line carries its time, and a
	# step its start and end, so a step's lines are the ones between the two.
	# Where the times cannot be read, the end of the whole log is given.
	window = _window(step)
	stamped = []
	inside = False
	for line in lines:
		match = _STAMP.match(line)
		if match is not None:
			at = _time(match[1])
			inside = window is None or at is None or window[0] <= at < window[1]
			line = line[match.end():]
		if inside or window is None:
			stamped.append(line)
	if not stamped:
		stamped = [_STAMP.sub("", line) for line in lines]
	if window is not None:
		# A failed step's last second also holds the job's cleanup, which would
		# crowd the reason out of the last lines, so the lines end at the last mark.
		marked = [index for index, line in enumerate(stamped) if _ERROR_MARK in line]
		if marked:
			stamped = stamped[: marked[-1] + 1]
	return [
		github_forge_py_module.scrubbed(line, remote=remote)[:_LOG_LINE_LIMIT]
		for line in stamped[-_LOG_LINES:]
	]


def _window(step: dict | None) -> tuple[datetime, datetime] | None:
	if step is None:
		return None
	began = _time(step.get("started_at"))
	ended = _time(step.get("completed_at"))
	if began is None or ended is None:
		return None
	# A step's times are whole seconds, and its last lines fall inside the
	# second it ended in.
	return began.replace(microsecond=0), ended.replace(microsecond=0) + timedelta(seconds=1)


def _time(text: object) -> datetime | None:
	if not isinstance(text, str):
		return None
	try:
		at = datetime.fromisoformat(text)
	except ValueError:
		return None
	return at if at.tzinfo is not None else None
