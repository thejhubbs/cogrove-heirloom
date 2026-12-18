import json
import os
import subprocess
from pathlib import Path

import pytest

import coding_agent_harness_py_module as harness
import py_bootstrap
from mdai_file_py_module import MdaiFile


def test_the_instance_is_the_one_harness() -> None:
	path = harness.instance_path()
	assert path.is_file()
	assert path.stem == "Claude Code Harness"


def test_detection_reads_the_harness_variable_alone() -> None:
	assert harness.detected({"CLAUDE_CODE_CHILD_SESSION": "1"})
	assert not harness.detected({})
	assert not harness.detected({"CLAUDE_CODE_CHILD_SESSION": " "})
	# The IDE extensions set it in terminals another agent could run in.
	assert not harness.detected({"CLAUDECODE": "1"})


def test_each_tier_of_the_spec_is_filled() -> None:
	spec = MdaiFile.from_path(harness.instance_path().parent.parent.parent / "Coding Agent Harness.mdai")
	tiers = spec.get_mdai_heading("AI Model Tiers")
	headings = [child.mdai_heading for child in tiers.mdai_headings]
	assert headings
	for heading in headings:
		fill = harness._tier_fill(heading)
		assert fill.tier == heading
		assert fill.model and fill.effort


@pytest.mark.parametrize("written", ["review", "Review Tier", "  REVIEW  tier "])
def test_a_tier_is_named_in_any_case_with_or_without_tier(written: str) -> None:
	assert harness._tier_fill(written).tier == "Review Tier"


def test_an_unknown_or_blank_tier_is_refused() -> None:
	with pytest.raises(harness.CodingAgentHarnessError, match="unknown tier 'Debugging'"):
		harness._tier_fill("Debugging")
	with pytest.raises(ValueError):
		harness._tier_fill("  ")


def _claude_on_path(tmp_path: Path) -> Path:
	binary = tmp_path / "claude"
	binary.write_text("#!/bin/sh\n", encoding="utf-8")
	binary.chmod(0o755)
	return binary


def _running(monkeypatch, *, stdout: str, returncode: int = 0, stderr: str = "") -> dict:
	captured: dict = {}

	def fake_run(argv, **kwargs):
		captured["argv"] = argv
		captured.update(kwargs)
		return subprocess.CompletedProcess(argv, returncode, stdout, stderr)

	monkeypatch.setattr(harness, "_run_process", fake_run)
	return captured


def test_a_run_carries_prompt_tier_folder_and_no_stdin(tmp_path: Path, monkeypatch) -> None:
	binary = _claude_on_path(tmp_path)
	captured = _running(monkeypatch, stdout=json.dumps({"result": "done", "session_id": "s1", "model": "m"}))
	reply = harness.run_headless(
		prompt="Invoke it.", tier="Coding", environ={"PATH": str(tmp_path), "KEEP": "1"}, timeout=5
	)
	fill = harness._tier_fill("Coding")
	argv = captured["argv"]
	assert argv[0] == str(binary)
	assert argv[argv.index("-p") + 1] == "Invoke it."
	assert argv[argv.index("--model") + 1] == fill.model
	assert argv[argv.index("--effort") + 1] == fill.effort
	assert argv[argv.index("--output-format") + 1] == "json"
	assert captured["cwd"] == py_bootstrap.GROVE_FOLDER_ROOT
	assert captured["stdin"] == subprocess.DEVNULL
	assert captured["env"] == {"PATH": str(tmp_path), "KEEP": "1"}
	assert captured["timeout"] == 5
	assert (reply.ok, reply.text, reply.ai_session_id, reply.model) == (True, "done", "s1", "m")


def test_a_harness_off_path_is_refused(tmp_path: Path) -> None:
	with pytest.raises(harness.CodingAgentHarnessError, match="not found on PATH"):
		harness.run_headless(prompt="x", tier="Assistant", environ={"PATH": str(tmp_path)}, timeout=None)


def test_an_unknown_tier_refuses_before_running(tmp_path: Path, monkeypatch) -> None:
	_claude_on_path(tmp_path)
	monkeypatch.setattr(harness, "_run_process", lambda *a, **k: pytest.fail("ran"))
	with pytest.raises(harness.CodingAgentHarnessError, match="unknown tier"):
		harness.run_headless(prompt="x", tier="Debugging", environ={"PATH": str(tmp_path)}, timeout=None)


def test_a_run_that_overruns_is_killed(tmp_path: Path, monkeypatch) -> None:
	_claude_on_path(tmp_path)

	def overrun(argv, **kwargs):
		raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

	monkeypatch.setattr(harness, "_run_process", overrun)
	with pytest.raises(harness.CodingAgentHarnessError, match="timed out after 3s"):
		harness.run_headless(prompt="x", tier="Assistant", environ={"PATH": str(tmp_path)}, timeout=3)


