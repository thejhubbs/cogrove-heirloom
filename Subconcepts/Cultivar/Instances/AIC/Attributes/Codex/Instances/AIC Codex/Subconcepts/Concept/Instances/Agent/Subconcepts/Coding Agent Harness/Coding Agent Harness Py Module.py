import json
import re
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import py_bootstrap
from concept_py_module import Concept
import ide_py_module


# ---------------------------------------------------------------------------
# Claude Code
#
# `@The System` supports one harness, `@Claude Code Harness`. Every value
# particular to it is here, and nothing outside this module names it.
# ---------------------------------------------------------------------------

_INSTANCE = "Claude Code Harness"

# `CLAUDECODE` is left out: Claude Code's IDE extensions set it in their
# integrated terminals, where another AI tool could be running.
_DETECTION = ("CLAUDE_CODE_CHILD_SESSION",)

_BINARY = "claude"
_PROMPT_FLAG = "-p"
_HEADLESS_FLAGS = ("--output-format", "json", "--permission-mode", "bypassPermissions")
_MODEL_FLAG = "--model"
_EFFORT_FLAG = "--effort"

_TIERS = {
	"Assistant Tier": ("opus", "medium"),
	"Coding Tier": ("opus", "high"),
	"Review Tier": ("opus", "xhigh"),
}
_TIER_SUFFIX = " tier"
_OUTPUT_TAIL = 4000

_AI_CHAT_LINKS = {
	"terminal": "claude-cli://open?cwd=<grove>&q=<prompt>",
	"ide": "<scheme>://anthropic.claude-code/open?prompt=<prompt>",
}
_IDE_SCHEME_SLOT = "<scheme>"

# Connectors: `claude mcp list` names each one turned on as
# `claude.ai <name>: <address> - <state>`, among the MCP servers it lists. It
# checks each server over the network as it lists, so it is given time.
_CONNECTORS_ARGS = ("mcp", "list")
_CONNECTOR_PREFIX = "claude.ai "
_CONNECTOR_LINE = re.compile(
	rf"^{re.escape(_CONNECTOR_PREFIX)}(?P<name>.+?): \S+(?: \([^)]*\))? - (?P<state>.+)$"
)
_CONNECTED = "✔ Connected"
_CONNECTORS_SECONDS = 120
_CONNECTORS_ADDRESS = "https://claude.ai/settings/connectors"


class CodingAgentHarnessError(RuntimeError):
	pass


@dataclass(frozen=True)
class _TierFill:
	tier: str
	model: str
	effort: str


@dataclass(frozen=True)
class Reply:
	ok: bool
	text: str
	ai_session_id: str | None
	model: str | None
	raw: dict[str, Any] = field(default_factory=dict)
	exit_code: int = 0
	stderr: str = ""


_run_process = subprocess.run


# ---------------------------------------------------------------------------
# The harness itself
# ---------------------------------------------------------------------------

def instance_path() -> Path:
	return Concept.parse(value=_INSTANCE).to_file_path()


def detected(environ: Mapping[str, str]) -> bool:
	for name in _DETECTION:
		value = environ.get(name)
		if value is not None and str(value).strip():
			return True
	return False


def not_detected_warning() -> str:
	return f"not running in `@{_INSTANCE}`, the one `@Coding Agent Harness` `@The System` supports"


# ---------------------------------------------------------------------------
# Headless Run
# ---------------------------------------------------------------------------

def _tier_fill(tier: str) -> _TierFill:
	name = " ".join(tier.split())
	if not name:
		raise ValueError("tier must name a tier of `@Coding Agent Harness - AI Model Tiers`.")
	if not name.casefold().endswith(_TIER_SUFFIX):
		name = f"{name} Tier"
	for heading, (model, effort) in _TIERS.items():
		if heading.casefold() == name.casefold():
			return _TierFill(tier=heading, model=model, effort=effort)
	known = ", ".join(heading.removesuffix(" Tier") for heading in _TIERS)
	raise CodingAgentHarnessError(f"unknown tier {tier!r}; known: {known}")


