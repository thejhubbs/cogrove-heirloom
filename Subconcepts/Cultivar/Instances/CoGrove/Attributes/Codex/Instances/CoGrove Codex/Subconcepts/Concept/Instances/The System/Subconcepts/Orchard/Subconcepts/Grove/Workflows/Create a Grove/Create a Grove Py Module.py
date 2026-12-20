import json
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import py_bootstrap

import install_dependencies_py_module
import orchard_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_remote_py_module
import version_control_repository_py_module


# No third-party imports. The new `@Grove` has no .venv until this plants it.

_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_DEV_BRANCH = grove_version_control_py_module.DEV_BRANCH
_FIRST_TAG = grove_version_control_py_module.FIRST_RELEASE_TAG

_MOVE_SUFFIX = "~moved"
_MOVE_TEST_PY_SCRIPT = "prepare_an_agent_py_script"
_NEXT = (
	"Open the new `@Grove` and ask its `@Agent` for `@Install a Grove`, then "
	"`@Set Up a Grove`, which fills what is personal to it."
)


class CreateAGroveError(RuntimeError):
	pass


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def _inside(path: Path, *, ancestor: Path) -> bool:
	path = path.resolve()
	ancestor = ancestor.resolve()
	return path == ancestor or path.is_relative_to(ancestor)


def _validate_destination(*, source: Path | None, destination: Path) -> None:
	# A source that is a link has no folder to check.
	if source is not None and not orchard_py_module.is_grove(source):
		raise CreateAGroveError(
			f"{source} is not a `@Grove` (no {' + '.join(orchard_py_module.GROVE_MARKERS)})"
		)
	resolved = destination.resolve()
	if not resolved.name:
		raise CreateAGroveError(f"{destination} has no folder name")
	url_name = py_lib_py_module.url_name_from_concept(resolved.name)
	if not py_lib_py_module.is_hostname_label(url_name):
		raise CreateAGroveError(
			f"{destination} has a name that makes no hostname; its Url Name, "
			f"`{url_name}`, has to be 1 to 63 ASCII letters, digits and hyphens, "
			"with a hyphen at neither end"
		)
	orchard = orchard_py_module.orchard_of(resolved)
	if orchard is not None:
		for grove in orchard_py_module.orchard_groves(orchard):
			# Only siblings compete for a hostname. A folder at the destination is checked below.
			if grove.parent != resolved.parent or grove == resolved:
				continue
			if py_lib_py_module.url_name_from_concept(grove.name) == url_name:
				raise CreateAGroveError(
					f"{destination} takes the hostname `{url_name}`, which the `@Grove` "
					f"at {grove} holds; each `@Grove` of an `@Orchard` has its own"
				)
	if source is not None and _inside(destination, ancestor=source):
		raise CreateAGroveError(
			f"{destination} is inside the source `@Grove`; "
			"py_bootstrap would find the nested copy"
		)
	if source is not None and _inside(source, ancestor=destination):
		raise CreateAGroveError(f"{destination} contains the source `@Grove`")
	for ancestor in resolved.parents:
		if orchard_py_module.is_grove(ancestor):
			raise CreateAGroveError(
				f"{destination} is inside the `@Grove` at {ancestor}; "
				"a `@Grove` never nests"
			)
	if destination.exists():
		if not destination.is_dir():
			raise CreateAGroveError(f"{destination} exists and is not a folder")
		if any(destination.iterdir()):
			raise CreateAGroveError(f"{destination} exists and is not empty")


def _require_clean(source: Path) -> None:
	# Untracked files block too: they never travel, but they mean someone is
	# mid-change, and a plant starts from a commit, so it takes nothing that
	# is not committed yet.
	try:
		listing = version_control_py_module.describe_uncommitted(root=source)
	except RuntimeError as exc:
		raise CreateAGroveError(str(exc)) from exc
	if listing:
		raise CreateAGroveError(
			f"{source.name} has uncommitted changes; `@Commit a Writeset` them or let the "
			f"work in progress finish before planting:\n{listing}"
		)


# ---------------------------------------------------------------------------
# Copying
# ---------------------------------------------------------------------------

