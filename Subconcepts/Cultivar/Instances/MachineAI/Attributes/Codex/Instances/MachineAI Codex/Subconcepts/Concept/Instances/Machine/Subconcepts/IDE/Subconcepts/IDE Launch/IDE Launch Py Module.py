import re
from pathlib import Path

import ide_extension_management_py_module as extensions
import ide_py_module


def launch(path: Path | None = None) -> None:
	line = [ide_py_module.cli()]
	if path is not None:
		line.append(str(path.absolute()))
	ide_py_module.request(line)


def extension_link(extension_id: str, *, destination: str) -> str:
	extensions.extension_key(extension_id)
	if not destination or re.match(r"/|[a-zA-Z][a-zA-Z0-9+.-]*:", destination) or any(c.isspace() for c in destination):
		raise ValueError("An extension destination must be relative and URL-encoded")
	return f"{ide_py_module.url_scheme()}://{extension_id}/{destination}"
