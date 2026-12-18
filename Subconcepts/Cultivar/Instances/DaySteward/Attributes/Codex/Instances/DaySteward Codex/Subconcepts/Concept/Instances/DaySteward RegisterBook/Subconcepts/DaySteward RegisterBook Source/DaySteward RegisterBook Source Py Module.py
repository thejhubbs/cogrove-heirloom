import http.client
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

import py_bootstrap

import system_probe_py_module
from mdai_file_py_module import MdaiFile

CONCEPT = "DaySteward RegisterBook Source"
_REGISTERBOOK = "DaySteward RegisterBook"
_PREFERENCES = " Preferences"

_SYNC_STATE = "Sync State"
# Each value of a Sync State by its `@Mdai Heading`, in the order they are written.
_STATE_MDAI_HEADINGS = {
	"last_successful_read": "Last Successful Read",
	"last_error": "Last Error",
	"read_began": "Read Began",
}
_STAMP_WIDTH = len("YYYY-MM-DDTHH:MM:SS")
_ERROR_LIMIT = 500
# The same for every kind, so closing a read needs only the source to find what
# the `@Py Script` of its kind read.
_READ_FILES = ".cache/daysteward-information-source"
_FETCH_SECONDS = 30
_FETCH_LIMIT = 10 * 1024 * 1024
# A generic name, so a source's host learns nothing of the `@Grove` that reads it.
_USER_AGENT = "reader/1.0"
_FETCHED_SCHEMES = ("http", "https")


def _scan() -> list[dict]:
	return system_probe_py_module.scan_system_probe_records()


def records() -> list[dict]:
	scanned = _scan()
	kinds = {
		system_probe_record["concept"]
		for system_probe_record in scanned
		if system_probe_record["concept_kind"] == "variant" and system_probe_record["parent_concept"] == CONCEPT
	}
	found = [
		{"name": system_probe_record["concept"], "kind": system_probe_record["parent_concept"], "path": system_probe_record["path"]}
		for system_probe_record in scanned
		if system_probe_record["concept_kind"] == "artifact"
		and system_probe_record["facet"] == "spec"
		and system_probe_record["parent_concept"] in kinds
	]
	return sorted(found, key=lambda record: record["name"].casefold())


def record(source: str) -> dict:
	if not isinstance(source, str) or not source.strip():
		raise ValueError("A source is named by the name of its `@Artifact`.")
	every = records()
	for found in every:
		if found["name"].casefold() == source.strip().casefold():
			return found
	names = ", ".join(found["name"] for found in every) or "none"
	raise ValueError(f"No source is named {source!r}. The sources, by name: {names}.")


def _document(record: dict) -> MdaiFile:
	return MdaiFile.from_path(py_bootstrap.GROVE_FOLDER_ROOT / record["path"])


def registerbook(record: dict) -> str | None:
	# A source names what it feeds by the title of its one preferences `@Mdai Body Section`.
	names = sorted(
		system_probe_record["concept"]
		for system_probe_record in _scan()
		if system_probe_record["concept_kind"] == "variant"
		and system_probe_record["parent_concept"] == _REGISTERBOOK
		and system_probe_record["facet"] == "spec"
	)
	doc = _document(record)
	fed = [name for name in names if doc.get_mdai_heading(f"{name}{_PREFERENCES}", required=False) is not None]
	if len(fed) > 1:
		raise ValueError(
			f"{record['name']} holds preferences for {', '.join(fed)}. A source feeds one "
			"`@DaySteward RegisterBook`, so a place that feeds more is set up as one source for each."
		)
	return fed[0] if fed else None


def mdai_body_section_text(record: dict, *, mdai_body_section_title: str) -> str | None:
	mdai_body_section = _document(record).get_mdai_heading(mdai_body_section_title, required=False)
	return (mdai_body_section.mdai_heading_body_text or None) if mdai_body_section is not None else None


def mdai_heading_texts(record: dict, *, mdai_body_section_title: str) -> dict[str, str | None]:
	mdai_body_section = _document(record).get_mdai_heading(mdai_body_section_title, required=False)
	if mdai_body_section is None:
		return {}
	return {held.mdai_heading: held.mdai_heading_body_text or None for held in mdai_body_section.mdai_headings}


