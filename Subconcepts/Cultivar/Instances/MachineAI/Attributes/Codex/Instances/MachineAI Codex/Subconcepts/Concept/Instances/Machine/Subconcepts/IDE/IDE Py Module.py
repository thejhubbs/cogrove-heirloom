import json
import re
import shlex
from pathlib import Path

from concept_py_module import Concept
from mdai_file_py_module import MdaiFile


# `@The System` answers for one `@IDE`, and its `@Instance` is the one file that
# names the product. Each value here is read from that file, so a move to another
# editor writes its `@Instance` and changes nothing in this module.

_CONCEPT = "IDE"
_CLI = "CLI"
_URL_SCHEME = "URL Scheme"
_EXTENSIONS = "Extensions"
_RECOMMENDED_EXTENSIONS = "Recommended Extensions"
# The order `@IDE File Template` gives the lines under Extensions.
_EXTENSION_LINES = ("install", "list", "uninstall")
_CODE_SPAN = re.compile(r"`([^`\n]+)`")
_SLOT = re.compile(r"<[^>\n]*>")
_SLOT_MARK = "\x00"


class IdeError(RuntimeError):
	pass


def instance_path() -> Path:
	folder = Concept.parse(value=_CONCEPT).collector("Instances")
	found = (
		[child / f"{child.name}.mdai" for child in sorted(folder.iterdir())]
		if folder.is_dir()
		else []
	)
	found = [path for path in found if path.is_file()]
	if len(found) != 1:
		names = ", ".join(path.stem for path in found) or "none"
		raise IdeError(f"`@{_CONCEPT}` answers for one `@Instance`; found {names}")
	return found[0]


def _body(mdai_heading: str) -> str:
	path = instance_path()
	node = MdaiFile.from_path(path).get_mdai_heading(mdai_heading, required=False)
	if node is None:
		raise IdeError(f"{path.stem} has no {mdai_heading}")
	return node.mdai_heading_body_text


def _first_code_span(mdai_heading: str) -> str:
	spans = _CODE_SPAN.findall(_body(mdai_heading))
	if not spans or not spans[0].strip():
		raise IdeError(f"{instance_path().stem} gives no value under {mdai_heading}")
	return spans[0].strip()


def cli() -> str:
	return _first_code_span(_CLI)


def url_scheme() -> str:
	return _first_code_span(_URL_SCHEME)


def _extension_line(kind: str, *, value: str | None) -> list[str]:
	command = cli()
	lines = []
	for span in _CODE_SPAN.findall(_body(_EXTENSIONS)):
		words = span.split()
		if len(words) > 1 and words[0] == command:
			lines.append(span)
	if len(lines) != len(_EXTENSION_LINES):
		raise IdeError(
			f"{instance_path().stem} gives {len(lines)} `{command}` line(s) under {_EXTENSIONS}, "
			f"where it gives one each to {', '.join(_EXTENSION_LINES)}"
		)
	line = lines[_EXTENSION_LINES.index(kind)]
	# A `<...>` in the line is the value the caller fills in.
	words = shlex.split(_SLOT.sub(_SLOT_MARK, line))
	if words.count(_SLOT_MARK) != (0 if value is None else 1):
		raise IdeError(f"{instance_path().stem} gives {line!r} to {kind}, which does not take one value")
	return [value if word == _SLOT_MARK else word for word in words]


def install_extension_line(source: Path | str) -> list[str]:
	# A packaged file by its path, or an extension by its ID.
	return _extension_line("install", value=str(source))


def list_extensions_line() -> list[str]:
	return _extension_line("list", value=None)


def uninstall_extension_line(extension_id: str) -> list[str]:
	return _extension_line("uninstall", value=extension_id)


def _recommended_extensions_spans() -> tuple[str, str]:
	# The file, then the key of the JSON object that lists each extension.
	spans = [span.strip() for span in _CODE_SPAN.findall(_body(_RECOMMENDED_EXTENSIONS))]
	if len(spans) < 2 or not all(spans[:2]):
		raise IdeError(
			f"{instance_path().stem} gives no file and key under {_RECOMMENDED_EXTENSIONS}"
		)
	return spans[0], spans[1]


def recommended_extensions_path() -> str:
	return _recommended_extensions_spans()[0].lstrip("/")


def recommended_extensions_text(extension_ids: list[str]) -> str:
	key = _recommended_extensions_spans()[1]
	return json.dumps({key: extension_ids}, indent="\t") + "\n"
