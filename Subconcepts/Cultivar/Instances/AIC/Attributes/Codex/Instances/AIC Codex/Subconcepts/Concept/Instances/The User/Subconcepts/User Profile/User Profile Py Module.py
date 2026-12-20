from collections.abc import Mapping
from pathlib import Path

from mdai_file_py_module import MdaiFile
import py_bootstrap
import py_lib_py_module


_ARTIFACT = "User Profile Artifact"
_EDITOR_MDAI_BODY_SECTION = "Editor"
IDE_CONCEPT_REFERENCE = "`@IDE`"


def profile_path(*, root: Path | None = None) -> Path:
	# `@User Profile Artifact` sits in the `Artifacts/` collector of `@User Profile` itself,
	# so it is found from this file's folder, wherever that folder is moved.
	folder = Path(__file__).resolve().parent
	if root is not None:
		folder = Path(root) / folder.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
	return folder / py_lib_py_module.ARTIFACTS_COLLECTOR / _ARTIFACT / f"{_ARTIFACT}.mdai"


def editor(*, root: Path | None = None) -> str | None:
	path = profile_path(root=root)
	if not path.is_file():
		return None
	mdai_body_section = MdaiFile.from_path(path).get_mdai_heading(
		_EDITOR_MDAI_BODY_SECTION,
		required=False,
	)
	if mdai_body_section is None:
		return None
	return mdai_body_section.mdai_heading_body_text or None


def works_in_ide(*, root: Path | None = None) -> bool:
	text = editor(root=root)
	return text is not None and IDE_CONCEPT_REFERENCE in text


def check_grove(*, root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
	path = profile_path(root=root)
	if not path.is_file():
		return "warn", f"`@{path.stem}` is unfilled; `@Set Up a Grove` fills it"
	configured = editor(root=root)
	if configured is not None and not works_in_ide(root=root):
		return "warn", (
			f"`@User Profile - Editor` holds {configured!r}; write "
			f"{IDE_CONCEPT_REFERENCE} there, or leave it out "
			"where `@The User` works in a terminal"
		)
	return "ok", str(path)
