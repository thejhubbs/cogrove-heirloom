import json
from unittest.mock import Mock

import pytest

import forge_check_py_module
import github_forge_py_module
from version_control_forge_py_module import Refused, Remote


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The check runs on proposed work and on a branch after a merge.
# A failing step can leave a long log and cleanup messages behind it.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_only_the_newest_run_for_the_requested_commit_and_check_counts(send: Mock) -> None:
	head = "a" * 40
	failed = _run(head, status="completed", conclusion="failure")
	listed = [
		{**failed, "id": 40, "path": ".github/workflows/other.yml"},
		{**failed, "id": 41, "head_sha": "c" * 40},
		{**failed, "id": 30},
		_run(head, status="completed", conclusion="success"),
	]
	send.return_value = _answer({"workflow_runs": listed})
	report = forge_check_py_module.read(_opened(), name="quality-gate", commit=head, pull_request=False)
	assert report == {
		"state": "green", "run": "https://github.com/t/grove/actions/runs/31",
		"conclusion": "success", "failed_steps": [],
	}
	url = send.call_args.kwargs["url"]
	assert "event=push" in url and f"head_sha={head}" in url


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_a_check_before_it_starts_and_while_it_runs(send: Mock) -> None:
	head = "a" * 40
	send.side_effect = [
		_answer({"workflow_runs": []}), _answer({"workflow_runs": [_run(head, status="in_progress")]}),
	]
	for state in ("missing", "running"):
		report = forge_check_py_module.read(_opened(), name="quality-gate", commit=head, pull_request=True)
		assert report["state"] == state
		assert "event=pull_request" in send.call_args.kwargs["url"]


def test_failed_steps_are_read_without_forwarding_the_login_to_the_log_server(send: Mock) -> None:
	head = "a" * 40
	send.side_effect = [
		_answer({"workflow_runs": [_run(head, status="completed", conclusion="failure")]}),
		_answer({"jobs": [_JOB]}),
		github_forge_py_module.Answer(status=302, headers={"location": _LOG_ADDRESS}, body=b""),
		github_forge_py_module.Answer(status=200, headers={}, body=_LOG.encode("utf-8")),
	]
	report = forge_check_py_module.read(_opened(), name="quality-gate", commit=head, pull_request=True)
	assert report["state"] == "red"
	(step,) = report["failed_steps"]
	assert (step["job"], step["step"]) == ("gate", "Quality Gate")
	assert step["lines"] == [
		"##[group]Run python py_entry.py quality_gate_py_script",
		'{"error": "file-title-mismatch in Broken.mdai"}',
		"##[error]Process completed with exit code 1.",
	]
	assert "Authorization" not in send.call_args.kwargs["headers"]
	assert send.call_args.kwargs["url"] == _LOG_ADDRESS


# An error in a log can quote credentials from two different operations.
def test_log_lines_hide_the_token_and_a_password_with_an_at_sign(send: Mock) -> None:
	head = "a" * 40
	log = f"failed {_TOKEN} at https://owner:p@ss@other.invalid/project"
	send.side_effect = [
		_answer({"workflow_runs": [_run(head, status="completed", conclusion="failure")]}),
		_answer({"jobs": [_JOB]}),
		github_forge_py_module.Answer(status=302, headers={"location": _LOG_ADDRESS}, body=b""),
		github_forge_py_module.Answer(status=200, headers={}, body=log.encode()),
	]
	report = forge_check_py_module.read(_opened(), name="quality-gate", commit=head, pull_request=False)
	(step,) = report["failed_steps"]
	assert step["lines"] == ["failed <token> at https://other.invalid/project"]


# A job can fail before its first step. A missing log still leaves its name.
@pytest.mark.parametrize("step", ["Quality Gate", None])
def test_unavailable_log_preserves_the_failed_job_and_any_step(send: Mock, step: str | None) -> None:
	head = "a" * 40
	job = _JOB if step else {**_JOB, "steps": []}
	send.side_effect = [
		_answer({"workflow_runs": [_run(head, status="completed", conclusion="failure")]}),
		_answer({"jobs": [job]}),
		github_forge_py_module.Answer(status=404, headers={}, body=b'{"message": "Not Found"}'),
	]
	report = forge_check_py_module.read(_opened(), name="quality-gate", commit=head, pull_request=False)
	(failed,) = report["failed_steps"]
	assert (failed["job"], failed["step"], failed["lines"]) == ("gate", step, [])
	assert "404" in failed["log_error"]


# GitHub answers with something else than what its API gives.
@pytest.mark.parametrize(
	"body",
	[
		{},
		[],
		{"workflow_runs": {}},
		{"workflow_runs": [{"id": "31"}]},
		{"workflow_runs": [{"id": True, "status": "completed"}]},
		{"workflow_runs": ["a run"]},
	],
)
def test_an_unreadable_answer_never_counts_as_a_pass(send: Mock, body: object) -> None:
	send.return_value = _answer(body)
	with pytest.raises(Refused, match="a shape that is not known here"):
		forge_check_py_module.read(_opened(), name="quality-gate", commit="a" * 40, pull_request=True)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# A step's times cannot be read, so its lines cannot be told from the job's others.
