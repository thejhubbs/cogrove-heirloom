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


def test_the_committed_profile_reaches_other_readers_while_a_draft_waits(tmp_path: Path) -> None:
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	path = user_profile_py_module.profile_path(root=tmp_path)
	path.parent.mkdir(parents=True)
	rel = path.relative_to(tmp_path).as_posix()
	notes = "# User Profile Artifact\n\n---\n\n## User Profile\n\nShort answers.\n"
	path.write_text(notes, encoding="utf-8")
	assert user_profile_py_module.profile_text(root=tmp_path) is None
	artifact_history_py_module.commit_paths([rel], message="Set preferences", root=tmp_path)
	edited = notes.replace("Short", "Detailed")
	path.write_text(edited, encoding="utf-8")
	assert user_profile_py_module.profile_text(root=tmp_path) == notes
	artifact_history_py_module.commit_paths([rel], message="Change preferences", root=tmp_path)
	assert user_profile_py_module.profile_text(root=tmp_path) == edited


def test_check_grove_warns_until_the_profile_is_filed(tmp_path: Path) -> None:
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	path = user_profile_py_module.profile_path(root=tmp_path)
	path.parent.mkdir(parents=True)
	path.write_text("# User Profile Artifact\n\n---\n", encoding="utf-8")
	status, detail = user_profile_py_module.check_grove(root=tmp_path, environ={})
	assert status == "warn" and path.stem in detail
	artifact_history_py_module.commit_paths(
		[path.relative_to(tmp_path).as_posix()], message="Stub the profile", root=tmp_path,
	)
	assert user_profile_py_module.check_grove(root=tmp_path, environ={}) == ("ok", str(path))
