import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

import aic_py_module
import dependency_py_module

import coding_agent_harness_connector_py_module as connector
import coding_agent_harness_py_module as harness
from mdai_file_py_module import MdaiFile


pytestmark = pytest.mark.usefixtures("dependency_sections")


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A Grove needs Gmail, Calendar and Docs. A service can be connected on one
# harness, disabled on another, or impossible to check just now.

_ADDRESS = "https://example.com/connectors"


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_each_harness_has_settings_of_its_own() -> None:
	addresses = [connector.connectors_address(preference=name) for name in harness.supported_instances()]
	assert all(address.startswith("https://") for address in addresses)
	assert len(set(addresses)) == len(addresses)


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A service that moves its settings page is followed by editing its `@Instance` alone.
def test_the_address_is_the_one_the_instance_opens_on(monkeypatch) -> None:
	_instance(monkeypatch=monkeypatch, body=f"## Connectors\n\nGo to `{_ADDRESS}`, or use `/apps`.")
	assert connector.connectors_address(preference="Book") == _ADDRESS


# Directions that lead nowhere must not reach a person as if they were an address.
@pytest.mark.parametrize("body", [
	"## Detection\n\n`BOOK`", "## Connectors\n\nAsk at the desk.", f"## Connectors\n\nUse `/apps` or `{_ADDRESS}`.",
])
def test_an_instance_that_opens_on_no_address_is_refused(monkeypatch, body: str) -> None:
	_instance(monkeypatch=monkeypatch, body=body)
	with pytest.raises(harness.CodingAgentHarnessError, match="Book Harness - Connectors"):
		connector.connectors_address(preference="Book")


def test_connectors_on_names_each_connector_connected_without_the_prefix(tmp_path: Path, monkeypatch) -> None:
	machine = _claude_listing(tmp_path, monkeypatch=monkeypatch, listing=_LISTING)
	assert connector.connectors_on(preference="Claude Code") == {"Gmail", "Google Calendar", "Zoom for Claude"}
	assert (machine / "asked").read_text(encoding="utf-8").splitlines() == ["mcp list"]


def test_connectors_on_is_none_where_the_harness_cannot_be_asked(tmp_path: Path, monkeypatch) -> None:
	_claude_listing(tmp_path, monkeypatch=monkeypatch, listing=_LISTING, exit_code=1)
	assert connector.connectors_on(preference="Claude Code") is None
	monkeypatch.setattr(connector.shutil, "which", lambda name: None)
	assert connector.connectors_on(preference="Claude Code") is None


def test_connectors_on_is_none_where_the_harness_overruns(tmp_path: Path, monkeypatch) -> None:
	_claude_listing(tmp_path, monkeypatch=monkeypatch, listing=_LISTING)

	def overrun(argv, **kwargs):
		raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

	monkeypatch.setattr(connector, "_run_process", overrun)
	assert connector.connectors_on(preference="Claude Code") is None


# Installed apps that cannot be used do not count as connected.
@pytest.mark.parametrize(("enabled", "callable_now"), [(False, False), (True, False), (False, True)])
def test_installed_alone_does_not_count(tmp_path: Path, monkeypatch, enabled, callable_now) -> None:
	_apps(tmp_path, monkeypatch=monkeypatch, reply={"apps": [
		{"runtimeName": "Google Calendar", "enabled": enabled, "callable": callable_now},
		{"runtimeName": "Gmail", "enabled": True, "callable": True},
	]})
	assert connector.connectors_on(preference="Codex") == {"Gmail"}


# The empty set is reserved for a successful check.
@pytest.mark.parametrize(("reply", "expected"), [
	({"apps": []}, set()), ({"apps": [{"runtimeName": "Gmail"}]}, None), (None, None), ({}, None),
])
def test_unknown_is_distinct_from_empty(tmp_path: Path, monkeypatch, reply, expected) -> None:
	_apps(tmp_path, monkeypatch=monkeypatch, reply=reply)
	assert connector.connectors_on(preference="Codex") == expected


# A server that never finishes its first line cannot hold up a check indefinitely.
def test_a_stalled_server_is_ended(tmp_path: Path, monkeypatch) -> None:
	_apps(tmp_path, monkeypatch=monkeypatch, reply={}, stall=True)
	monkeypatch.setattr(connector, "_SECONDS", 0.1)
	assert connector.connectors_on(preference="Codex") is None


# Both the result and the directions to connect must belong to the harness checked.
@pytest.mark.parametrize("env", [{"CODEX_THREAD_ID": "here"}, {"CLAUDECODE": "1"}, {}])
@pytest.mark.parametrize("on", ["Codex Harness", "Claude Code Harness"])
def test_only_the_default_connection_serves_the_schedule(tmp_path: Path, monkeypatch, env, on) -> None:
	_declare_connectors(tmp_path, concept="Alpha", connectors=["Gmail"])
	_declare_connectors(tmp_path, concept="Beta", connectors=["gmail"])
	monkeypatch.setattr(connector, "instance_path", lambda: Path("Claude Code Harness.mdai"))
	monkeypatch.setattr(connector, "connectors_on", lambda *, preference: {"Gmail"} if preference == on else set())
	monkeypatch.setattr(connector, "connectors_address", lambda *, preference: f"{preference} settings")
	request = dependency_py_module.Inspection(root=tmp_path, environ=env)
	aic_py_module.manage_dependencies(request)
	check, = request.checks
	assert check["name"] == "connectors"
	status, detail = check["status"], check["detail"]
	if on == "Claude Code Harness":
		assert status == "ok"
	else:
		assert status == "fail"
		assert "Gmail (Alpha.mdai, Beta.mdai)" in detail and "Claude Code Harness settings" in detail