def written_address(text: str | None) -> str | None:
	# The first line, without the backticks or brackets an address is often written in.
	lines = (text or "").strip().splitlines()
	return (lines[0].strip().strip("`<>").strip() or None) if lines else None


def _state(doc: MdaiFile) -> dict:
	state: dict = {}
	for name, mdai_heading in _STATE_MDAI_HEADINGS.items():
		mdai_heading_node = doc.get_mdai_heading(_SYNC_STATE, mdai_heading, required=False)
		state[name] = (mdai_heading_node.mdai_heading_body_text or None) if mdai_heading_node is not None else None
	return state


def _shown(state: dict) -> dict:
	shown = dict(state)
	error = shown["last_error"]
	# An error is held as its time, a space, and its line.
	shown["last_error_at"] = error[:_STAMP_WIDTH] if error else None
	shown["last_error"] = error[_STAMP_WIDTH + 1 :] if error else None
	return shown


def sync_state(record: dict) -> dict:
	return _shown(_state(_document(record)))


def _write(doc: MdaiFile, *, state: dict) -> dict:
	mdai_heading_body: list[str] = []
	for name, mdai_heading in _STATE_MDAI_HEADINGS.items():
		if state[name]:
			mdai_heading_body += [f"### {mdai_heading}", "", state[name], ""]
	doc.upsert_mdai_heading(_SYNC_STATE, mdai_heading_body=mdai_heading_body)
	doc.write()
	return _shown(state)


def _stamp(now: datetime) -> str:
	return now.isoformat(timespec="seconds")


def read_began(record: dict, *, now: datetime) -> dict:
	doc = _document(record)
	state = _state(doc)
	# A read opened over one that never closed keeps the earlier time, so the
	# next read starts no later than the one that was lost.
	if state["read_began"] is not None:
		return _shown(state)
	state["read_began"] = _stamp(now)
	return _write(doc, state=state)


def read_closed(record: dict) -> dict:
	doc = _document(record)
	state = _state(doc)
	if state["read_began"] is None:
		raise ValueError(f"No read of {record['name']} is open. A read is opened before it closes.")
	state = {"last_successful_read": state["read_began"], "last_error": None, "read_began": None}
	return _write(doc, state=state)


def read_failed(record: dict, *, error: str, now: datetime) -> dict:
	# One line with no backtick, so no text from outside is read as Mdai.
	line = " ".join(str(error).replace("`", "'").split())[:_ERROR_LIMIT]
	if not line:
		raise ValueError("A failed read says why it failed.")
	doc = _document(record)
	state = _state(doc)
	state["last_error"] = f"{_stamp(now)} {line}"
	state["read_began"] = None
	return _write(doc, state=state)


def read_file_path(record: dict) -> str:
	return f"{_READ_FILES}/{record['name']}.json"


def _fetch(address: str) -> bytes:
	request = urllib.request.Request(address, headers={"User-Agent": _USER_AGENT})
	with urllib.request.urlopen(request, timeout=_FETCH_SECONDS) as response:
		return response.read(_FETCH_LIMIT + 1)


def _scrubbed(text: str, *, address: str) -> str:
	# An address can be a source's only secret, so no part of it leaves in a message.
	parts = urllib.parse.urlsplit(address)
	secrets = {address, parts.netloc, parts.path, parts.query} - {"", "/"}
	for secret in sorted(secrets, key=len, reverse=True):
		text = text.replace(secret, "its address")
	return " ".join(text.split())


def fetch(address: str, *, what: str) -> bytes:
	try:
		parts = urllib.parse.urlsplit(address)
	except ValueError:
		parts = None
	if parts is None or parts.scheme.lower() not in _FETCHED_SCHEMES or not parts.netloc:
		raise ValueError(
			f"{what} is fetched from an http or https address, and its `@Artifact` holds none."
		)
	try:
		body = _fetch(address)
	except urllib.error.HTTPError as exc:
		raise ValueError(f"{what} could not be fetched: its address answered {exc.code}.") from None
	except (OSError, http.client.HTTPException) as exc:
		why = _scrubbed(str(getattr(exc, "reason", exc)), address=address)
		raise ValueError(f"{what} could not be fetched: {why}") from None
	if len(body) > _FETCH_LIMIT:
		raise ValueError(
			f"{what} is larger than {_FETCH_LIMIT // (1024 * 1024)} MB, "
			"which is more than is read at once."
		)
	return body
