import os
import re
import subprocess
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

import ide_py_module
import operating_system_py_module


_TIMEOUT_SECONDS = 30
_run = subprocess.run


def _request(line: list[str]) -> str:
	try:
		result = _run(
			line,
			stdin=subprocess.DEVNULL,
			capture_output=True,
			text=True,
			errors="replace",
			timeout=_TIMEOUT_SECONDS,
		)
	except subprocess.TimeoutExpired as exc:
		raise ide_py_module.IdeError(f"{line[0]} did not answer within {_TIMEOUT_SECONDS} seconds") from exc
	except OSError as exc:
		raise ide_py_module.IdeError(f"Could not run {line[0]}: {exc}") from exc
	# The remote CLI can decline an open request and still exit successfully.
	if result.stdout.startswith("Command is only available in WSL or inside a Visual Studio Code terminal"):
		raise ide_py_module.IdeError("The editor command has no session. Try again in a terminal inside the editor.")
	if result.returncode or "Error when invoking the open command:" in result.stderr:
		reason = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
		if "vscode-ipc" in reason and "ENOENT" in reason:
			raise ide_py_module.IdeError("The terminal lost its editor window. Try again in a new terminal in that window.")
		raise ide_py_module.IdeError(f"{line[0]} refused the request: {reason}")
	return result.stdout.strip()


def launch(path: Path | None = None) -> None:
	line = [ide_py_module.cli()]
	if path is not None:
		line.append(str(path.absolute()))
	_request(line)


def _system() -> str:
	try:
		return operating_system_py_module.this_system()
	except operating_system_py_module.OperatingSystemError as exc:
		raise ide_py_module.IdeError(str(exc)) from exc


def _distribution() -> str:
	name = os.environ.get("WSL_DISTRO_NAME")
	if name:
		return name
	# A scheduled process has no login variables. Its Linux root still has a Windows share.
	root = PureWindowsPath(_request(["wslpath", "-w", "/"]))
	if not root.drive.startswith("\\\\") or not root.is_absolute():
		raise ide_py_module.IdeError("Could not identify the WSL distribution for the editor link")
	return root.drive.rsplit("\\", 1)[-1]


def path_link(path: Path) -> str:
	path = path.absolute()
	scheme = ide_py_module.url_scheme()
	encoded = quote(path.as_posix())
	folder = path.is_dir()
	if _system() == "WSL OS":
		# The Windows editor recognizes a remote file by its line and column.
		authority = "wsl+" + quote(_distribution(), safe="")
		suffix = "" if folder else ":1:1"
		return f"{scheme}://vscode-remote/{authority}{encoded}{suffix}"
	if folder and not encoded.endswith("/"):
		encoded += "/"
	return f"{scheme}://file{encoded}"


def extension_link(extension_id: str, *, destination: str) -> str:
	if not re.fullmatch(r"[\w-]+\.[\w-]+", extension_id):
		raise ValueError("An editor extension needs its ID")
	if not destination or re.match(r"/|[a-zA-Z][a-zA-Z0-9+.-]*:", destination) or any(c.isspace() for c in destination):
		raise ValueError("An extension destination must be relative and URL-encoded")
	return f"{ide_py_module.url_scheme()}://{extension_id}/{destination}"


def launch_extension(extension_id: str, *, destination: str) -> None:
	link = extension_link(extension_id, destination=destination)
	if re.search(r"<[^<>]+>", destination):
		raise ValueError("Fill in each slot before opening an extension destination")
	opener = "open" if _system() == "Mac OS" else "xdg-open"
	_request([opener, link])