def _tracked_files(source: Path) -> list[Path]:
	# Tracked only. Ignored files hold the personal and generated state
	# (.env, .venv, each `@Artifact`, caches) that a copy must not carry.
	try:
		return [Path(item) for item in version_control_py_module.tracked_paths(root=source)]
	except RuntimeError as exc:
		raise CreateAGroveError(str(exc)) from exc


def copy_tracked(*, source: Path, destination: Path) -> int:
	copied = 0
	for relative in _tracked_files(source):
		target = destination / relative
		target.parent.mkdir(parents=True, exist_ok=True)
		shutil.copy2(source / relative, target)
		copied += 1
	return copied


# ---------------------------------------------------------------------------
# Running another folder
# ---------------------------------------------------------------------------

def _base_python(source: Path) -> Path:
	# `.venv` is created with the interpreter running the install, and it
	# has to be one outside any venv so the new folder's pyvenv.cfg points
	# at a real installation.
	found = install_dependencies_py_module.base_python(source)
	if found is not None:
		return found
	base = getattr(sys, "_base_executable", None) or sys.executable
	return Path(base)


def _child_env() -> dict[str, str]:
	# `@Py CLI` binds this process to its own `@Grove` through PYTHONPATH.
	# The child runs from another folder, and binds itself to it.
	env = dict(os.environ)
	for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
		env.pop(key, None)
	env["PYTHONUTF8"] = "1"
	return env


def _step(message: str) -> None:
	print(message, file=sys.stderr)


def run_py_script(
	name: str,
	*,
	root: Path,
	args: Sequence[str] = (),
	python: Path | None = None,
) -> dict:
	if python is None:
		python = _base_python(py_bootstrap.GROVE_FOLDER_ROOT)
	command_line = [str(python), str(root / "py_entry.py"), name, *args]
	_step(f"{root.name}: {name}")
	result = subprocess.run(
		command_line,
		cwd=str(root),
		capture_output=True,
		text=True,
		encoding="utf-8",
		errors="replace",
		env=_child_env(),
		stdin=subprocess.DEVNULL,
	)
	if result.stderr:
		print(result.stderr, file=sys.stderr, end="")
		if not result.stderr.endswith("\n"):
			print(file=sys.stderr)
	payload: dict | None = None
	try:
		payload = json.loads(result.stdout) if result.stdout.strip() else None
	except json.JSONDecodeError:
		payload = None
	if result.returncode != 0:
		if isinstance(payload, dict) and payload.get("error"):
			detail = str(payload["error"])
		else:
			detail = (result.stdout or result.stderr or "").strip() or (
				f"exit {result.returncode}"
			)
		raise CreateAGroveError(f"{name} failed in {root}: {detail}")
	if not isinstance(payload, dict):
		raise CreateAGroveError(
			f"{name} in {root} returned non-JSON stdout: {result.stdout!r}"
		)
	return payload


def _start_from_source(*, source: Path | str, destination: Path) -> str:
	_step(f"{destination.name}: starting from the commit {version_control_remote_py_module.repository_name(str(source))} holds")
	try:
		commit = version_control_repository_py_module.start_repository(_DEV_BRANCH, source=str(source), root=destination)
		if commit is None:
			raise CreateAGroveError("The source holds no commit")
		for name in (_MAIN_BRANCH, _STAGING_BRANCH):
			version_control_branch_py_module.create_branch(name, commit=commit, root=destination)
		# The new `@Grove` counts its own releases and landings.
		version_control_py_module.make_tag(_FIRST_TAG, commit=commit, root=destination)
		return commit
	except RuntimeError as exc:
		raise CreateAGroveError(str(exc)) from exc


def _commit_what_the_install_wrote(*, destination: Path, python: Path) -> None:
	try:
		paths = version_control_py_module.uncommitted_paths(root=destination)
	except RuntimeError as exc:
		raise CreateAGroveError(str(exc)) from exc
	if not paths:
		return
	run_py_script(
		"commit_a_writeset_py_script",
		root=destination,
		args=[
			"--message",
			"Commit what Install Dependencies wrote",
			"--paths",
			json.dumps(paths),
		],
		python=python,
	)


