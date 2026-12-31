from pathlib import Path

import py_lib_py_module
import grove_version_control_py_module


# No third-party imports. `@Dependency - Inspection` reads this on a `@Grove` with nothing
# installed.

HEIRLOOM_GROVE = "heirloom_grove"
INSIDE_GROVES = "inside_groves"
NO_ORCHARD = "no_orchard"

# Each `@Heirloom - Channel`: the `@Main Branch` for each `@Release`, or the
# `@Staging Branch` for each `@Landing`.
HEIRLOOM_CHANNELS = (
	grove_version_control_py_module.MAIN_BRANCH,
	grove_version_control_py_module.STAGING_BRANCH,
)

# The two root files that make every other file of a `@Grove` importable.
GROVE_MARKERS = ("py_entry.py", "py_bootstrap.py")

_HEIRLOOM_FOLDER = Path("Attributes/Heirloom Grove")
_GROVES_FOLDER = Path("Subconcepts/Grove/Instances")


def is_grove(folder: Path) -> bool:
	return all((folder / marker).is_file() for marker in GROVE_MARKERS)


def heirloom_folder(orchard: Path) -> Path:
	return orchard / _HEIRLOOM_FOLDER


def groves_folder(orchard: Path) -> Path:
	return orchard / _GROVES_FOLDER


def promise_facet_path(orchard: Path) -> Path:
	return orchard / f"{orchard.name}.mdai"


def charter_path(orchard: Path) -> Path:
	return orchard / f"{orchard.name} Charter.mdai"


def _root_above(folder: Path, *, relative: Path) -> Path | None:
	# Match the whole path from the root, even when the folder has yet to be made.
	for part in reversed(relative.parts):
		if folder.name != part:
			return None
		folder = folder.parent
	return folder


def _place(folder: Path) -> tuple[str, Path | None]:
	orchard = _root_above(folder, relative=_HEIRLOOM_FOLDER)
	if orchard is not None and groves_folder(orchard).is_dir():
		return HEIRLOOM_GROVE, orchard
	orchard = _root_above(folder.parent, relative=_GROVES_FOLDER)
	if orchard is not None and heirloom_folder(orchard).is_dir():
		return INSIDE_GROVES, orchard
	return NO_ORCHARD, None


def orchard_place(*, root: Path | None = None) -> tuple[str, Path | None]:
	# A `@Work Grove` answers as the `@Grove` it sits in does.
	return _place(py_lib_py_module.primary_grove_folder(root=root))


def is_heirloom(*, root: Path | None = None) -> bool:
	return orchard_place(root=root)[0] == HEIRLOOM_GROVE


def orchard_of(folder: Path) -> Path | None:
	return _place(folder.resolve())[1]


def orchard_groves(orchard: Path) -> list[Path]:
	folders = [heirloom_folder(orchard), *sorted(groves_folder(orchard).iterdir())]
	return [folder for folder in folders if is_grove(folder)]


def grove_named(orchard: Path, *, name: str) -> Path:
	groves = orchard_groves(orchard)
	# A name can identify both the serving and working copies. Only accept
	# a path when it exactly names one of the folders we found.
	matches = [folder for folder in groves if folder.name == name or folder.relative_to(orchard).as_posix() == name]
	if len(matches) == 1:
		return matches[0]
	if matches:
		choices = " or ".join(folder.relative_to(orchard).as_posix() for folder in matches)
		raise ValueError(f"More than one `@Grove` is named `{name}`. Give the path from the `@Orchard`: {choices}.")
	raise ValueError(f"{orchard} holds no `@Grove` named `{name}`: {', '.join(folder.name for folder in groves)}")
