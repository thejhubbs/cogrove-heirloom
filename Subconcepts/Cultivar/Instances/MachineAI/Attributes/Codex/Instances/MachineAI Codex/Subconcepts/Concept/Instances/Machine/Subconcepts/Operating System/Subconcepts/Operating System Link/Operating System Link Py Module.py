import os
import subprocess
from urllib.parse import urlsplit

import operating_system_py_module


_TIMEOUT_SECONDS = 30
_run = subprocess.run


def _ask(url: str, *, command: str, env: dict[str, str] | None = None) -> None:
	try:
		result = _run(
			[command, url],
			env=env,
			stdin=subprocess.DEVNULL,
			capture_output=True,
			text=True,
			errors="replace",
			timeout=_TIMEOUT_SECONDS,
		)
	except subprocess.TimeoutExpired as exc:
		raise operating_system_py_module.OperatingSystemError(
			f"{command} did not answer within {_TIMEOUT_SECONDS} seconds"
		) from exc
	except OSError as exc:
		raise operating_system_py_module.OperatingSystemError(f"Could not run {command}: {exc}") from exc
	if result.returncode:
		reason = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
		raise operating_system_py_module.OperatingSystemError(f"{command} could not open the link: {reason}")


def _desktop(url: str) -> None:
	_ask(url, command="xdg-open")


def _wsl(url: str) -> None:
	# A scheduled process lacks the Windows folders xdg-open uses to find
	# explorer.exe and rundll32.exe. Supply them only to the child.
	path = os.pathsep.join([*os.get_exec_path(), "/mnt/c/Windows", "/mnt/c/Windows/System32"])
	_ask(url, command="xdg-open", env={**os.environ, "PATH": path})


def _mac(url: str) -> None:
	_ask(url, command="open")


_WAYS = {
	"Unix OS": _desktop,
	"Ubuntu OS": _desktop,
	"WSL OS": _wsl,
	"Mac OS": _mac,
	"Windows OS": None,
}


def open_link(url: str) -> None:
	if not isinstance(url, str) or any(c.isspace() or not c.isprintable() for c in url):
		raise ValueError("A link needs a URL without unescaped spaces or control characters")
	parts = urlsplit(url)
	if not parts.scheme or not (parts.netloc or parts.path):
		raise ValueError("A link needs a URL with a scheme and a destination")
	open_here = operating_system_py_module.way_here(_WAYS, job="open a link")
	open_here(url)