def _move_test(*, destination: Path, python: Path) -> dict:
	moved = destination.with_name(destination.name + _MOVE_SUFFIX)
	if moved.exists():
		raise CreateAGroveError(f"{moved} is in the way of the move test")
	launcher = shutil.which("pycli")
	if launcher is not None:
		command_line = [launcher, "-C", str(moved), _MOVE_TEST_PY_SCRIPT]
	else:
		command_line = [str(python), str(moved / "py_entry.py"), _MOVE_TEST_PY_SCRIPT]
	_step(f"{destination.name}: move test")
	try:
		os.replace(destination, moved)
	except OSError as exc:
		return {"ok": False, "error": f"rename failed: {exc}"}
	try:
		result = subprocess.run(
			command_line,
			cwd=str(moved),
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			env=_child_env(),
			stdin=subprocess.DEVNULL,
		)
	finally:
		os.replace(moved, destination)
	report = {
		"ok": result.returncode == 0,
		"command_line": " ".join(
			[Path(command_line[0]).name, *command_line[1:]]
		).replace(str(moved), f"<{moved.name}>"),
		"launcher": launcher is not None,
	}
	if result.returncode != 0:
		report["error"] = (result.stdout or result.stderr or "").strip()[-2000:]
	else:
		# The move check has no reader to take away its own Autoload.
		try:
			bundle = Path(json.loads(result.stdout)["bundle_path"])
			if bundle.parent != Path(".cache") or not bundle.match("prepare-an-agent-*.json"):
				raise ValueError(f"unexpected bundle path: {bundle}")
			(destination / bundle).unlink()
		except (KeyError, TypeError, ValueError, OSError) as exc:
			return {**report, "ok": False, "error": f"Checking the Autoload failed: {exc}"}
	return report


def _install_concepts(*, destination: Path, python: Path) -> dict:
	# `@Install What Arrived` imports this, so it is run and not imported. A source can
	# be too old to hold it.
	try:
		return run_py_script("install_what_arrived_py_script", root=destination, args=["--concepts"], python=python)
	except CreateAGroveError as exc:
		return {"ok": False, "steps": [], "reason": str(exc)}


# ---------------------------------------------------------------------------
# Plant
# ---------------------------------------------------------------------------

def plant(
	destination: Path,
	*,
	source: Path | str | None = None,
	run_move_test: bool = True,
) -> dict:
	source = py_bootstrap.GROVE_FOLDER_ROOT if source is None else source
	folder = version_control_remote_py_module.local_source(str(source))
	_validate_destination(source=folder, destination=destination)
	if folder is not None:
		_require_clean(folder)
		source = folder
	destination = destination.resolve()
	name = destination.name
	python = _base_python(py_bootstrap.GROVE_FOLDER_ROOT)

	destination.mkdir(parents=True, exist_ok=True)
	commit = _start_from_source(source=source, destination=destination)
	if folder is None or orchard_py_module.orchard_place(root=folder)[0] != orchard_py_module.HEIRLOOM_GROVE:
		try:
			version_control_remote_py_module.add_remote(
				version_control_remote_py_module.UPSTREAM_NAME, address=str(source), root=destination
			)
		except RuntimeError as exc:
			raise CreateAGroveError(str(exc)) from exc

	dependencies = run_py_script("install_dependencies_py_script", root=destination, python=python)
	_commit_what_the_install_wrote(destination=destination, python=python)
	probe_cache = run_py_script("sync_probe_caches_py_script", root=destination, python=python)
	moved = _move_test(destination=destination, python=python) if run_move_test else {"skipped": True}
	# Last, once the folder is back under its own name.
	concepts = _install_concepts(destination=destination, python=python)

	return {
		"name": name,
		"destination": str(destination),
		"source": version_control_remote_py_module.display_address(str(source), abbreviate=False),
		"install_dependencies": dependencies,
		"commit": commit,
		"probe_cache": {
			"generated_count": probe_cache.get("generated_count"),
		},
		"move_test": moved,
		"concepts": concepts,
		"next": _NEXT,
	}
