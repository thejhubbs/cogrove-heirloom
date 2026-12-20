import json
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import py_bootstrap
from coding_agent_harness_detection_py_module import child_environment
from coding_agent_harness_model_tier_py_module import TierFill, model_for
from coding_agent_harness_py_module import CodingAgentHarnessError


_OUTPUT_TAIL = 4000
_CLAUDE = "Claude Code Harness"
_CODEX = "Codex Harness"
_run_process = subprocess.run


@dataclass(frozen=True)
class Reply:
	ok: bool
	text: str
	ai_session_id: str | None
	model: str | None
	raw: dict[str, Any] = field(default_factory=dict)
	exit_code: int = 0
	stderr: str = ""


def _command(*, prompt: str, fill: TierFill, environ: Mapping[str, str]) -> list[str]:
	if fill.harness == _CLAUDE:
		command = "claude"
		args = [
			"-p", prompt, "--output-format", "json", "--permission-mode", "bypassPermissions",
			"--model", fill.model, "--effort", fill.effort,
		]
	elif fill.harness == _CODEX:
		command = "codex"
		args = [
			"exec", "--json", "--sandbox", "danger-full-access", "--model", fill.model,
			"-c", f'model_reasoning_effort="{fill.effort}"', "-c", 'approval_policy="never"', "-",
		]
	else:
		raise CodingAgentHarnessError(f"No headless command for {fill.harness}")
	binary = shutil.which(command, path=environ.get("PATH", ""))
	if not binary:
		raise CodingAgentHarnessError(f"{command} not found on PATH")
	return [binary, *args]


def _object(text: str) -> dict:
	raw = json.loads(text)
	if not isinstance(raw, dict):
		raise ValueError(f"returned JSON that is not an object: {type(raw).__name__}")
	return raw


def _codex_reply(stdout: str) -> tuple[dict, str, str | None, bool]:
	# Keep the last answer and the outcome. Tool calls and intermediate messages
	# can contain private material and do not belong in the caller's reply.
	thread_id = None
	message = {}
	outcome = {}
	problem = ""
	for line in stdout.splitlines():
		if not line.strip():
			continue
		event = _object(line)
		kind = event.get("type")
		if kind == "thread.started":
			thread_id = event.get("thread_id")
		elif kind == "item.completed":
			item = event.get("item")
			if isinstance(item, dict) and item.get("type") == "agent_message":
				message = item
		elif kind == "error":
			problem = event.get("message") or "The harness reported an error"
		elif kind == "turn.failed":
			outcome = event
			error = event.get("error")
			if isinstance(error, dict):
				problem = error.get("message") or problem
			break
		elif kind == "turn.completed":
			outcome = event
	finished = outcome.get("type") == "turn.completed"
	text = message.get("text", "") if finished else (problem or "The run ended without a completed turn")
	return {"item": message, "turn": outcome}, text, thread_id, finished


def _reply(stdout: str, *, exit_code: int, stderr: str, fill: TierFill) -> Reply:
	try:
		if fill.harness == _CLAUDE:
			raw = _object(stdout)
			text = raw.get("result")
			session_id = raw.get("session_id")
			finished = not raw.get("is_error", False)
		else:
			raw, text, session_id, finished = _codex_reply(stdout)
	except ValueError as error:
		return Reply(
			ok=False,
			text=f"{fill.harness} did not return valid JSON: {error}",
			ai_session_id=None,
			model=None,
			exit_code=exit_code,
			stderr=stderr[-_OUTPUT_TAIL:],
		)
	has_text = isinstance(text, str) and bool(text.strip())
	return Reply(
		ok=exit_code == 0 and finished and has_text,
		text=text if has_text else "The harness returned no answer",
		ai_session_id=session_id,
		model=raw.get("model") or fill.model,
		raw=raw,
		exit_code=exit_code,
		stderr=stderr[-_OUTPUT_TAIL:],
	)


def run_headless(
	*,
	prompt: str,
	tier: str,
	environ: Mapping[str, str],
	timeout: float | None,
	preference: str | None = None,
) -> Reply:
	fill = model_for(tier, preference=preference)
	argv = _command(prompt=prompt, fill=fill, environ=environ)
	try:
		result = _run_process(
			argv,
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			input=prompt if fill.harness == _CODEX else None,
			stdin=subprocess.DEVNULL if fill.harness == _CLAUDE else None,
			env=child_environment(environ),
			cwd=py_bootstrap.GROVE_FOLDER_ROOT,
			timeout=timeout,
		)
	except subprocess.TimeoutExpired as exc:
		raise CodingAgentHarnessError(f"{fill.harness} timed out after {timeout}s and was killed") from exc
	except OSError as exc:
		raise CodingAgentHarnessError(f"failed to execute {fill.harness}: {exc}") from exc
	return _reply(result.stdout, exit_code=result.returncode, stderr=result.stderr, fill=fill)
