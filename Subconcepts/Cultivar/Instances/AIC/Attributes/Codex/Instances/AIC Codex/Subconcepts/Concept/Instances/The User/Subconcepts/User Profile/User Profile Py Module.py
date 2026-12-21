from collections.abc import Mapping
from pathlib import Path

import py_bootstrap
import artifact_history_py_module
from mdai_file_py_module import MdaiFile
import py_lib_py_module


_FOLDER = Path(__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
_ARTIFACT = "User Profile Artifact"
_EDITOR_MDAI_BODY_SECTION = "Editor"
IDE_CONCEPT_REFERENCE = "`@IDE`"


def profile_path(*, root: Path | None = None) -> Path:
	# `@User Profile Artifact` sits in the `Artifacts/` collector of `@User Profile` itself,
	# so it is found from this file's folder, wherever that folder is moved.
	folder = (root or py_bootstrap.GROVE_FOLDER_ROOT) / _FOLDER
	return folder / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"


def profile_text(*, root: Path | None = None) -> str | None:
	folder = root or py_bootstrap.GROVE_FOLDER_ROOT
	path = profile_path(root=folder).relative_to(folder).as_posix()
	return artifact_history_py_module.snapshot(root=folder).read_text(path)


def _editor(text: str | None) -> str | None:
	if text is None:
		return None
	mdai_body_section = MdaiFile.from_text(text).get_mdai_heading(
		_EDITOR_MDAI_BODY_SECTION,
		required=False,
	)
	if mdai_body_section is None:
		return None
	return mdai_body_section.mdai_heading_body_text or None


def editor(*, root: Path | None = None) -> str | None:
	return _editor(profile_text(root=root))


def works_in_ide(*, root: Path | None = None) -> bool:
	text = editor(root=root)
	return text is not None and IDE_CONCEPT_REFERENCE in text


def check_grove(*, root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
	path = profile_path(root=root)
	text = profile_text(root=root)
	if text is None:
		return "warn", f"`@{path.stem}` is unfilled; `@Set Up a Grove` fills it"
	configured = _editor(text)
	if configured is not None and IDE_CONCEPT_REFERENCE not in configured:
		return "warn", (
			f"`@User Profile - Editor` holds {configured!r}; write "
			f"{IDE_CONCEPT_REFERENCE} there, or leave it out "
			"where `@The User` works in a terminal"
		)
	return "ok", str(path)
