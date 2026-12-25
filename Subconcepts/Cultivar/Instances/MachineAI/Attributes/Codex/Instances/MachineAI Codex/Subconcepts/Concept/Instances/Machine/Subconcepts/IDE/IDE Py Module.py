import json
import re
import shlex
import subprocess
from pathlib import Path

from py_lib_py_module import CommittedFiles
from concept_reference_py_module import CONCEPT_REFERENCE_RE, is_concept_name_shape
from mdai_file_py_module import MdaiError, MdaiFile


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
_run = subprocess.run


class IdeError(RuntimeError):
	pass


def _instance_path(source: CommittedFiles) -> Path:
	try:
		home = source.named(f"{_CONCEPT}.mdai")
		support = MdaiFile.from_text(source.read_text(home)).get_mdai_heading("Support")
	except (OSError, MdaiError, RuntimeError, UnicodeError) as error:
		raise IdeError("Cannot read `@IDE - Support`") from error
	names = CONCEPT_REFERENCE_RE.findall(support.mdai_heading_body_text)
	if len(names) != 1 or not is_concept_name_shape(names[0]):
		raise IdeError("`@IDE - Support` must name one `@Instance`")
	name = names[0]
	path = home.parent / "Instances" / name / f"{name}.mdai"
	if path.relative_to(source.root).as_posix() not in source.paths:
		raise IdeError(f"`@IDE - Support` names {name}, which is missing from {path}")
	return path


def instance_path() -> Path:
	return _instance_path(CommittedFiles())


def _editor() -> MdaiFile:
	source = CommittedFiles()
	path = _instance_path(source)
	return MdaiFile.from_text(source.read_text(path))


def _body(editor: MdaiFile, *, heading: str) -> str:
	node = editor.get_mdai_heading(heading, required=False)
	if node is None:
		raise IdeError(f"{editor.mdai_file_title} has no {heading}")
	return node.mdai_heading_body_text


def _first_code_span(editor: MdaiFile, *, heading: str) -> str:
	spans = _CODE_SPAN.findall(_body(editor, heading=heading))
	if not spans or not spans[0].strip():
		raise IdeError(f"{editor.mdai_file_title} gives no value under {heading}")
	return spans[0].strip()


def cli() -> str:
	return _first_code_span(_editor(), heading=_CLI)


def url_scheme() -> str:
	return _first_code_span(_editor(), heading=_URL_SCHEME)


def request(line: list[str], *, timeout: int = 30) -> str:
	try:
		result = _run(
			line,
			stdin=subprocess.DEVNULL,
			capture_output=True,
			text=True,
			errors="replace",
			timeout=timeout,
		)
	except subprocess.TimeoutExpired as exc:
		raise IdeError(f"{line[0]} did not answer within {timeout} seconds") from exc
	except OSError as exc:
		raise IdeError(f"Could not run {line[0]}: {exc}") from exc
	# The remote CLI can decline a request and still exit successfully.
	if result.stdout.startswith("Command is only available in WSL or inside a Visual Studio Code terminal"):
		raise IdeError("The editor command has no session. Try again in a terminal inside the editor.")
	if result.returncode or re.search(r"Error when invoking the (?:open|extension management) command:", result.stderr):
		reason = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
		if "vscode-ipc" in reason and "ENOENT" in reason:
			raise IdeError("The terminal lost its editor window. Try again in a new terminal in that window.")
		raise IdeError(f"{line[0]} refused the request: {reason}")
	return result.stdout.strip()


def _extension_line(kind: str, *, value: str | None) -> list[str]:
	editor = _editor()
	command = _first_code_span(editor, heading=_CLI)
	lines = []
	for span in _CODE_SPAN.findall(_body(editor, heading=_EXTENSIONS)):
		words = span.split()
		if len(words) > 1 and words[0] == command:
			lines.append(span)
	if len(lines) != len(_EXTENSION_LINES):
		raise IdeError(
			f"{editor.mdai_file_title} gives {len(lines)} `{command}` line(s) under {_EXTENSIONS}, "
			f"where it gives one each to {', '.join(_EXTENSION_LINES)}"
		)
	line = lines[_EXTENSION_LINES.index(kind)]
	# A `<...>` in the line is the value the caller fills in.
	words = shlex.split(_SLOT.sub(_SLOT_MARK, line))
	if words.count(_SLOT_MARK) != (0 if value is None else 1):
		raise IdeError(f"{editor.mdai_file_title} gives {line!r} to {kind}, which does not take one value")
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
	editor = _editor()
	spans = [span.strip() for span in _CODE_SPAN.findall(_body(editor, heading=_RECOMMENDED_EXTENSIONS))]
	if len(spans) < 2 or not all(spans[:2]):
		raise IdeError(
			f"{editor.mdai_file_title} gives no file and key under {_RECOMMENDED_EXTENSIONS}"
		)
	return spans[0], spans[1]


def recommended_extensions_path() -> str:
	return _recommended_extensions_spans()[0].lstrip("/")


def recommended_extensions_text(extension_ids: list[str]) -> str:
	key = _recommended_extensions_spans()[1]
	return json.dumps({key: extension_ids}, indent="\t") + "\n"
