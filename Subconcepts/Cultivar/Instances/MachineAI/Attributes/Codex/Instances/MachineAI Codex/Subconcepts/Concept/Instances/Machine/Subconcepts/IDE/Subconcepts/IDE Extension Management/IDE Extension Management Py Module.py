import re
import shlex
from pathlib import Path

import ide_py_module


def extension_key(extension_id: str) -> str:
	if not re.fullmatch(r"\w[\w-]*\.\w[\w-]*", extension_id):
		raise ValueError(f"Invalid editor extension ID: {extension_id!r}")
	return extension_id.casefold()


def installed() -> set[str]:
	reply = ide_py_module.request(ide_py_module.list_extensions_line())
	keys = set()
	for line in reply.splitlines():
		line = line.strip()
		if not line or re.fullmatch(r"Extensions installed on .+:", line):
			continue
		try:
			keys.add(extension_key(line))
		except ValueError as exc:
			# Even a partial list could send the caller to install an extension it has.
			raise ide_py_module.IdeError(f"Could not read the editor's extension list: {line}") from exc
	return keys


def install_command(extension_id: str) -> str:
	extension_key(extension_id)
	return shlex.join(ide_py_module.install_extension_line(extension_id))


def install(extension_id: str, *, package: Path | None = None) -> None:
	key = extension_key(extension_id)
	source = extension_id if package is None else package.absolute()
	ide_py_module.request(ide_py_module.install_extension_line(source), timeout=120)
	if key not in installed():
		raise ide_py_module.IdeError(f"The editor did not list {extension_id} after installation")


def uninstall(extension_id: str) -> None:
	key = extension_key(extension_id)
	ide_py_module.request(ide_py_module.uninstall_extension_line(extension_id))
	if key in installed():
		raise ide_py_module.IdeError(f"The editor still lists {extension_id} after removal")


def recommend(root: Path, *, extension_ids: list[str], check_only: bool = False) -> str | None:
	names = {}
	for name in extension_ids:
		names.setdefault(extension_key(name), name)
	text = ide_py_module.recommended_extensions_text([names[key] for key in sorted(names)])
	relative = ide_py_module.recommended_extensions_path()
	path = root / relative
	try:
		if path.is_file() and path.read_text(encoding="utf-8") == text:
			return None
		if not check_only:
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_text(text, encoding="utf-8", newline="\n")
	except (OSError, UnicodeError) as exc:
		raise ide_py_module.IdeError(f"Could not manage extension recommendations in {path}: {exc}") from exc
	return relative