def test_without_a_default_the_check_warns_only_if_a_source_needs_it(tmp_path: Path, monkeypatch) -> None:
	def missing():
		raise harness.CodingAgentHarnessError("Add ## Default")
	monkeypatch.setattr(connector, "instance_path", missing)
	assert connector.check_connectors(aic_py_module.declared_connectors(tmp_path))[0] == "ok"
	_declare_connectors(tmp_path, concept="Alpha", connectors=["Gmail"])
	status, detail = connector.check_connectors(aic_py_module.declared_connectors(tmp_path))
	assert status == "warn" and "Default" in detail


def test_connectors_fail_for_each_missing_connection(tmp_path: Path, monkeypatch) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	result = connector.check_connectors(aic_py_module.declared_connectors(tmp_path))
	assert result[1] == "nothing declared under `@AIC - Connectors`"
	_declare_connectors(tmp_path, concept="Alpha", connectors=["Gmail", "Google Calendar", "Google Docs"])
	_connectors_on(monkeypatch=monkeypatch, on={"GMAIL", "Google Calendar"})
	result = connector.check_connectors(aic_py_module.declared_connectors(tmp_path))
	assert result == (
		"fail",
		f"not turned on and connected in Default Harness: Google Docs (Alpha.mdai); turn each on at {_ADDRESS}",
	)
	_connectors_on(monkeypatch=monkeypatch, on={"Gmail", "Google Calendar", "Google Docs"})
	result = connector.check_connectors(aic_py_module.declared_connectors(tmp_path))
	assert result == ("ok", "Gmail, Google Calendar, Google Docs")


def test_connectors_warn_where_the_harness_cannot_be_asked(tmp_path: Path, monkeypatch) -> None:
	_declare_connectors(tmp_path, concept="Alpha", connectors=["Gmail"])
	_connectors_on(monkeypatch=monkeypatch, on=None)
	result = connector.check_connectors(aic_py_module.declared_connectors(tmp_path))
	assert result[0] == "warn"
	assert result[1].endswith(f"these go unchecked: Gmail; each is turned on at {_ADDRESS}")


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# A single app supplies two neutral names only when its document tools are available.
@pytest.mark.parametrize(("tools", "expected"), [
	([{"name": "get_document", "isEnabled": True}], {"Google Drive", "Google Docs"}),
	([{"name": "get_document_text"}], {"Google Drive", "Google Docs"}),
	([{"name": "get_document", "isEnabled": False}], {"Google Drive"}),
	([{"name": "list_files"}], {"Google Drive"}),
	(None, None),
])
def test_docs_depends_on_the_tools_offered_by_drive(tmp_path: Path, monkeypatch, tools, expected) -> None:
	_apps(tmp_path, monkeypatch=monkeypatch, reply={"apps": [
		{"runtimeName": "Google Drive", "id": "files", "enabled": True, "callable": True},
	]}, tools=tools)
	assert connector.connectors_on(preference="Codex") == expected


# The app server can supply the canonical name separately.
def test_missing_runtime_name_is_resolved_by_id(tmp_path: Path, monkeypatch) -> None:
	_apps(tmp_path, monkeypatch=monkeypatch, reply={"apps": [
		{"runtimeName": None, "id": "mail", "enabled": True, "callable": True},
	]}, details={"apps": [{"id": "mail", "name": "Gmail"}]})
	assert connector.connectors_on(preference="Codex") == {"Gmail"}


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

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


def _apps(
	folder: Path, *, monkeypatch, reply: dict | None, tools: list | None = None, details: dict | None = None,
	stall: bool = False,
) -> None:
	if details is None:
		details = {"apps": [{"id": "files", "name": "Google Drive", "toolSummaries": tools}]}
	binary = folder / "codex"
	body = """import json, sys, time
assert sys.argv[1:] == ['app-server', '--listen', 'stdio://']
if stall:
	print('{', end='', flush=True)
	time.sleep(15)
assert json.loads(input())['method'] == 'initialize'
print(json.dumps({'id': 1, 'result': {}}), flush=True)
assert json.loads(input())['method'] == 'initialized'
request = json.loads(input())
assert request['method'] == 'app/installed' and request['params']['forceRefresh']
print(json.dumps({'method': 'notice'}), flush=True)
print(json.dumps({'id': 2, 'result': reply}), flush=True)
line = sys.stdin.readline()
if line:
	request = json.loads(line)
	assert request['method'] == 'app/read'
	assert request['params'] == {'appIds': [details['apps'][0]['id']], 'includeTools': True}
	print(json.dumps({'id': 3, 'result': details}), flush=True)
"""
	code = f"stall={stall!r}\nreply={reply!r}\ndetails={details!r}\n" + body
	binary.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} -c {shlex.quote(code)} \"$@\"\n")
	binary.chmod(0o755)
	monkeypatch.setenv("PATH", f"{folder}{os.pathsep}/usr/bin{os.pathsep}/bin")


def _declare_connectors(root: Path, *, concept: str, connectors: list[str]) -> None:
	lines = [f"# {concept}", "", "---", "", "## Introduces AIC Dependencies", "", "### Connectors", ""]
	for name in connectors:
		lines.extend([f"#### {name}", ""])
	(root / f"{concept}.mdai").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _instance(*, monkeypatch, body: str) -> None:
	document = MdaiFile.from_text(f"# Book Harness\n\n---\n\n{body}\n")
	monkeypatch.setattr(connector, "instance_document", lambda *, preference: document)


def _connectors_on(*, monkeypatch, on: set[str] | None) -> None:
	monkeypatch.setattr(
		connector, "instance_path", lambda: Path("Default Harness.mdai")
	)
	monkeypatch.setattr(connector, "connectors_on", lambda *, preference: on)
	monkeypatch.setattr(
		connector, "connectors_address", lambda *, preference: _ADDRESS
	)
