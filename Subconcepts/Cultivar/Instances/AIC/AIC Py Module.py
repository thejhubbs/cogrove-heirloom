from pathlib import Path

import coding_agent_harness_connector_py_module as connectors
import dependency_py_module
import py_lib_py_module


_HOOK = "`@AIC - Provides a Heading Hook - Introduces AIC Dependencies`"


def _declared_connectors(root: Path) -> dict[str, list[str]]:
	items = dependency_py_module.read_group(
		root, hook=_HOOK, kinds=("Connectors",), kind="Connectors",
		read=lambda answer, group: dependency_py_module.entries(answer, group=group, names_only=True),
	)
	return dependency_py_module.named_paths(items)


def needs(source: py_lib_py_module.CommittedFiles) -> list[dependency_py_module.Need]:
	return [
		dependency_py_module.Need(
			name="connectors", read=lambda: _declared_connectors(source.root), check=connectors.check_connectors,
		),
	]
