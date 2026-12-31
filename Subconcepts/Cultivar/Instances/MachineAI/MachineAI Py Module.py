from pathlib import Path

import command_py_module
import dependency_py_module
import ide_extension_management_py_module
import ide_py_module
import py_lib_py_module
import version_control_py_module


_HOOK = "`@MachineAI - Provides a Heading Hook - Introduces MachineAI Dependencies`"
_KINDS = ("Commands", "IDE Extensions", "Version Control")


# ---------------------------------------------------------------------------
# What this `@Grove` asks for
# ---------------------------------------------------------------------------

def declared_commands(root: Path) -> list[dependency_py_module.Requirement]:
	return _read(root, kind="Commands", read=lambda answer, group: dependency_py_module.entries(answer, group=group))


def declared_extensions(root: Path) -> list[dependency_py_module.Requirement]:
	def read(answer, group):
		items = dependency_py_module.entries(answer, group=group)
		for item in items:
			ide_extension_management_py_module.extension_key(item.name)
		return items

	return _read(root, kind="IDE Extensions", read=read)


def declared_ignores(root: Path) -> list[version_control_py_module.IgnoreGroup]:
	def read(answer, group):
		if py_lib_py_module.is_artifact_path(answer["path"]):
			raise ValueError(f"{answer['path']} is private. Declare ignore lines on a shared file.")
		return [_ignore_group(answer, items=dependency_py_module.entries(answer, group=group))]

	return _read(root, kind="Version Control", read=read)


def _ignore_group(
	answer: dict, *, items: list[dependency_py_module.Requirement]
) -> version_control_py_module.IgnoreGroup:
	path = answer["path"]
	blocks = {item.name.casefold(): item.value for item in items}
	if blocks.keys() - {"ignores", "keep searchable"}:
		raise ValueError(f"{path} allows only Ignores and Keep Searchable under Version Control")
	if "ignores" not in blocks:
		raise ValueError(f"{path} needs Ignores under Version Control")
	held = {name: _fenced_lines(text, path=path) for name, text in blocks.items()}
	lines, searchable = held["ignores"], held.get("keep searchable", ())
	missing = [f"{path} holds {line!r}" for line in searchable if line not in lines]
	if missing:
		raise ValueError(
			", ".join(missing) + " under Keep Searchable alone. "
			"Write each such line in the fence under Ignores as well, or cut it."
		)
	return version_control_py_module.IgnoreGroup(concept=answer["concept"], lines=lines, searchable=searchable)


def _fenced_lines(text: str, *, path: str) -> tuple[str, ...]:
	collected: list[str] = []
	in_fence = False
	for line in text.splitlines():
		if line.lstrip().startswith("```"):
			in_fence = not in_fence
			continue
		if in_fence and line.strip():
			collected.append(line)
	if in_fence or not collected:
		raise ValueError(f"{path} needs a closed fence holding its ignore lines")
	return tuple(collected)


def _read(root: Path, *, kind: str, read) -> list:
	return dependency_py_module.read_group(root, hook=_HOOK, kinds=_KINDS, kind=kind, read=read)


# ---------------------------------------------------------------------------
# What it looks after
# ---------------------------------------------------------------------------

def needs(source: py_lib_py_module.CommittedFiles) -> list[dependency_py_module.Need]:
	root = source.root
	return [
		dependency_py_module.Need(
			name="commands", read=lambda: declared_commands(root), prepare=_refuse_unreadable_requests,
			check=lambda requests: command_py_module.check_commands(root, requests=requests),
		),
		dependency_py_module.Need(
			name="ide extensions", read=lambda: declared_extensions(root),
			check=ide_extension_management_py_module.check_extensions,
		),
		dependency_py_module.kept_files(
			root, name="recommended extensions", expected=lambda: _recommendations(source), shared=False,
		),
		dependency_py_module.kept_files(
			root, name="ignore files", expected=lambda: version_control_py_module.ignore_files(declared_ignores(root)),
		),
	]


def _refuse_unreadable_requests(requests: list[dependency_py_module.Requirement], _) -> dependency_py_module.Repair:
	# Installing a program is up to `@The User`. An unreadable request still stops the install.
	command_py_module.combined(requests)
	return dependency_py_module.Repair()


def _recommendations(source: py_lib_py_module.CommittedFiles) -> dict[str, str]:
	path = ide_py_module.recommended_extensions_path()
	# A list the commit holds belongs to its author.
	if path in source.paths:
		return {}
	declared = dependency_py_module.named_paths(declared_extensions(source.root))
	return {path: ide_py_module.recommended_extensions_text(list(declared))}
