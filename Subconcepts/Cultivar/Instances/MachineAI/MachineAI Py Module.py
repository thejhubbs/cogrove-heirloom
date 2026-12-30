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


def manage_dependencies(request: dependency_py_module.Inspection) -> None:
	import command_py_module
	import ide_extension_management_py_module
	import version_control_py_module

	request.check("commands", run=lambda: command_py_module.check_commands(request.root))
	request.check("ide extensions", run=lambda: ide_extension_management_py_module.check_extensions(request.root))
	request.check("ignore files", run=lambda: version_control_py_module.check_ignore_files(request.root))
