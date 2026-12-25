"""Name the working `@Grove` and load Python from the code chosen for this call.

A `@Py CLI - Command` runs from a copy under the working folder. A direct
import, including one in pytest, runs in place. The import indexes and
the search on a miss always belong to the copy holding this file.
"""

import importlib.abc
import importlib.util
import re
import sys
from pathlib import Path


_H3_RE = re.compile(r"^###\s+(\S+)\s*$")
_PATH_RE = re.compile(r"^Path:\s+`([^`]+)`")


def _parse_probe_cache(cache_path: Path, *, grove_folder_root: Path) -> list[tuple[str, Path]]:
	"""Resolve each indexed path in the folder that supplied the index."""
	pairs: list[tuple[str, Path]] = []
	pending_name: str | None = None
	for line in cache_path.read_text(encoding="utf-8").splitlines():
		h3 = _H3_RE.match(line)
		if h3:
			if pending_name is not None:
				raise RuntimeError(
					f"probe cache entry {pending_name!r} in "
					f"{cache_path} has no Path line"
				)
			pending_name = h3.group(1)
			continue
		path_match = _PATH_RE.match(line)
		if path_match and pending_name is not None:
			rel_path = Path(path_match.group(1))
			if rel_path.anchor or ".." in rel_path.parts:
				raise RuntimeError(f"Path outside the code folder in {cache_path}: {rel_path}")
			pairs.append((pending_name, grove_folder_root / rel_path))
			pending_name = None
	if pending_name is not None:
		raise RuntimeError(
			f"probe cache entry {pending_name!r} in {cache_path} "
			"has no Path line (file ended)"
		)
	return pairs


_CENTRALIZED_MODULE_CACHE = "Module Probe Cache Output.mdai"
_CENTRALIZED_SCRIPT_CACHE = "Script Probe Cache Output.mdai"
# Bootstrap has to find the first package before it can import `@Cultivar Py Module`.
# All Python callers use the same path relative to the Grove they are reading.
CULTIVAR_INSTANCES = "Subconcepts/Cultivar/Instances"
_PROGRAMMATIC_SUFFIXES = ("_py_module", "_py_script")


def parse_centralized_module_cache(
	grove_folder_root: Path,
) -> list[tuple[str, Path]]:
	"""Read the `@Py Module Probe Cache` beside this bootstrap."""
	cache_path = grove_folder_root / _CENTRALIZED_MODULE_CACHE
	if not cache_path.is_file():
		raise RuntimeError(
			f"the output of `@Py Module Probe Cache` is not found at {cache_path}"
		)
	return _parse_probe_cache(cache_path, grove_folder_root=grove_folder_root)


def parse_centralized_script_cache(
	grove_folder_root: Path,
) -> list[tuple[str, Path]]:
	"""Read the `@Py Script Probe Cache` beside this bootstrap."""
	cache_path = grove_folder_root / _CENTRALIZED_SCRIPT_CACHE
	if not cache_path.is_file():
		raise RuntimeError(
			f"centralized Script Probe Cache not found at {cache_path}"
		)
	return _parse_probe_cache(cache_path, grove_folder_root=grove_folder_root)


class _ModuleFinder(importlib.abc.MetaPathFinder):
	"""Lazy loader for `@Py Module` and `@Py Script` entries parsed from the
	centralized probe caches.  Registered on ``sys.meta_path`` by
	``_build_module_registry``; returns an import spec on first
	``import <programmatic_name>`` and ``None`` for unknown names.

	The caches are a cache: a Programmatic Name is its file's stem,
	lowercased, with underscores for spaces, so the tree alone answers
	any name. A name the registry lacks, or whose registered file is
	gone, is a miss and resolves from one walk of ``CULTIVAR_INSTANCES``.
	The miss stays silent here; `@CoGrove Gate` and `@Check a Grove` are
	where a stale cache is reported.
	"""

	def __init__(self, registry: dict[str, Path], *, grove_folder_root: Path) -> None:
		self._registry = registry
		self._grove_folder_root = grove_folder_root
		self._tree: dict[str, list[Path]] | None = None

	def _from_tree(self, fullname: str) -> Path | None:
		# This finder is asked for every import nothing else resolved, so
		# only a name shaped like a Programmatic Name earns the walk.
		if not fullname.endswith(_PROGRAMMATIC_SUFFIXES):
			return None
		if self._tree is None:
			self._tree = {}
			for source in (self._grove_folder_root / CULTIVAR_INSTANCES).rglob("*.py"):
				# The same rule as `identifier_from_concept` in `@Py Lib`,
				# which cannot be imported before this finder exists.
				name = source.stem.lower().replace(" ", "_")
				self._tree.setdefault(name, []).append(source)
		found = self._tree.get(fullname, [])
		if len(found) > 1:
			raise RuntimeError(
				f"duplicate Programmatic Name {fullname!r}: "
				f"{found[0]} and {found[1]}"
			)
		return found[0] if found else None

	def find_spec(
		self,
		fullname: str,
		path: object,
		target: object = None,
	) -> importlib.machinery.ModuleSpec | None:
		module_path = self._registry.get(fullname)
		if module_path is None or not module_path.is_file():
			module_path = self._from_tree(fullname)
		if module_path is None:
			return None
		spec = importlib.util.spec_from_file_location(fullname, module_path)
		if spec is None or spec.loader is None:
			raise RuntimeError(
				f"failed to build import spec for {fullname!r} "
				f"at {module_path}"
			)
		return spec


def _build_module_registry(grove_folder_root: Path) -> None:
	"""Parse the outputs of `@Py Module Probe Cache` and `@Py Script Probe Cache`, validate
	uniqueness, and register a lazy ``_ModuleFinder`` on
	``sys.meta_path``.

	``_module`` and ``_script`` suffixes are disjoint by construction;
	the duplicate check guards the combined registry.  Duplicate
	programmatic names still raise ``RuntimeError`` at bootstrap time
	— the registry parse is eager; only execution is lazy.  Whether a
	registered file still exists is asked at import, by the finder.
	"""
	registry: dict[str, Path] = {}
	for name, module_path in parse_centralized_module_cache(grove_folder_root):
		if name in registry:
			raise RuntimeError(
				f"duplicate Programmatic Name {name!r}: "
				f"{registry[name]} and {module_path}"
			)
		registry[name] = module_path
	for name, script_path in parse_centralized_script_cache(grove_folder_root):
		if name in registry:
			raise RuntimeError(
				f"duplicate Programmatic Name {name!r}: "
				f"{registry[name]} and {script_path}"
			)
		registry[name] = script_path
	sys.meta_path.append(_ModuleFinder(registry, grove_folder_root=grove_folder_root))


def _working_folder(code: Path) -> tuple[Path, str | None]:
	# In <grove>/.cache/pycli/<run>/<commit>, even a fresh interpreter
	# can recover the choice without looking up HEAD again.
	calls = code.parent.parent
	if calls.name == "pycli" and calls.parent.name == ".cache" and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", code.name):
		return calls.parent.parent, code.name
	return code, None


def code_path(file: str) -> Path:
	# The same relative path locates a neighbor in any working folder.
	return Path(file).resolve().relative_to(CODE_FOLDER)


CODE_FOLDER = Path(__file__).resolve().parent
GROVE_FOLDER_ROOT, CALL_COMMIT = _working_folder(CODE_FOLDER)
sys.pycache_prefix = str(CODE_FOLDER / ".cache/pycache")

_build_module_registry(CODE_FOLDER)
