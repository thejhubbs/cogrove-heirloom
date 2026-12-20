import shlex
import subprocess
from collections.abc import Sequence
from pathlib import Path

import operating_system_py_module


class _Crontab:
	@staticmethod
	def _escaped(text: str) -> str:
		# cron reads a percent sign as a line break, unless a backslash stands before it.
		return text.replace("%", "\\%")

	@classmethod
	def _marker(cls, name: str) -> str:
		return cls._escaped(f"# {name}")

	@staticmethod
	def _answer(arguments: Sequence[str], *, text: str | None = None) -> subprocess.CompletedProcess[str]:
		try:
			return subprocess.run(["crontab", *arguments], input=text, capture_output=True, text=True)
		except OSError as exc:
			raise operating_system_py_module.OperatingSystemError(f"`crontab` does not run here: {exc}") from exc

	@classmethod
	def _read(cls) -> list[str]:
		result = cls._answer(["-l"])
		if result.returncode == 0:
			return result.stdout.splitlines()
		reason = result.stderr.strip()
		message = reason.removeprefix("crontab: ")
		if result.returncode == 1 and not result.stdout and message.startswith("no crontab for ") and "\n" not in message:
			return []
		# A write replaces the whole table. Never guess that an unreadable one is empty.
		detail = reason or f"exit {result.returncode}"
		raise operating_system_py_module.OperatingSystemError(f"`crontab` could not list the timers: {detail}")

	@classmethod
	def _write(cls, lines: Sequence[str]) -> None:
		result = cls._answer(["-"], text="".join(f"{line}\n" for line in lines))
		if result.returncode != 0:
			raise operating_system_py_module.OperatingSystemError(f"`crontab` refused the change: {result.stderr.strip()}")

	@classmethod
	def _others(cls, name: str) -> list[str]:
		return [line for line in cls._read() if not line.endswith(cls._marker(name))]

	@classmethod
	def is_on(cls, name: str) -> bool:
		return any(line.endswith(cls._marker(name)) for line in cls._read())

	@classmethod
	def turn_on(cls, name: str, *, folder: Path, command_line: Sequence[str]) -> None:
		command = cls._escaped(f"cd {shlex.quote(str(folder))} && {shlex.join(command_line)}")
		cls._write([*cls._others(name), f"* * * * * {command} >/dev/null 2>&1 {cls._marker(name)}"])

	@classmethod
	def turn_off(cls, name: str) -> None:
		cls._write(cls._others(name))


_WAYS = {
	"Unix OS": _Crontab,
	"Ubuntu OS": _Crontab,
	"WSL OS": _Crontab,
	"Mac OS": _Crontab,
	"Windows OS": None,
}


def _way() -> type[_Crontab]:
	return operating_system_py_module.way_here(_WAYS, job="run a timer")


def timer_is_on(name: str) -> bool:
	return _way().is_on(name)


def turn_timer_on(name: str, *, folder: Path, command_line: Sequence[str]) -> None:
	_way().turn_on(name, folder=folder, command_line=command_line)


def turn_timer_off(name: str) -> None:
	_way().turn_off(name)
