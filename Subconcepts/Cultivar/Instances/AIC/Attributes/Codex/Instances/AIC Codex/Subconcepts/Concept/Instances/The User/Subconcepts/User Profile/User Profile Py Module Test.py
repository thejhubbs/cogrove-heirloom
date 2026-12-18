from pathlib import Path

import py_bootstrap
import py_lib_py_module
import user_profile_py_module


def test_profile_path_is_this_concepts_own_artifact() -> None:
	path = user_profile_py_module.profile_path()
	concept_folder = Path(user_profile_py_module.__file__).resolve().parent
	assert path == (
		concept_folder
		/ "Artifacts/User Profile Artifact/User Profile Artifact.mdai"
	)
	assert py_lib_py_module.is_artifact_path(
		py_lib_py_module.grove_path(path)
	)


def test_profile_path_follows_root(tmp_path) -> None:
	here = user_profile_py_module.profile_path()
	there = user_profile_py_module.profile_path(root=tmp_path)
	assert there == tmp_path / here.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)


def test_editor_reads_the_artifact(monkeypatch, tmp_path) -> None:
	path = tmp_path / "User Profile Artifact.mdai"
	monkeypatch.setattr(user_profile_py_module, "profile_path", lambda root=None: path)
	assert user_profile_py_module.editor() is None
	assert user_profile_py_module.works_in_ide() is False
	notes_alone = "# User Profile Artifact\n\n---\n\n## User Profile\n\nShort answers.\n"
	path.write_text(notes_alone, encoding="utf-8")
	assert user_profile_py_module.editor() is None
	assert user_profile_py_module.works_in_ide() is False
	path.write_text(notes_alone + "\n---\n\n## Editor\n\n`@IDE`\n", encoding="utf-8")
	assert user_profile_py_module.editor() == "`@IDE`"
	assert user_profile_py_module.works_in_ide() is True


def test_an_editor_that_does_not_name_the_ide_is_not_worked_in(monkeypatch, tmp_path) -> None:
	path = tmp_path / "User Profile Artifact.mdai"
	monkeypatch.setattr(user_profile_py_module, "profile_path", lambda root=None: path)
	path.write_text("# User Profile Artifact\n\n---\n\n## Editor\n\nsome editor\n", encoding="utf-8")
	assert user_profile_py_module.editor() == "some editor"
	assert user_profile_py_module.works_in_ide() is False


def test_editor_follows_root(tmp_path) -> None:
	path = user_profile_py_module.profile_path(root=tmp_path)
	path.parent.mkdir(parents=True)
	path.write_text("# User Profile Artifact\n\n---\n\n## Editor\n\nI work in the `@IDE`.\n", encoding="utf-8")
	assert user_profile_py_module.works_in_ide(root=tmp_path) is True
