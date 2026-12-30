from pathlib import Path

import coding_agent_harness_connector_py_module as connectors
import dependency_py_module


_HOOK = "`@AIC - Provides a Heading Hook - Introduces AIC Dependencies`"


def declared_connectors(root: Path) -> dict[str, list[str]]:
	items = dependency_py_module.read_group(
		root, hook=_HOOK, kinds=("Connectors",), kind="Connectors",
		read=lambda answer, group: dependency_py_module.entries(answer, group=group, names_only=True),
	)
	return dependency_py_module.named_paths(items)


def manage_dependencies(request: dependency_py_module.Inspection | dependency_py_module.Installation) -> None:
	if isinstance(request, dependency_py_module.Installation):
		declared_connectors(request.root)
		return
	request.check("connectors", run=lambda: connectors.check_connectors(declared_connectors(request.root)))
