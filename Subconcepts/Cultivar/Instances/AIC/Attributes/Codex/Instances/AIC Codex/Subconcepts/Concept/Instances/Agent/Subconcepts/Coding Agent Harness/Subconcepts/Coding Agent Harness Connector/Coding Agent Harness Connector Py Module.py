import json
import re
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from threading import Timer

import py_bootstrap
import dependency_py_module
from coding_agent_harness_py_module import CodingAgentHarnessError, instance_document, instance_path
from mdai_file_py_module import MdaiError


_SECONDS = 120
_CLAUDE = "Claude Code Harness"
_CODEX = "Codex Harness"
_COMMANDS = {_CLAUDE: "claude", _CODEX: "codex"}
_CONNECTOR_LINE = re.compile(r"^claude\.ai (?P<name>.+?): \S+(?: \([^)]*\))? - (?P<state>.+)$")
_run_process = subprocess.run


def _claude_connectors(binary: str) -> set[str] | None:
	result = _run_process(
		[binary, "mcp", "list"],
		capture_output=True,
		text=True,
		encoding="utf-8",
		errors="replace",
		stdin=subprocess.DEVNULL,
		cwd=py_bootstrap.GROVE_FOLDER_ROOT,
		timeout=_SECONDS,
	)
	if result.returncode != 0:
		return None
	found = set()
	for line in result.stdout.splitlines():
		match = _CONNECTOR_LINE.match(line.strip())
		if match is not None and match.group("state").strip().startswith("✔ Connected"):
			found.add(match.group("name").strip())
	return found


def _query(server: subprocess.Popen, *, number: int, method: str, params: dict) -> dict:
	request = {"id": number, "method": method, "params": params}
	server.stdin.write(json.dumps(request) + "\n")
	server.stdin.flush()
	for line in server.stdout:
		message = json.loads(line)
		if not isinstance(message, dict):
			break
		if message.get("id") != number or "method" in message:
			continue
		if isinstance(message.get("result"), dict):
			return message["result"]
		break
	raise ValueError(f"No reply to {method}")


def _apps(reply: dict) -> list[dict]:
	apps = reply.get("apps")
	if not isinstance(apps, list) or not all(isinstance(app, dict) for app in apps):
		raise ValueError("Cannot read the list of apps")
	return apps


def _installed(server: subprocess.Popen) -> set[str]:
	_query(server, number=1, method="initialize", params={
		"clientInfo": {"name": "cogrove", "title": "CoGrove", "version": "1.0"},
	})
	server.stdin.write('{"method":"initialized","params":{}}\n')
	reply = _query(server, number=2, method="app/installed", params={"forceRefresh": True})
	found = set()
	inspect = set()
	for app in _apps(reply):
		if not isinstance(app.get("enabled"), bool) or not isinstance(app.get("callable"), bool):
			raise ValueError("Missing app status")
		if app["enabled"] and app["callable"]:
			name = app.get("runtimeName")
			if not name or name == "Google Drive":
				inspect.add(app["id"])
			else:
				found.add(name)
	if inspect:
		# A Drive connection can include Docs. Check the actual document tools.
		details = _query(server, number=3, method="app/read", params={
			"appIds": sorted(inspect), "includeTools": True,
		})
		for app in _apps(details):
			inspect.remove(app["id"])
			found.add(app["name"])
			if app["name"] == "Google Drive":
				tools = app["toolSummaries"]
				if not isinstance(tools, list) or not all(isinstance(tool, dict) for tool in tools):
					raise ValueError("Missing document tool status")
				if any(
					tool["name"] in {"get_document", "get_document_text"} and tool.get("isEnabled", True) is True
					for tool in tools
				):
					found.add("Google Docs")
		if inspect:
			raise ValueError("Missing installed app details")
	return found


def _codex_connectors(binary: str) -> set[str]:
	# The deadline covers startup, all replies and shutdown, even on a partial line.
	with subprocess.Popen(
		[binary, "app-server", "--listen", "stdio://"],
		stdin=subprocess.PIPE,
		stdout=subprocess.PIPE,
		stderr=subprocess.DEVNULL,
		text=True,
		encoding="utf-8",
		cwd=py_bootstrap.GROVE_FOLDER_ROOT,
	) as server:
		deadline = Timer(_SECONDS, server.kill)
		deadline.start()
		try:
			installed = _installed(server)
			server.stdin.close()
			server.wait(timeout=2)
			return installed
		finally:
			deadline.cancel()
			if server.poll() is None:
				server.kill()


def connectors_on(*, preference: str | None = None) -> set[str] | None:
	name = instance_path(preference=preference).stem
	if name not in _COMMANDS:
		raise CodingAgentHarnessError(f"Cannot check connectors for {name}")
	binary = shutil.which(_COMMANDS[name])
	if not binary:
		return None
	try:
		return _claude_connectors(binary) if name == _CLAUDE else _codex_connectors(binary)
	except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
		return None


def connectors_address(*, preference: str | None = None) -> str:
	document = instance_document(preference=preference)
	try:
		body = document.get_mdai_heading("Connectors").mdai_heading_body_text
	except (OSError, MdaiError) as error:
		raise CodingAgentHarnessError(f"Cannot read `@{document.mdai_file_title} - Connectors`") from error
	address = body.split("`", 2)
	if len(address) != 3 or not address[1].startswith("https://"):
		raise CodingAgentHarnessError(f"`@{document.mdai_file_title} - Connectors` needs to open on the address of its settings")
	return address[1]


def check_grove(*, root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
	declared = dependency_py_module.declared_names(root, section="Connectors")
	if not declared:
		return "ok", "nothing declared under `@Dependency - Connectors`"
	try:
		harness = instance_path()
		where = connectors_address(preference=harness.stem)
		on = connectors_on(preference=harness.stem)
	except CodingAgentHarnessError as exc:
		return "warn", f"Could not check {', '.join(declared)} for unattended work. {exc}"
	if on is None:
		return "warn", (
			"the `@Coding Agent Harness` cannot be asked which connectors are on, so these go unchecked: "
			f"{', '.join(declared)}; each is turned on at {where}"
		)
	turned_on = {connector.casefold() for connector in on}
	missing = [
		f"{connector} ({', '.join(paths)})"
		for connector, paths in declared.items()
		if connector.casefold() not in turned_on
	]
	if missing:
		return "fail", f"not turned on and connected in {harness.stem}: {'; '.join(missing)}; turn each on at {where}"
	return "ok", ", ".join(declared)
