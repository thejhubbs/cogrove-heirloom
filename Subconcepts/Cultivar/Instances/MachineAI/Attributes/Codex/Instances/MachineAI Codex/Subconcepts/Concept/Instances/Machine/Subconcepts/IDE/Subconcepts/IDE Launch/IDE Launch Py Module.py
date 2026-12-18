import os
import re
from pathlib import Path, PureWindowsPath
from urllib.parse import quote

import ide_extension_management_py_module as extensions
import ide_py_module
import operating_system_link_py_module
import operating_system_py_module


def launch(path: Path | None = None) -> None:
	line = [ide_py_module.cli()]
	if path is not None:
		line.append(str(path.absolute()))
	ide_py_module.request(line)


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
	root = PureWindowsPath(ide_py_module.request(["wslpath", "-w", "/"]))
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
	extensions.extension_key(extension_id)
	if not destination or re.match(r"/|[a-zA-Z][a-zA-Z0-9+.-]*:", destination) or any(c.isspace() for c in destination):
		raise ValueError("An extension destination must be relative and URL-encoded")
	return f"{ide_py_module.url_scheme()}://{extension_id}/{destination}"


def launch_extension(extension_id: str, *, destination: str) -> None:
	link = extension_link(extension_id, destination=destination)
	if re.search(r"<[^<>]+>", destination):
		raise ValueError("Fill in each slot before opening an extension destination")
	try:
		operating_system_link_py_module.open_link(link)
	except operating_system_py_module.OperatingSystemError as exc:
		raise ide_py_module.IdeError(str(exc)) from exc
