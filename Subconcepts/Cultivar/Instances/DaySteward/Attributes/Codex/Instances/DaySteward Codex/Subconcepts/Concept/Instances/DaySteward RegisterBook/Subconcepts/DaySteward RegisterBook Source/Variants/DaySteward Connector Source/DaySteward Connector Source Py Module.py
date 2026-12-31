import artifact_history_py_module
import daysteward_registerbook_source_py_module
import system_probe_py_module
from concept_reference_py_module import CONCEPT_REFERENCE_RE
from mdai_file_py_module import MdaiError, MdaiFile

_ACCOUNTS = {
	"DaySteward Inbox": "E Mail",
	"DaySteward Calendar": "E Calendar",
	"DaySteward Notebook": "E Document",
}


def _reference(doc: MdaiFile, *, title: str) -> str:
	section = doc.get_mdai_heading(title, required=False)
	match = CONCEPT_REFERENCE_RE.fullmatch(section.mdai_heading_body_text.strip()) if section else None
	if match is None:
		raise ValueError(f"Give one `@Concept Reference` under `## {title}`.")
	return match.group(1)


def _declaration(path: str) -> MdaiFile:
	text = artifact_history_py_module.snapshot().read_text(path)
	if text is None:
		raise ValueError(f"No committed declaration at {path}.")
	return MdaiFile.from_text(text)


def _account(record: dict) -> dict | None:
	doc = _declaration(record["path"])
	linked = doc.get_mdai_heading("Account", required=False)
	direct = doc.get_mdai_heading("Connector", required=False)
	if linked is None:
		if direct is None or not direct.mdai_heading_body_text.strip():
			raise ValueError("The source needs an `## Account` or a direct `## Connector`.")
		return None
	if direct is not None:
		raise ValueError("Choose either `## Account` or `## Connector` for this source.")
	name = _reference(doc, title="Account")
	book = daysteward_registerbook_source_py_module.registerbook(record)
	wrapper = _ACCOUNTS.get(book)
	if wrapper is None:
		raise ValueError("The source needs preferences for one book that reads an account.")

	promise_facets = [
		row for row in system_probe_py_module.scan_system_probe_records(include_text=True)
		if row["facet"] == "promise_facet"
	]
	accounts = [row for row in promise_facets if row["concept"] == name and row["concept_kind"] == "artifact"]
	if len(accounts) != 1 or accounts[0]["parent_concept"] != wrapper:
		raise ValueError(f"The source needs one named account of {wrapper} for {book}.")
	path = accounts[0]["path"]
	account = _declaration(path)
	provider = _reference(account, title="Provider")
	owners = [row for row in promise_facets if row["concept"] == wrapper and row["concept_kind"] != "artifact"]
	providers = [
		row for row in promise_facets
		if row["concept"] == provider and row["concept_kind"] == "instance" and row["parent_concept"] == wrapper
	]
	if len(owners) != 1 or len(providers) != 1:
		raise ValueError(f"The provider must be one `@Instance` of {wrapper}.")
	if owners[0]["text"] is None:
		raise ValueError(f"Cannot read the support declared by {wrapper}.")
	owner = MdaiFile.from_text(owners[0]["text"])
	support = owner.get_mdai_heading("Support").mdai_heading_body_text
	if provider not in CONCEPT_REFERENCE_RE.findall(support):
		raise ValueError(f"The provider is outside the support declared by {wrapper}.")
	identity = account.get_mdai_heading("Identity", required=False)
	if identity is None or len(identity.mdai_heading_body_text.strip().splitlines()) != 1:
		raise ValueError("The account needs one sign-in under `## Identity`.")
	return {"name": name, "path": path, "wrapper": wrapper}


@artifact_history_py_module.one_snapshot()
def account(record: dict) -> dict | None:
	if record["kind"] != "DaySteward Connector Source":
		return None
	try:
		return _account(record)
	except (OSError, MdaiError) as exc:
		raise ValueError("The source or the account it names could not be read.") from exc
