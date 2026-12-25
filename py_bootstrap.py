"""Name the working `@Grove` and load Python from the code chosen for this call.

A `@Py CLI - Command` runs from a copy under the working folder. A direct
import, including one in pytest, runs in place. In either case the names
and the code they load come from the folder holding this file.
"""

import importlib.abc
import importlib.util
import re
import sys
from pathlib import Path


# Bootstrap has to find the first package before it can import `@Cultivar Py Module`.
# All Python callers use the same path relative to the Grove they are reading.
CULTIVAR_INSTANCES = "Subconcepts/Cultivar/Instances"
_SKIP_FOLDERS = {"Artifacts", "node_modules", "dist"}


class _ModuleFinder(importlib.abc.MetaPathFinder):
	"""Find `@Py Module` and `@Py Script` files once. Load each on import."""

	def __init__(self, code: Path) -> None:
		self._paths: dict[str, list[Path]] = {}
		instances = code / CULTIVAR_INSTANCES
		# walk skips links below its starting folder. Check the start too.
		if instances.resolve() != instances:
			return
		for folder, children, files in instances.walk():
			children[:] = [
				name for name in children if not name.startswith(".") and name not in _SKIP_FOLDERS
			]
			for filename in files:
				if not filename.endswith((" Py Module.py", " Py Script.py")):
					continue
				source = folder / filename
				if not source.is_file(follow_symlinks=False):
					continue
				# The rule of identifier_from_concept in `@Py Lib`, which
				# itself needs this finder to load.
				name = source.stem.lower().replace(" ", "_")
				self._paths.setdefault(name, []).append(source)

	def find_spec(
		self,
		fullname: str,
		path: object,
		target: object = None,
	) -> importlib.machinery.ModuleSpec | None:
		found = self._paths.get(fullname)
		if not found:
			return None
		# Other imports can still run, including the checks that explain
		# where two files took the same name.
		if len(found) > 1:
			raise RuntimeError(
				f"duplicate Programmatic Name {fullname!r}: "
				+ " and ".join(str(source) for source in sorted(found))
			)
		return importlib.util.spec_from_file_location(fullname, found[0])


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

sys.meta_path.append(_ModuleFinder(CODE_FOLDER))
