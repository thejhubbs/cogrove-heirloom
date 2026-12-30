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


def declared_extensions(root: Path) -> dict[str, list[str]]:
	def read(answer, group):
		items = dependency_py_module.entries(answer, group=group, names_only=True)
		for item in items:
			ide_extension_management_py_module.extension_key(item.name)
		return items

	return dependency_py_module.named_paths(_read(root, kind="IDE Extensions", read=read))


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
# Inspection and installation
# ---------------------------------------------------------------------------

def manage_dependencies(request: dependency_py_module.Inspection | dependency_py_module.Installation) -> None:
	root = request.root
	if isinstance(request, dependency_py_module.Installation):
		request.prepare(lambda: _commands(root))
		request.prepare(lambda: _recommendations(request))
		request.prepare(lambda: _exclusions(request))
		return
	request.check("commands", run=lambda: command_py_module.check_commands(root, requests=declared_commands(root)))
	request.check("ide extensions", run=lambda: ide_extension_management_py_module.check_extensions(declared_extensions(root)))
	request.check("ignore files", run=lambda: version_control_py_module.check_ignore_files(root, expected=_ignore_files(root)))


def _ignore_files(root: Path) -> dict[str, str]:
	return version_control_py_module.ignore_files(declared_ignores(root))


def _commands(root: Path) -> None:
	command_py_module.combined(declared_commands(root))


def _recommendations(request: dependency_py_module.Installation) -> dependency_py_module.Repair:
	ids = list(declared_extensions(request.root))

	def apply(_):
		changed = None
		if ide_py_module.recommended_extensions_path() not in request.source.paths:
			changed = ide_extension_management_py_module.recommend(request.root, extension_ids=ids)
		return {"recommended_extensions_written": changed is not None}

	return dependency_py_module.Repair(apply=apply)


def _exclusions(request: dependency_py_module.Installation) -> dependency_py_module.Repair:
	expected = _ignore_files(request.root)

	def apply(_):
		written = [] if request.heirloom else version_control_py_module.write_ignore_files(request.root, expected=expected)
		return {"ignore_files_written": written}

	return dependency_py_module.Repair(
		shared=lambda: version_control_py_module.stale_ignore_files(request.root, expected=expected), apply=apply,
	)
