import json
import subprocess
from pathlib import Path

import pytest

import coding_agent_harness_headless_run_py_module as run
from coding_agent_harness_py_module import CodingAgentHarnessError
import py_bootstrap


_STREAM = """{"type":"thread.started","thread_id":"s1"}
{"type":"turn.started"}
{"type":"item.completed","item":{"type":"agent_message","text":"in progress"}}
{"type":"item.completed","item":{"type":"command_execution","output":"private"}}
{"type":"item.completed","item":{"type":"agent_message","text":"done"}}
{"type":"turn.completed"}"""


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# An unattended job needs one final answer. It can run on either harness,
# carries its own prompt and deadline and cannot ask a person for permission.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("preference", "binary", "output"), [
	("Claude Code", "claude", '{"result":"done","session_id":"s1","model":"m"}'),
	("Codex", "codex", _STREAM),
])
def test_one_reply_from_the_requested_harness(
	tmp_path: Path, monkeypatch, preference: str, binary: str, output: str
) -> None:
	captured = _running(tmp_path, monkeypatch=monkeypatch, stdout=output)
	prompt = 'Read "Book".\nGive one answer.'
	env = {"PATH": str(tmp_path), "KEEP": "1", "CODEX_THREAD_ID": "parent"}
	reply = run.run_headless(prompt=prompt, tier="Coding", environ=env, timeout=5, preference=preference)
	model = run.model_for("Coding", preference=preference)
	argv = captured["argv"]
	assert argv[0] == str(tmp_path / binary)
	assert argv[argv.index("--model") + 1] == model.model
	if binary == "claude":
		assert argv[argv.index("-p") + 1] == prompt
		assert argv[argv.index("--effort") + 1] == model.effort
		assert argv[argv.index("--permission-mode") + 1] == "bypassPermissions"
		assert argv[argv.index("--output-format") + 1] == "json"
		assert captured["stdin"] == subprocess.DEVNULL
		assert reply.model == "m"
	else:
		assert argv[1:3] == ["exec", "--json"]
		assert argv[argv.index("--sandbox") + 1] == "danger-full-access"
		assert argv[argv.index('approval_policy="never"') - 1] == "-c"
		assert argv[argv.index("-c") + 1] == f'model_reasoning_effort="{model.effort}"'
		assert argv[-1] == "-" and captured["input"] == prompt
		assert reply.model == model.model
		assert "private" not in json.dumps(reply.raw)
	assert captured["cwd"] == py_bootstrap.GROVE_FOLDER_ROOT
	assert captured["env"] == {"PATH": str(tmp_path), "KEEP": "1"}
	assert env["CODEX_THREAD_ID"] == "parent"
	assert captured["timeout"] == 5
	assert (reply.ok, reply.text, reply.ai_session_id) == (True, "done", "s1")


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# If only the other binary is on PATH, leave it alone.
@pytest.mark.parametrize(("choice", "other"), [("Codex", "claude"), ("Claude Code", "codex")])
def test_no_retry_with_another_harness(tmp_path: Path, choice: str, other: str) -> None:
	_binary(tmp_path / other)
	with pytest.raises(CodingAgentHarnessError, match="not found on PATH"):
		run.run_headless(
			prompt="x", tier="Assistant", environ={"PATH": str(tmp_path)}, timeout=None, preference=choice
		)


# Never start a job with an unknown tier.
def test_an_unknown_tier_refuses_before_running(tmp_path: Path, monkeypatch) -> None:
	captured = _running(tmp_path, monkeypatch=monkeypatch, stdout="")
	with pytest.raises(CodingAgentHarnessError, match="unknown tier"):
		run.run_headless(prompt="x", tier="Debugging", environ={"PATH": str(tmp_path)}, timeout=None, preference="Codex")
	assert not captured


# The caller gets the failure and its own deadline.
def test_a_run_that_overruns_is_killed(tmp_path: Path, monkeypatch) -> None:
	_binary(tmp_path / "claude")

	def overrun(argv, **kwargs):
		raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

	monkeypatch.setattr(run, "_run_process", overrun)
	with pytest.raises(CodingAgentHarnessError, match="timed out after 3s"):
		run.run_headless(prompt="x", tier="Assistant", environ={"PATH": str(tmp_path)}, timeout=3, preference="Claude Code")


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# One harness can omit the model name when it gives back the answer.
def test_a_reply_without_a_model_takes_the_tiers() -> None:
	fill = run.model_for("Assistant", preference="Claude Code")
	reply = run._reply(json.dumps({"result": "x"}), exit_code=0, stderr="", fill=fill)
	assert reply.model == fill.model


# Refusals, broken output and unfinished turns never pass as an answer.
@pytest.mark.parametrize(("name", "stdout", "exit_code", "text"), [
	("Claude Code", '{"result":"no","is_error":true}', 0, "no"),
	("Claude Code", '{"result":"partial"}', 1, "partial"),
	("Claude Code", "not json", 0, "did not return valid JSON"),
	("Claude Code", "[1]", 0, "not an object: list"),
	("Claude Code", "{}", 0, "no answer"),
	("Codex", '{"type":"turn.failed","error":{"message":"refused"}}', 1, "refused"),
	("Codex", '{"type":"error","message":"login required"}', 1, "login required"),
	("Codex", '{"type":"turn.completed"}', 0, "no answer"),
	("Codex", _STREAM, 1, "done"),
	("Codex", _STREAM.rsplit("\n", 1)[0], 0, "without a completed turn"),
	("Codex", "not json", 0, "did not return valid JSON"),
])
def test_each_failure_is_not_ok(name: str, stdout: str, exit_code: int, text: str) -> None:
	fill = run.model_for("Assistant", preference=name)
	reply = run._reply(stdout, exit_code=exit_code, stderr="boom", fill=fill)
	assert reply.ok is False
	assert text in reply.text
	assert (reply.exit_code, reply.stderr) == (exit_code, "boom")


# A long diagnostic ends with the reason the job stopped.
def test_stderr_keeps_its_tail() -> None:
	fill = run.model_for("Assistant", preference="Codex")
	reply = run._reply("", exit_code=1, stderr="x" * 5000 + "the real error", fill=fill)
	assert reply.stderr.endswith("the real error")
	assert len(reply.stderr) == run._OUTPUT_TAIL


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _binary(path: Path) -> None:
	path.write_text("#!/bin/sh\n", encoding="utf-8")
	path.chmod(0o755)


def _running(folder: Path, *, monkeypatch, stdout: str) -> dict:
	for name in ("claude", "codex"):
		_binary(folder / name)
	captured = {}

	def fake_run(argv, **kwargs):
		captured["argv"] = argv
		captured.update(kwargs)
		return subprocess.CompletedProcess(argv, 0, stdout, "")

	monkeypatch.setattr(run, "_run_process", fake_run)
	return captured