def test_a_reply_without_a_model_takes_the_tiers() -> None:
	fill = harness._tier_fill("Assistant")
	reply = harness._reply(json.dumps({"result": "x"}), exit_code=0, stderr="", fill=fill)
	assert reply.model == fill.model


@pytest.mark.parametrize(
	"stdout, exit_code, text",
	[
		(json.dumps({"result": "no", "is_error": True}), 0, "no"),
		(json.dumps({"result": "partial"}), 1, "partial"),
		("not json", 0, "did not return valid JSON"),
		("[1]", 0, "not an object: list"),
	],
)
def test_each_failure_is_not_ok(stdout: str, exit_code: int, text: str) -> None:
	reply = harness._reply(stdout, exit_code=exit_code, stderr="boom", fill=harness._tier_fill("Assistant"))
	assert reply.ok is False
	assert text in reply.text
	assert (reply.exit_code, reply.stderr) == (exit_code, "boom")


def test_stderr_keeps_its_tail() -> None:
	long_stderr = "x" * 5000 + "the real error"
	reply = harness._reply("{}", exit_code=1, stderr=long_stderr, fill=harness._tier_fill("Assistant"))
	assert reply.stderr.endswith("the real error")
	assert len(reply.stderr) == harness._OUTPUT_TAIL


def test_ai_chat_links_carry_their_slots(monkeypatch) -> None:
	def _link(extension_id: str, *, destination: str) -> str:
		assert extension_id == "anthropic.claude-code"
		assert destination == "open?prompt=<prompt>"
		return "padlink://chat/<prompt>"

	monkeypatch.setattr(harness.ide_launch_py_module, "extension_link", _link)
	links = harness.ai_chat_links()
	assert set(links) == {"terminal", "ide"}
	assert "<grove>" in links["terminal"] and "<prompt>" in links["terminal"]
	assert links["ide"] == "padlink://chat/<prompt>"
	links["terminal"] = "changed"
	assert harness.ai_chat_links()["terminal"] != "changed"


_LISTING = """Checking MCP server health…

claude.ai Gmail: https://gmailmcp.googleapis.com/mcp/v1 - ✔ Connected
claude.ai Google Calendar: https://calendarmcp.googleapis.com/mcp/v1 - ✔ Connected
claude.ai Google Docs: https://docsmcp.googleapis.com/mcp/v1 - ! Needs authentication
claude.ai Zoom for Claude: https://mcp.zoom.us/mcp/zoom/streamable (HTTP) - ✔ Connected
github: https://api.githubcopilot.com/mcp/ (HTTP) - ✔ Connected
plugin:github:github: https://api.githubcopilot.com/mcp/ (HTTP) - ✘ Failed to connect — HTTP 400: bad - request
"""


def _claude_listing(tmp_path: Path, *, monkeypatch, listing: str, exit_code: int = 0) -> Path:
	# A `claude` of a few lines, alone on PATH, which keeps what it was asked.
	machine = tmp_path / "machine"
	machine.mkdir(exist_ok=True)
	(machine / "listing").write_text(listing, encoding="utf-8")
	binary = machine / "claude"
	binary.write_text(
		f'#!/bin/sh\necho "$*" >> "{machine}/asked"\ncat "{machine}/listing"\nexit {exit_code}\n',
		encoding="utf-8",
	)
	binary.chmod(0o755)
	monkeypatch.setenv("PATH", f"{machine}{os.pathsep}/usr/bin{os.pathsep}/bin")
	return machine


def test_connectors_on_names_each_connector_connected_without_the_prefix(tmp_path: Path, monkeypatch) -> None:
	machine = _claude_listing(tmp_path, monkeypatch=monkeypatch, listing=_LISTING)
	assert harness.connectors_on() == {"Gmail", "Google Calendar", "Zoom for Claude"}
	assert (machine / "asked").read_text(encoding="utf-8").splitlines() == ["mcp list"]


def test_connectors_on_is_none_where_the_harness_cannot_be_asked(tmp_path: Path, monkeypatch) -> None:
	_claude_listing(tmp_path, monkeypatch=monkeypatch, listing=_LISTING, exit_code=1)
	assert harness.connectors_on() is None
	monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
	assert harness.connectors_on() is None


def test_connectors_on_is_none_where_the_harness_overruns(tmp_path: Path, monkeypatch) -> None:
	_claude_listing(tmp_path, monkeypatch=monkeypatch, listing=_LISTING)

	def overrun(argv, **kwargs):
		raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

	monkeypatch.setattr(harness, "_run_process", overrun)
	assert harness.connectors_on() is None


def test_connectors_address_is_where_one_is_turned_on() -> None:
	assert harness.connectors_address().startswith("https://")
