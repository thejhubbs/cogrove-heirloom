from pathlib import Path

import py_bootstrap

import concept_py_module
import cultivar_py_module
import mdai_file_py_module


# The plain-text name `@Grove Dependency Instance` is read under, where each
# `@Dependency` is read under the name of its `@Cultivar`.
GROVE_DEPENDENCY_INSTANCE = "Grove Dependency Instance"

_GROVE_DEPENDENCY = "Grove Dependency"
_INSTANCES_COLLECTOR = "Instances"


def dependency_files(root: Path) -> list[tuple[str, Path]]:
	found: list[tuple[str, Path]] = []
	for cultivar_root in cultivar_py_module.iter_peer_cultivars(root):
		path = _dependency_file(cultivar_root)
		if path is None:
			continue
		found.append((cultivar_root.name, path))
	grove = grove_dependency_file(root)
	if grove.is_file():
		found.append((GROVE_DEPENDENCY_INSTANCE, grove))
	return found


def grove_dependency_file(root: Path) -> Path:
	# `@Grove Dependency Instance` sits at the same place in whichever `@Grove`
	# `root` is.
	collector = concept_py_module.Concept.parse(_GROVE_DEPENDENCY).collector(_INSTANCES_COLLECTOR)
	return (
		root
		/ collector.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
		/ f"{GROVE_DEPENDENCY_INSTANCE}/{GROVE_DEPENDENCY_INSTANCE}.mdai"
	)


def _dependency_file(cultivar_root: Path) -> Path | None:
	name = cultivar_root.name
	path = cultivar_root / (
		f"Attributes/Dependency/Instances/{name} Dependency/{name} Dependency.mdai"
	)
	return path if path.is_file() else None


def declared_names(root: Path, *, section: str) -> dict[str, list[str]]:
	names: dict[str, str] = {}
	cultivars: dict[str, list[str]] = {}
	for cultivar, path in dependency_files(root):
		document = mdai_file_py_module.MdaiFile.from_path(path)
		heading = document.get_mdai_heading(section, required=False)
		if heading is None:
			continue
		for child in heading.mdai_headings:
			name = child.mdai_heading.strip()
			key = name.casefold()
			names.setdefault(key, name)
			cultivars.setdefault(key, []).append(cultivar)
	return {names[key]: cultivars[key] for key in sorted(names)}
