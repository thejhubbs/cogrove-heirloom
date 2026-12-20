import os
import subprocess
import tempfile
from urllib.parse import urlsplit

import operating_system_py_module


_TIMEOUT_SECONDS = 30
_run = subprocess.run


def _ask(url: str, *, command: str, env: dict[str, str] | None = None) -> None:
	try:
		# A browser the opener starts can hold its output open until the browser is closed.
		# A file is waited on by nobody, so the answer comes once the opener itself exits.
		with tempfile.TemporaryFile() as output:
			result = _run(
				[command, url],
				env=env,
				stdin=subprocess.DEVNULL,
				stdout=output,
				stderr=subprocess.STDOUT,
				timeout=_TIMEOUT_SECONDS,
			)
			output.seek(0)
			said = output.read().decode("utf-8", errors="replace").strip()
	except subprocess.TimeoutExpired as exc:
		raise operating_system_py_module.OperatingSystemError(
			f"{command} did not answer within {_TIMEOUT_SECONDS} seconds"
		) from exc
	except OSError as exc:
		raise operating_system_py_module.OperatingSystemError(f"Could not run {command}: {exc}") from exc
	if result.returncode:
		raise operating_system_py_module.OperatingSystemError(
			f"{command} could not open the link: {said or f'exit {result.returncode}'}"
		)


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