def _command(*, prompt: str, fill: _TierFill, environ: Mapping[str, str]) -> list[str]:
	binary = shutil.which(_BINARY, path=environ.get("PATH", ""))
	if not binary:
		raise CodingAgentHarnessError(f"{_BINARY} not found on PATH")
	return [
		binary,
		_PROMPT_FLAG,
		prompt,
		*_HEADLESS_FLAGS,
		_MODEL_FLAG,
		fill.model,
		_EFFORT_FLAG,
		fill.effort,
	]


def _tail(text: str | None) -> str:
	return (text or "")[-_OUTPUT_TAIL:]


def _reply(stdout: str, *, exit_code: int, stderr: str, fill: _TierFill) -> Reply:
	try:
		raw = json.loads(stdout)
	except json.JSONDecodeError as exc:
		problem = f"did not return valid JSON: {exc}"
	else:
		if isinstance(raw, dict):
			return Reply(
				ok=exit_code == 0 and not raw.get("is_error", False),
				text=str(raw.get("result", "")),
				ai_session_id=raw.get("session_id"),
				model=raw.get("model", fill.model),
				raw=raw,
				exit_code=exit_code,
				stderr=_tail(stderr),
			)
		problem = f"returned JSON that is not an object: {type(raw).__name__}"
	return Reply(
		ok=False,
		text=f"{_BINARY} {problem}; stdout: {_tail(stdout)}",
		ai_session_id=None,
		model=None,
		exit_code=exit_code,
		stderr=_tail(stderr),
	)


def run_headless(
	*,
	prompt: str,
	tier: str,
	environ: Mapping[str, str],
	timeout: float | None,
) -> Reply:
	fill = _tier_fill(tier)
	argv = _command(prompt=prompt, fill=fill, environ=environ)
	try:
		result = _run_process(
			argv,
			capture_output=True,
			text=True,
			encoding="utf-8",
			stdin=subprocess.DEVNULL,
			env=dict(environ),
			cwd=py_bootstrap.GROVE_FOLDER_ROOT,
			timeout=timeout,
		)
	except subprocess.TimeoutExpired as exc:
		raise CodingAgentHarnessError(
			f"{_BINARY} timed out after {timeout}s and was killed"
		) from exc
	except FileNotFoundError as exc:
		raise CodingAgentHarnessError(f"failed to execute {_BINARY}: {exc}") from exc
	return _reply(result.stdout, exit_code=result.returncode, stderr=result.stderr, fill=fill)


# ---------------------------------------------------------------------------
# Connectors
# ---------------------------------------------------------------------------

def _connectors(listing: str) -> set[str]:
	found: set[str] = set()
	for line in listing.splitlines():
		match = _CONNECTOR_LINE.match(line.strip())
		if match is not None and match.group("state").strip().startswith(_CONNECTED):
			found.add(match.group("name").strip())
	return found


def connectors_on() -> set[str] | None:
	binary = shutil.which(_BINARY)
	if not binary:
		return None
	try:
		result = _run_process(
			[binary, *_CONNECTORS_ARGS],
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			stdin=subprocess.DEVNULL,
			cwd=py_bootstrap.GROVE_FOLDER_ROOT,
			timeout=_CONNECTORS_SECONDS,
		)
	except (OSError, subprocess.TimeoutExpired):
		return None
	if result.returncode != 0:
		return None
	return _connectors(result.stdout)


def connectors_address() -> str:
	return _CONNECTORS_ADDRESS


# ---------------------------------------------------------------------------
# `@AI Chat - Link`
# ---------------------------------------------------------------------------

def ai_chat_links() -> dict[str, str]:
	# The extension of the harness in the `@IDE` answers the scheme of the `@IDE`.
	scheme = ide_py_module.url_scheme()
	return {kind: link.replace(_IDE_SCHEME_SLOT, scheme) for kind, link in _AI_CHAT_LINKS.items()}
