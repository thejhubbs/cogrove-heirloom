from pathlib import Path

import concept_reference_py_module
import dependency_py_module
import heading_hook_py_module
from mdai_file_py_module import MdaiFile
import orchard_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_repository_py_module
import version_control_worktree_py_module


_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_DEV_BRANCH = grove_version_control_py_module.DEV_BRANCH
_SYSTEM = version_control_py_module.SYSTEM_NAME
_VERSION_CONTROL_BRANCH_USES = {
	_MAIN_BRANCH: "`@Main Branch`, which `@Make a Release` moves",
	_STAGING_BRANCH: "`@Staging Branch`, which every folder starts from, brings in and lands on",
}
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


def _check_repository(root: Path) -> tuple[str, str]:
	try:
		top = version_control_worktree_py_module.worktree_root(root=root)
	except RuntimeError as exc:
		return "fail", " ".join(str(exc).split())
	if top != root.resolve():
		return "fail", (
			"No `@Version Control Repository` here. A `@Grove` is planted by `@Create a Grove` or cloned from its remote, "
			"and brings its history"
		)
	if not version_control_repository_py_module.has_commits(root=root):
		return "fail", "no commit yet. A planted or cloned `@Grove` has a commit from its start"
	head = version_control_py_module.current_commit(root=root)
	version_control_branch = version_control_branch_py_module.current_version_control_branch(root=root)
	where = f" on {version_control_branch}" if version_control_branch else " on no `@Version Control Branch`"
	# Each kind of `@Grove` is held to each `@Version Control Branch` it needs. A `@Work Grove` is
	# on the `@Work Grove - Branch` and needs the `@Staging Branch`, which it starts from and
	# lands on. An `@Heirloom` left as cloned follows the `@Heirloom - Channel` and needs no
	# other `@Version Control Branch`. Each other `@Grove` is checked for the branches it needs for work.
	if py_lib_py_module.is_work_grove(root=root):
		warnings = _lacking(root, needed=(_STAGING_BRANCH,))
	elif orchard_py_module.orchard_place(root=root)[0] == orchard_py_module.HEIRLOOM_GROVE:
		warnings = []
		if version_control_branch not in orchard_py_module.HEIRLOOM_CHANNELS:
			warnings.append(
				f"`@Heirloom` is{where}, not on the `@Main Branch` or the `@Staging Branch`, the two an "
				f"`@Heirloom - Channel` can be; work is made in a `@Grove` of your own ({version_control_branch_py_module.open_branch_instruction(_MAIN_BRANCH)} "
				f"for each `@Release` or {version_control_branch_py_module.open_branch_instruction(_STAGING_BRANCH)} for each `@Landing`, by `@The User`, once "
				"nothing made here is left to carry out)"
			)
	else:
		warnings = _lacking(root, needed=(_MAIN_BRANCH, _STAGING_BRANCH))
		if version_control_branch != _DEV_BRANCH:
			start = None if version_control_branch_py_module.branch_commit(_DEV_BRANCH, root=root) else _STAGING_BRANCH
			enter = version_control_branch_py_module.open_branch_instruction(_DEV_BRANCH, start=start)
			warnings.append(
				f"`@Grove` is{where}, not on the `@Dev Branch`, where Direct work is made ({enter})"
			)
	if warnings:
		return "warn", "; ".join(warnings)
	return "ok", f"Commit {head[:12]}{where}"


def _lacking(root: Path, *, needed: tuple[str, ...]) -> list[str]:
	warnings = []
	for name in needed:
		if version_control_branch_py_module.branch_commit(name, root=root) is not None:
			continue
		start = _MAIN_BRANCH if name == _STAGING_BRANCH else _STAGING_BRANCH
		if name == _MAIN_BRANCH and version_control_branch_py_module.branch_commit(start, root=root) is None:
			start = None
		makes = version_control_branch_py_module.missing_branch_instruction(name, start=start, root=root)
		warnings.append(f"no {_VERSION_CONTROL_BRANCH_USES[name]} ({makes})")
	return warnings


def _check_commit_identity(root: Path) -> tuple[str, str]:
	ready, detail = version_control_repository_py_module.commit_identity(root=root)
	return "ok" if ready else "fail", detail


def _forge_sign_in(root: Path) -> tuple[str, str]:
	import remote_repository_py_module

	return remote_repository_py_module.check_sign_in(root)


def manage_dependencies(request: dependency_py_module.Inspection | dependency_py_module.Installation) -> None:
	if isinstance(request, dependency_py_module.Installation):
		status, detail = _check_peers()
		if status == "fail":
			request.problems.append(detail)
		return
	request.check("cultivars", run=_check_peers)
	request.check(_SYSTEM, run=lambda: _check_repository(request.root))
	request.check(f"{_SYSTEM} identity", run=lambda: _check_commit_identity(request.root))
	request.check("forge sign-in", run=lambda: _forge_sign_in(request.root))
