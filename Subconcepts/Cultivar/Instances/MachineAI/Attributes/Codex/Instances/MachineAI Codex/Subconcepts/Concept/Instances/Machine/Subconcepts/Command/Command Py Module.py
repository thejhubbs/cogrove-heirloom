import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import dependency_py_module
import machineai_py_module


_NAME = re.compile(r"[\w+][\w.+-]*")
_FLOOR_RE = re.compile(r">=[ \t]*(\d+(?:\.\d+)*)")
_VERSION_RE = re.compile(r"\d+(?:\.\d+)*")
_VERSION_SECONDS = 20
_SYSTEM_CLEARS = "the way the `@Operating System` `@Instance` of this `@Machine` says, under Package Manager"


def _floor(mdai_heading_body_text: str, *, path: str, command: str) -> tuple[int, ...]:
	text = "".join(mdai_heading_body_text.split())
	if not text:
		return ()
	match = _FLOOR_RE.fullmatch(text)
	if match is None:
		raise ValueError(
			f"{path} declares {command} with {text!r}, "
			"which is not a lowest version. Write one as `>=22.12`"
		)
	return tuple(int(piece) for piece in match.group(1).split("."))


@dataclass(frozen=True)
class DeclaredCommand:
	name: str
	floor: tuple[int, ...]
	paths: tuple[str, ...]


def declared_commands(
	root: Path, *, names: tuple[str, ...] | None = None, problems: list[tuple[str, int, str]] | None = None,
) -> list[DeclaredCommand]:
	items = machineai_py_module.read_group(
		root, kind="Commands", read=lambda answer, group: dependency_py_module.entries(answer, group=group),
	)
	floors: dict[str, tuple[int, ...]] = {}
	paths: dict[str, list[str]] = {}
	failures = []
	invalid = set()
	for item in items:
		if names is not None and item.name not in names:
			continue
		try:
			if not _NAME.fullmatch(item.name):
				raise ValueError(f"{item.path} needs a valid command name, got {item.name!r}")
			floor = _floor(item.value, path=item.path, command=item.name)
		except ValueError as exc:
			invalid.add(item.name)
			failures.append((item.path, item.line, str(exc)))
			continue
		floors[item.name] = max(floors.get(item.name, ()), floor)
		paths.setdefault(item.name, []).append(item.path)
	if problems is not None:
		problems.extend(failures)
	elif failures:
		raise ValueError(" | ".join(detail for _, _, detail in failures))
	# One unreadable floor rules out a verdict for the whole program.
	return [
		DeclaredCommand(name=name, floor=floors[name], paths=tuple(dict.fromkeys(paths[name])))
		for name in sorted(floors.keys() - invalid)
	]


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


def check_commands(root: Path) -> tuple[str, str]:
	failures = []
	commands = declared_commands(root, problems=failures)
	problems = [detail for _, _, detail in failures]
	if not commands and not problems:
		return "ok", "nothing declared under `@MachineAI - Commands`"
	path = _machine_path(root)
	found: list[str] = []
	for declared in commands:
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


def minimums(root: Path, *, names: tuple[str, ...]) -> dict[str, tuple[int, ...]]:
	return {item.name: item.floor for item in declared_commands(root, names=names) if item.floor}
