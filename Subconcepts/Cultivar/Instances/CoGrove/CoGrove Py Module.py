from pathlib import Path

import concept_reference_py_module
import dependency_py_module
import grove_branch_py_module
from mdai_file_py_module import MdaiFile
import py_lib_py_module
import remote_repository_py_module
import version_control_py_module
import version_control_repository_py_module


_SYSTEM = version_control_py_module.SYSTEM_NAME
_PEERS = "`@CoGrove - Provides a Heading Hook - Introduces CoGrove Dependencies`"


def _peers(answer: dict) -> set[str]:
	group = dependency_py_module.group(answer, hook=_PEERS, kinds=("Cultivars",), kind="Cultivars")
	peers = set()
	for entry in dependency_py_module.entries(answer, group=group, names_only=True):
		match = concept_reference_py_module.CONCEPT_REFERENCE_RE.fullmatch(entry.name)
		if not match or match[1] == answer["concept"]:
			raise ValueError(f"{entry.path} needs the reference of another Cultivar, got {entry.name!r}")
		peers.add(match[1])
	return peers


def declared_peers() -> tuple[dict[str, set[str]], list[tuple[str, int, str]]]:
	facets, problems = dependency_py_module.cultivar_answers(_PEERS)
	declared = {facet["cultivar"]: set() for facet, _ in facets}
	for facet, answer in facets:
		unmoved = MdaiFile.from_text(facet["text"]).get_mdai_heading("Uses", required=False)
		if unmoved:
			problems.append((facet["path"], unmoved.line, "Move Uses to Introduces CoGrove Dependencies under Cultivars"))
		if answer is None:
			continue
		try:
			peers = _peers(answer)
		except ValueError as exc:
			problems.append((answer["path"], answer["line"], str(exc)))
			continue
		declared[facet["cultivar"]] = peers
		for name in sorted(peers - declared.keys()):
			problems.append((answer["path"], answer["line"], f"Missing Cultivar {name!r}"))
	return declared, problems


def _peers_here() -> dict[str, set[str]]:
	declared, problems = declared_peers()
	if problems:
		raise dependency_py_module.DependencyError("; ".join(f"{path}:{line}: {message}" for path, line, message in problems))
	return declared


def _check_commit_identity(root: Path) -> tuple[str, str]:
	ready, detail = version_control_repository_py_module.commit_identity(root=root)
	return "ok" if ready else "fail", detail


def needs(source: py_lib_py_module.CommittedFiles) -> list[dependency_py_module.Need]:
	root = source.root
	return [
		dependency_py_module.Need(
			name="cultivars", read=_peers_here,
			check=lambda declared: ("ok", f"All declared peers present in {len(declared)} Cultivars"),
		),
		dependency_py_module.Need(name=_SYSTEM, check=lambda _: grove_branch_py_module.check_repository(root)),
		dependency_py_module.Need(name=f"{_SYSTEM} identity", check=lambda _: _check_commit_identity(root)),
		dependency_py_module.Need(name="forge sign-in", check=lambda _: remote_repository_py_module.check_sign_in(root)),
	]
