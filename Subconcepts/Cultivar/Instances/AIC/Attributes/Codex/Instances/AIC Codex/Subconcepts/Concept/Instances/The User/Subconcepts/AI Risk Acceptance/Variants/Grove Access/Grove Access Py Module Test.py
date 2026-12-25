from pathlib import Path

import pytest

import artifact_history_py_module
import grove_access_py_module
import py_bootstrap
import py_lib_py_module


def _in_work_grove(monkeypatch: pytest.MonkeyPatch, *, answer: bool) -> None:
	monkeypatch.setattr(grove_access_py_module.py_lib_py_module, "is_work_grove", lambda **_: answer)


def test_artifact_path_is_this_concepts_own_artifact() -> None:
	path = grove_access_py_module.artifact_path()
	concept_folder = Path(grove_access_py_module.__file__).resolve().parent
	assert path == concept_folder / "Artifacts/Grove Access Artifact/Grove Access Artifact.mdai"
	assert py_lib_py_module.is_artifact_path(py_lib_py_module.grove_path(path))


def test_artifact_path_follows_root(tmp_path) -> None:
	here = grove_access_py_module.artifact_path()
	there = grove_access_py_module.artifact_path(root=tmp_path)
	assert there == tmp_path / here.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)


def test_only_a_committed_reach_settles_the_problem(test_grove: Path) -> None:
	path = grove_access_py_module.artifact_path()
	rel = path.relative_to(test_grove).as_posix()
	assert len(grove_access_py_module.problems()) == 1
	path.parent.mkdir(parents=True, exist_ok=True)
	stub = "# Grove Access Artifact\n\n---\n"
	path.write_text(stub, encoding="utf-8")
	artifact_history_py_module.commit_paths([rel], message="Stub Grove Access")
	assert len(grove_access_py_module.problems()) == 1
	path.write_text(stub + "\n## Reach\n", encoding="utf-8")
	artifact_history_py_module.commit_paths([rel], message="Leave Reach empty")
	assert len(grove_access_py_module.problems()) == 1
	path.write_text(stub + "\n## Reach\n\nThis machine only.\n", encoding="utf-8")
	assert len(grove_access_py_module.problems()) == 1
	artifact_history_py_module.commit_paths([rel], message="Accept Grove Access on this machine")
	path.unlink()
	assert grove_access_py_module.problems() == []
	artifact_history_py_module.commit_paths([rel], message="Remove the acceptance")
	assert len(grove_access_py_module.problems()) == 1


def test_reach_needs_text_somewhere_under_its_own_heading(test_grove: Path) -> None:
	path = grove_access_py_module.artifact_path()
	rel = path.relative_to(test_grove).as_posix()
	path.parent.mkdir(parents=True, exist_ok=True)
	headings = "# Grove Access Artifact\n\n---\n\n## Reach\n\n### Local\n\n### Remote\n\n#### Files\n"
	path.write_text(headings + "\n---\n\n## Consent\n\nAgreed.\n", encoding="utf-8")
	artifact_history_py_module.commit_paths([rel], message="Leave the scope of access empty")
	assert len(grove_access_py_module.problems()) == 1

	path.write_text(headings + "\nRead the shared folder.\n", encoding="utf-8")
	assert len(grove_access_py_module.problems()) == 1
	artifact_history_py_module.commit_paths([rel], message="Grant access to one folder")
	assert grove_access_py_module.problems() == []


def test_a_work_grove_raises_nothing(monkeypatch, tmp_path) -> None:
	_in_work_grove(monkeypatch, answer=True)
	monkeypatch.setattr(grove_access_py_module, "artifact_path", lambda: tmp_path / "absent.mdai")
	assert grove_access_py_module.problems() == []
