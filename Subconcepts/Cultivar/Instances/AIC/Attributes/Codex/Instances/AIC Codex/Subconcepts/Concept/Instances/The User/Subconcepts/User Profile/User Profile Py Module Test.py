from pathlib import Path

import py_bootstrap
import artifact_history_py_module
import py_lib_py_module
import user_profile_py_module
import version_control_repository_py_module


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


def test_the_editor_uses_each_committed_setting_and_ignores_drafts(test_grove: Path) -> None:
	path = user_profile_py_module.profile_path()
	rel = py_lib_py_module.grove_path(path)
	path.parent.mkdir(parents=True, exist_ok=True)
	assert user_profile_py_module.editor() is None
	assert user_profile_py_module.works_in_ide() is False
	notes = "# User Profile Artifact\n\n---\n\n## User Profile\n\nShort answers.\n"
	path.write_text(notes, encoding="utf-8")
	artifact_history_py_module.commit_paths([rel], message="Notes only")
	path.write_text(notes + "\n---\n\n## Editor\n\n`@IDE`\n", encoding="utf-8")
	assert user_profile_py_module.editor() is None
	assert user_profile_py_module.works_in_ide() is False
	artifact_history_py_module.commit_paths([rel], message="Set the editor")
	assert user_profile_py_module.editor() == "`@IDE`"
	assert user_profile_py_module.works_in_ide() is True
	path.write_text("# User Profile Artifact\n\n---\n\n## Editor\n\nsome editor\n", encoding="utf-8")
	assert user_profile_py_module.works_in_ide() is True
	artifact_history_py_module.commit_paths([rel], message="Change it")
	assert user_profile_py_module.editor() == "some editor"
	assert user_profile_py_module.works_in_ide() is False


def test_editor_follows_root(tmp_path) -> None:
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	path = user_profile_py_module.profile_path(root=tmp_path)
	path.parent.mkdir(parents=True)
	path.write_text("# User Profile Artifact\n\n---\n\n## Editor\n\nI work in the `@IDE`.\n", encoding="utf-8")
	assert user_profile_py_module.works_in_ide(root=tmp_path) is False
	artifact_history_py_module.commit_paths([path.relative_to(tmp_path).as_posix()], message="Use the editor", root=tmp_path)
	assert user_profile_py_module.works_in_ide(root=tmp_path) is True


def test_check_grove_reads_the_profile_and_its_editor(tmp_path: Path) -> None:
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	assert user_profile_py_module.check_grove(root=tmp_path, environ={})[0] == "warn"
	profile = user_profile_py_module.profile_path(root=tmp_path)
	profile.parent.mkdir(parents=True)
	rel = profile.relative_to(tmp_path).as_posix()
	profile.write_text("# User Profile Artifact\n", encoding="utf-8")
	artifact_history_py_module.commit_paths([rel], message="Update the profile", root=tmp_path)
	assert user_profile_py_module.check_grove(root=tmp_path, environ={})[0] == "ok"
	profile.write_text("# User Profile Artifact\n\n---\n\n## Editor\n\nsome editor\n", encoding="utf-8")
	artifact_history_py_module.commit_paths([rel], message="Update the profile", root=tmp_path)
	result = user_profile_py_module.check_grove(root=tmp_path, environ={})
	assert result[0] == "warn"
	assert "'some editor'" in result[1]
	profile.write_text("# User Profile Artifact\n\n---\n\n## Editor\n\n`@IDE`\n", encoding="utf-8")
	artifact_history_py_module.commit_paths([rel], message="Update the profile", root=tmp_path)
	assert user_profile_py_module.check_grove(root=tmp_path, environ={})[0] == "ok"
