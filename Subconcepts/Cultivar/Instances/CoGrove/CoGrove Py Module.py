import concept_reference_py_module
import dependency_py_module
import heading_hook_py_module
from mdai_file_py_module import MdaiFile


_PEERS = "`@CoGrove - Provides a Heading Hook - Introduces CoGrove Dependencies`"


def _peers(answer: dict) -> set[str]:
	section = dependency_py_module.section(answer, hook=_PEERS)
	group = section.get_mdai_heading("Cultivars", required=False)
	if (
		section.mdai_heading_body_text or group is None or len(section.mdai_headings) != 1
		or group.level != 3 or group.mdai_heading_body_text or not group.mdai_headings
	):
		raise ValueError("Give a Cultivars heading with one H4 per peer")
	peers = set()
	for entry in group.mdai_headings:
		match = concept_reference_py_module.CONCEPT_REFERENCE_RE.fullmatch(entry.mdai_heading)
		if entry.level != 4 or not match or entry.mdai_heading_body or entry.mdai_headings:
			raise ValueError(f"Expected just the peer reference, got {entry.mdai_heading!r}")
		name = match[1]
		if name == answer["concept"] or name in peers:
			raise ValueError(f"List each other Cultivar once, got {name!r}")
		peers.add(name)
	return peers


def declared_peers() -> tuple[dict[str, set[str]], list[tuple[str, int, str]]]:
	files = {
		record["path"]: record for record in heading_hook_py_module.records()
		if record.get("parent_concept") == "Cultivar" and record.get("concept_kind") == "instance"
		and record.get("facet") == "promise_facet"
	}
	declared = {record["cultivar"]: set() for record in files.values()}
	problems = []
	seen = set()
	for answer in heading_hook_py_module.collect(_PEERS):
		path = answer["path"]
		if path not in files:
			problems.append((path, answer["line"], "Declare peers on the Cultivar's Promise Facet"))
			continue
		try:
			if path in seen:
				raise ValueError("Give just one Introduces CoGrove Dependencies section")
			seen.add(path)
			peers = _peers(answer)
		except ValueError as exc:
			problems.append((path, answer["line"], str(exc)))
			continue
		declared[files[path]["cultivar"]] = peers
		for name in sorted(peers - declared.keys()):
			problems.append((path, answer["line"], f"Missing Cultivar {name!r}"))
	for path, record in files.items():
		doc = MdaiFile.from_text(record["text"])
		old = doc.get_mdai_heading("Uses", required=False)
		if old:
			problems.append((path, old.line, "Move Uses to Introduces CoGrove Dependencies under Cultivars"))
		title = doc.get_mdai_heading("Introduces CoGrove Dependencies", required=False)
		if title and path not in seen:
			problems.append((path, title.line, f"Start the section with {_PEERS}"))
	return declared, problems


def _check_peers() -> tuple[str, str]:
	declared, problems = declared_peers()
	if problems:
		return "fail", "; ".join(f"{path}:{line}: {message}" for path, line, message in problems)
	return "ok", f"All declared peers present in {len(declared)} Cultivars"


def manage_dependencies(request: dependency_py_module.Inspection | dependency_py_module.Installation) -> None:
	if isinstance(request, dependency_py_module.Installation):
		status, detail = _check_peers()
		if status == "fail":
			request.problems.append(detail)
		return
	request.check("cultivars", run=_check_peers)
