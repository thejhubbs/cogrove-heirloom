import sys
from pathlib import Path

import py_bootstrap

import install_what_arrived_py_module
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

_NEXT = (
	"Continue in this `@AI Chat` from the new `@Grove`. Finish the agreed work with "
	"`@Install a Grove`, then `@Set Up a Grove` for the newly planted application."
)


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
		raise RuntimeError(
			f"{source} is not a `@Grove` (no {' + '.join(orchard_py_module.GROVE_MARKERS)})"
		)
	resolved = destination.resolve()
	if not resolved.name:
		raise RuntimeError(f"{destination} has no folder name")
	url_name = py_lib_py_module.url_name_from_concept(resolved.name)
	if not py_lib_py_module.is_hostname_label(url_name):
		raise RuntimeError(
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
				raise RuntimeError(
					f"{destination} takes the hostname `{url_name}`, which the `@Grove` "
					f"at {grove} holds; each `@Grove` of an `@Orchard` has its own"
				)
	if source is not None and _inside(destination, ancestor=source):
		raise RuntimeError(
			f"{destination} is inside the source `@Grove`; "
			"py_bootstrap would find the nested copy"
		)
	if source is not None and _inside(source, ancestor=destination):
		raise RuntimeError(f"{destination} contains the source `@Grove`")
	for ancestor in resolved.parents:
		if orchard_py_module.is_grove(ancestor):
			raise RuntimeError(
				f"{destination} is inside the `@Grove` at {ancestor}; "
				"a `@Grove` never nests"
			)
	if destination.exists():
		if not destination.is_dir():
			raise RuntimeError(f"{destination} exists and is not a folder")
		if any(destination.iterdir()):
			raise RuntimeError(f"{destination} exists and is not empty")


def _require_clean(source: Path) -> None:
	# Untracked files block too: they never travel, but they mean someone is
	# mid-change, and a plant starts from a commit, so it takes nothing that
	# is not committed yet.
	listing = version_control_py_module.describe_uncommitted(root=source)
	if listing:
		raise RuntimeError(
			f"{source.name} has uncommitted changes; `@Commit a Writeset` them or let the "
			f"work in progress finish before planting:\n{listing}"
		)


# ---------------------------------------------------------------------------
# Plant
# ---------------------------------------------------------------------------

def _start_from_source(*, source: Path | str, destination: Path) -> str:
	held_by = version_control_remote_py_module.repository_name(str(source))
	print(f"{destination.name}: starting from the commit {held_by} holds", file=sys.stderr)
	commit = version_control_repository_py_module.start_repository(_DEV_BRANCH, source=str(source), root=destination)
	if commit is None:
		raise RuntimeError("The source holds no commit")
	for name in (_MAIN_BRANCH, _STAGING_BRANCH):
		version_control_branch_py_module.create_branch(name, commit=commit, root=destination)
	# The new `@Grove` counts its own releases and landings.
	version_control_py_module.make_tag(_FIRST_TAG, commit=commit, root=destination)
	return commit


def plant(destination: Path, *, source: Path | str | None = None) -> dict:
	source = py_bootstrap.GROVE_FOLDER_ROOT if source is None else source
	folder = version_control_remote_py_module.local_source(str(source))
	_validate_destination(source=folder, destination=destination)
	if folder is not None:
		_require_clean(folder)
		source = folder
	destination = destination.resolve()

	destination.mkdir(parents=True, exist_ok=True)
	commit = _start_from_source(source=source, destination=destination)
	if folder is None or not orchard_py_module.is_heirloom(root=folder):
		version_control_remote_py_module.add_remote(
			version_control_remote_py_module.UPSTREAM_NAME, address=str(source), root=destination
		)

	planted = {
		"ok": True,
		"status": "planted",
		"name": destination.name,
		"destination": str(destination),
		"source": version_control_remote_py_module.display_address(str(source), abbreviate=False),
		"commit": commit,
		"next": _NEXT,
	}
	return install_what_arrived_py_module.install_in_updated_grove(planted, root=destination)
