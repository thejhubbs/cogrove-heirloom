from pathlib import Path

import py_bootstrap
import py_lib_py_module


COLLECTOR_NAMES: frozenset[str] = frozenset(
	{
		"Variants",
		"Instances",
		"Subconcepts",
		"Attributes",
		"Workflows",
		py_lib_py_module.ARTIFACTS_COLLECTOR,
	}
)

COLLECTOR_KIND_BY_NAME: dict[str, str] = {
	name: py_lib_py_module.identifier_from_concept(name[:-1])
	for name in sorted(COLLECTOR_NAMES)
}


def ecosystem_paths() -> list[str]:
	prefix = f"{py_bootstrap.CULTIVAR_INSTANCES}/"
	return [
		path for path in py_lib_py_module.git_listed_paths()
		if path.startswith(prefix)
	]


def resolve_cultivar(name: str) -> Path:
	bare = name.lstrip("@").strip()
	# Matched against the folders of the `@Cultivar - Ecosystem`, never
	# joined onto their path: a blank name, a dot or a path would each name
	# some other folder.
	for cultivar_root in iter_peer_cultivars():
		if cultivar_root.name == bare:
			return cultivar_root
	ecosystem = py_bootstrap.GROVE_FOLDER_ROOT / py_bootstrap.CULTIVAR_INSTANCES
	raise RuntimeError(f"unknown `@Cultivar` {bare!r}: {ecosystem} holds no folder of that name")


def iter_peer_cultivars(root: Path | None = None) -> list[Path]:
	instances_dir = (root or py_bootstrap.GROVE_FOLDER_ROOT) / py_bootstrap.CULTIVAR_INSTANCES
	if not instances_dir.is_dir():
		raise RuntimeError(f"not a `@Grove` `@Folder - Root`: no {instances_dir}")
	return sorted(
		(p for p in instances_dir.iterdir() if p.is_dir()),
		key=lambda p: p.name,
	)


def find_cultivar_root(start: Path) -> Path | None:
	instances = py_bootstrap.GROVE_FOLDER_ROOT / py_bootstrap.CULTIVAR_INSTANCES
	path = start.resolve()
	try:
		parts = path.relative_to(instances).parts
	except ValueError:
		return None
	if not parts:
		return None
	cultivar = instances / parts[0]
	return cultivar if cultivar.is_dir() else None


WALK_SCOPE_SUFFIXES: frozenset[str] = frozenset(
	{".mdai", ".json", ".py", ".ts", ".tsx", ".js"}
)
_UNDERSCORE_EXCLUDED_SUFFIXES: frozenset[str] = frozenset(
	{".py", ".ts", ".tsx", ".json", ".js"}
)


def is_in_walk_scope(cultivar_relative: Path) -> bool:
	suffix = cultivar_relative.suffix
	if suffix not in WALK_SCOPE_SUFFIXES:
		return False
	if suffix in _UNDERSCORE_EXCLUDED_SUFFIXES and cultivar_relative.stem.startswith("_"):
		return False
	return True
