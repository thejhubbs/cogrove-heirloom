import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import dependency_py_module


_NAME = re.compile(r"[\w+][\w.+-]*")
_FLOOR_RE = re.compile(r">=[ \t]*(\d+(?:\.\d+)*)")
_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")
_VERSION_SECONDS = 20
_SYSTEM_CLEARS = "the way the `@Operating System` `@Instance` of this `@Machine` says, under Package Manager"


@dataclass(frozen=True)
class RequiredCommand:
	name: str
	floor: tuple[int, ...]
	paths: tuple[str, ...]


def minimum(request: dependency_py_module.Requirement) -> tuple[int, ...]:
	if not _NAME.fullmatch(request.name):
		raise ValueError(f"{request.path} needs a valid command name, got {request.name!r}")
	text = "".join(request.value.split())
	if not text:
		return ()
	match = _FLOOR_RE.fullmatch(text)
	if match is None:
		raise ValueError(
			f"{request.path} declares {request.name} with {text!r}, "
			"which is not a lowest version. Write one as `>=22.12`"
		)
	return tuple(int(piece) for piece in match.group(1).split("."))


def combined(requests: list[dependency_py_module.Requirement]) -> list[RequiredCommand]:
	floors: dict[str, tuple[int, ...]] = {}
	paths: dict[str, list[str]] = {}
	problems = []
	for request in requests:
		try:
			floor = minimum(request)
		except ValueError as exc:
			problems.append(str(exc))
			continue
		floors[request.name] = max(floors.get(request.name, ()), floor)
		paths.setdefault(request.name, []).append(request.path)
	if problems:
		raise ValueError(" | ".join(problems))
	return [
		RequiredCommand(name=name, floor=floors[name], paths=tuple(dict.fromkeys(paths[name])))
		for name in sorted(floors)
	]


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


def check_commands(root: Path, *, requests: list[dependency_py_module.Requirement]) -> tuple[str, str]:
	if not requests:
		return "ok", "nothing declared under `@MachineAI - Commands`"
	path = _machine_path(root)
	found: list[str] = []
	problems: list[str] = []
	for name in sorted({request.name for request in requests}):
		# One unreadable minimum rules out a verdict for this program alone.
		try:
			(declared,) = combined([request for request in requests if request.name == name])
		except ValueError as exc:
			problems.append(str(exc))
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
	return "ok", ", ".join(found)