def test_a_step_with_no_times_is_given_the_end_of_the_whole_log() -> None:
	lines = forge_check_py_module._step_lines(
		_LOG.splitlines(), step={"name": "Quality Gate"}, remote=_opened()
	)
	assert lines[0] == "##[group]Run npm ci"
	assert lines[-1] == "Post job cleanup."


# The job's cleanup shares the second a failed step ended in.
def test_a_failed_step_s_lines_end_at_its_error_and_leave_the_cleanup_out() -> None:
	log = [
		"2026-11-24T18:00:05.1000000Z ##[group]Run python py_entry.py quality_gate_py_script",
		"2026-11-24T18:00:07.0000000Z FAIL Pytest",
		"2026-11-24T18:00:07.2000000Z ##[error]Process completed with exit code 1.",
		"2026-11-24T18:00:07.5000000Z Post job cleanup.",
		"2026-11-24T18:00:07.6000000Z Cleaning up orphan processes",
	]
	lines = forge_check_py_module._step_lines(
		log,
		step={
			"name": "Quality Gate",
			"started_at": "2026-11-24T18:00:05Z",
			"completed_at": "2026-11-24T18:00:07Z",
		},
		remote=_opened(),
	)
	assert lines == [
		"##[group]Run python py_entry.py quality_gate_py_script",
		"FAIL Pytest",
		"##[error]Process completed with exit code 1.",
	]


# A step reports one error early on and fails later for another reason.
def test_a_step_that_marks_several_errors_keeps_its_lines_to_the_last() -> None:
	log = [
		"2026-11-24T18:00:05.1000000Z ##[error]Broken.mdai has no title",
		"2026-11-24T18:00:06.0000000Z FAIL Pytest",
		"2026-11-24T18:00:07.2000000Z ##[error]Process completed with exit code 1.",
		"2026-11-24T18:00:07.5000000Z Post job cleanup.",
	]
	lines = forge_check_py_module._step_lines(
		log,
		step={
			"name": "Quality Gate",
			"started_at": "2026-11-24T18:00:05Z",
			"completed_at": "2026-11-24T18:00:07Z",
		},
		remote=_opened(),
	)
	assert lines == [
		"##[error]Broken.mdai has no title",
		"FAIL Pytest",
		"##[error]Process completed with exit code 1.",
	]


# A log runs longer than what a report should carry.
def test_a_long_log_is_cut_to_its_last_lines() -> None:
	log = [f"2026-11-24T18:00:05.0000000Z line {index}" for index in range(500)]
	lines = forge_check_py_module._step_lines(
		log, step=None, remote=_opened()
	)
	assert len(lines) == 80
	assert lines[-1] == "line 499"


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The run is read the same way for any named check.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_TOKEN = "secret"
_LOG_ADDRESS = "https://logs.example.invalid/job/52?sig=abc"
_JOB = {
	"id": 52,
	"name": "gate",
	"status": "completed",
	"conclusion": "failure",
	"steps": [
		{
			"name": "Install",
			"conclusion": "success",
			"started_at": "2026-11-24T18:00:01.000Z",
			"completed_at": "2026-11-24T18:00:20.000Z",
		},
		{
			"name": "Quality Gate",
			"conclusion": "failure",
			"started_at": "2026-11-24T18:00:21.000Z",
			"completed_at": "2026-11-24T18:01:57.000Z",
		},
	],
}
_LOG = "\n".join(
	[
		"﻿2026-11-24T18:00:01.1000000Z ##[group]Run npm ci",
		"2026-11-24T18:00:19.5000000Z added 212 packages",
		"2026-11-24T18:00:21.2000000Z ##[group]Run python py_entry.py quality_gate_py_script",
		'2026-11-24T18:01:57.3000000Z {"error": "file-title-mismatch in Broken.mdai"}',
		"2026-11-24T18:01:57.9000000Z ##[error]Process completed with exit code 1.",
		"2026-11-24T18:01:58.4000000Z Post job cleanup.",
	]
)


def _opened() -> Remote:
	return github_forge_py_module.remote(owner="t", repo="grove", token=_TOKEN)


def _run(head: str, *, status: str, conclusion: str | None = None) -> dict:
	return {
		"id": 31,
		"status": status,
		"conclusion": conclusion,
		"head_sha": head,
		"path": ".github/workflows/quality-gate.yml",
		"html_url": "https://github.com/t/grove/actions/runs/31",
	}


def _answer(body: object) -> github_forge_py_module.Answer:
	return github_forge_py_module.Answer(status=200, headers={}, body=json.dumps(body).encode())


@pytest.fixture
def send(monkeypatch: pytest.MonkeyPatch) -> Mock:
	stand_in = Mock()
	monkeypatch.setattr(github_forge_py_module, "_send", stand_in)
	return stand_in
