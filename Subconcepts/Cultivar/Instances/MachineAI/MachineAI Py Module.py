from collections.abc import Callable
from pathlib import Path

import dependency_py_module
from mdai_file_py_module import MdaiHeadingNode


_HOOK = "`@MachineAI - Provides a Heading Hook - Introduces MachineAI Dependencies`"
_KINDS = ("Commands", "IDE Extensions", "Version Control")


def read_group[Entry](
	root: Path, *, kind: str, read: Callable[[dict, MdaiHeadingNode], list[Entry]],
) -> list[Entry]:
	return dependency_py_module.read_group(root, hook=_HOOK, kinds=_KINDS, kind=kind, read=read)


def manage_dependencies(request: dependency_py_module.Inspection | dependency_py_module.Installation) -> None:
	import command_py_module
	import ide_extension_management_py_module
	import version_control_py_module

	if isinstance(request, dependency_py_module.Installation):
		request.prepare(lambda: _commands(request.root))
		request.prepare(lambda: _recommendations(request))
		request.prepare(lambda: _exclusions(request))
		return
	request.check("commands", run=lambda: command_py_module.check_commands(request.root))
	request.check("ide extensions", run=lambda: ide_extension_management_py_module.check_extensions(request.root))
	request.check("ignore files", run=lambda: version_control_py_module.check_ignore_files(request.root))


def _commands(root: Path) -> None:
	import command_py_module

	command_py_module.declared_commands(root)


def _recommendations(request: dependency_py_module.Installation) -> dependency_py_module.Repair:
	import ide_extension_management_py_module as extensions
	import ide_py_module

	ids = list(extensions.declared_extensions(request.root))

	def apply(_):
		changed = None
		if ide_py_module.recommended_extensions_path() not in request.source.paths:
			changed = extensions.recommend(request.root, extension_ids=ids)
		return {"recommended_extensions_written": changed is not None}

	return dependency_py_module.Repair(apply=apply)


def _exclusions(request: dependency_py_module.Installation) -> dependency_py_module.Repair:
	import version_control_py_module as files

	expected = files.ignore_files(request.root)

	def apply(_):
		written = [] if request.heirloom else files.write_ignore_files(request.root, expected=expected)
		return {"ignore_files_written": written}

	return dependency_py_module.Repair(
		shared=lambda: files.stale_ignore_files(request.root, expected=expected), apply=apply,
	)
