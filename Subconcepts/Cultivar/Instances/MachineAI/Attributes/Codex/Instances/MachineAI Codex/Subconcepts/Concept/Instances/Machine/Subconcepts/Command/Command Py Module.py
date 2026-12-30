import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import dependency_py_module
import operating_system_py_module


_NAME = re.compile(r"[\w+][\w.+-]*")
_BODY = re.compile(r"(?:>=[ \t]*(\d+(?:\.\d+)*))?\s*(?:On `@([^`]+)`)?")
_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")
_VERSION_SECONDS = 20
_SYSTEM_CLEARS = "the way the `@Operating System` `@Instance` of this `@Machine` says, under Package Manager"


@dataclass(frozen=True)
class RequiredCommand:
	name: str
	floor: tuple[int, ...]
	# Empty where every `@Machine` needs it.
	systems: tuple[str, ...]
	paths: tuple[str, ...]


def required(request: dependency_py_module.Requirement) -> RequiredCommand:
	if not _NAME.fullmatch(request.name):
		raise ValueError(f"{request.path} needs a valid command name, got {request.name!r}")
	match = _BODY.fullmatch(request.value.strip())
	if match is None:
		raise ValueError(
			f"{request.path} declares {request.name} with {request.value!r}. "
			"Give a lowest version as `>=22.12`, one system as On `@Mac OS`, or both in that order"
		)
	floor, system = match.groups()
	if system and system not in {record.name for record in operating_system_py_module.system_records()}:
		raise ValueError(f"{request.path} declares {request.name} on `@{system}`, which is no `@Operating System`")
	return RequiredCommand(
		name=request.name,
		floor=tuple(int(piece) for piece in floor.split(".")) if floor else (),
		systems=(system,) if system else (),
		paths=(request.path,),
	)


def combined(requests: list[dependency_py_module.Requirement]) -> list[RequiredCommand]:
	asked: dict[str, list[RequiredCommand]] = {}
	problems = []
	for request in requests:
		try:
			asked.setdefault(request.name, []).append(required(request))
		except ValueError as exc:
			problems.append(str(exc))
	if problems:
		raise ValueError(" | ".join(problems))
	return [_highest(asked[name]) for name in sorted(asked)]


def _highest(asked: list[RequiredCommand]) -> RequiredCommand:
	everywhere = any(not command.systems for command in asked)
	return RequiredCommand(
		name=asked[0].name,
		floor=max(command.floor for command in asked),
		systems=() if everywhere else tuple(sorted({system for command in asked for system in command.systems})),
		paths=tuple(dict.fromkeys(path for command in asked for path in command.paths)),
	)


def minimums(requests: list[dependency_py_module.Requirement], *, names: tuple[str, ...]) -> dict[str, tuple[int, ...]]:
	wanted = [request for request in requests if request.name in names]
	return {command.name: command.floor for command in combined(wanted) if command.floor}


def _machine_path(root: Path) -> str:
	# A shell that has entered `.venv` finds the `@Grove`'s own `python` and
	# `pip` first, and each of `@Command` is asked of the `@Machine`.
	venv = (root / ".venv").resolve()
	return os.pathsep.join(
		entry
		for entry in os.environ.get("PATH", os.defpath).split(os.pathsep)
		if entry and not Path(entry).resolve().is_relative_to(venv)
	)


def _version_numbers(answer: str) -> tuple[int, ...]:
	# `git version 2.53.0`, `v22.22.1` and `Python 3.14.4` each hold one.
	match = _VERSION_RE.search(answer)
	if match is None:
		return ()
	return tuple(int(piece) for piece in match.group(0).split("."))


def _dotted(numbers: tuple[int, ...]) -> str:
	return ".".join(str(part) for part in numbers)


def _needed_here(command: RequiredCommand) -> bool:
	try:
		return not command.systems or not set(command.systems).isdisjoint(operating_system_py_module.detected_systems())
	except operating_system_py_module.OperatingSystemError as exc:
		raise ValueError(f"cannot tell whether {command.name} is needed here: {exc} ({', '.join(command.paths)})") from exc


def check_commands(root: Path, *, requests: list[dependency_py_module.Requirement]) -> tuple[str, str]:
	path = _machine_path(root)
	found: list[str] = []
	problems: list[str] = []
	for name in sorted({request.name for request in requests}):
		# One unreadable request rules out a verdict for this program alone.
		try:
			(declared,) = combined([request for request in requests if request.name == name])
			needed = _needed_here(declared)
		except ValueError as exc:
			problems.append(str(exc))
			continue
		if not needed:
			continue
		who = ", ".join(declared.paths)
		executable = shutil.which(declared.name, path=path)
		if executable is None:
			problems.append(f"{declared.name} not found on PATH ({who})")
			continue
		try:
			result = subprocess.run(
				[executable, "--version"], capture_output=True, text=True, errors="replace",
				stdin=subprocess.DEVNULL, timeout=_VERSION_SECONDS,
			)
		except (OSError, subprocess.TimeoutExpired) as exc:
			problems.append(f"could not check {executable} ({exc}) ({who})")
			continue
		# A `@Command` such as crontab has no version to give. Starting it is enough.
		if result.returncode and declared.floor:
			problems.append(f"{executable} --version exited {result.returncode} ({who})")
			continue
		version = () if result.returncode else _version_numbers(result.stdout or result.stderr)
		if version[: len(declared.floor)] < declared.floor:
			held = _dotted(version) if version else "names no version"
			problems.append(
				f"{executable} {held}, {_dotted(declared.floor)} or newer is needed ({who})"
			)
			continue
		found.append(f"{declared.name} {_dotted(version)}".strip())
	if problems:
		return "fail", (
			f"{'; '.join(problems)}. Check the path and version where each `@Command` will run. "
			f"Install missing requirements {_SYSTEM_CLEARS}"
		)
	return "ok", ", ".join(found) or "no program is needed here"
