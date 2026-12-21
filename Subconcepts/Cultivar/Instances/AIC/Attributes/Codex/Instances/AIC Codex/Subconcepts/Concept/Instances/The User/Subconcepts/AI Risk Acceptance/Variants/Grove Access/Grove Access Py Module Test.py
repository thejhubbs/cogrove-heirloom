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


def test_only_a_committed_answer_settles_the_problem(test_grove: Path) -> None:
	path = grove_access_py_module.artifact_path()
	rel = path.relative_to(test_grove).as_posix()
	assert len(grove_access_py_module.problems()) == 1
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text("# Grove Access Artifact\n\n---\n", encoding="utf-8")
	assert len(grove_access_py_module.problems()) == 1
	artifact_history_py_module.commit_paths([rel], message="Record the answer")
	path.unlink()
	assert grove_access_py_module.problems() == []
	artifact_history_py_module.commit_paths([rel], message="Remove the answer")
	assert len(grove_access_py_module.problems()) == 1


def test_a_work_grove_raises_nothing(monkeypatch, tmp_path) -> None:
	_in_work_grove(monkeypatch, answer=True)
	monkeypatch.setattr(grove_access_py_module, "artifact_path", lambda: tmp_path / "absent.mdai")
	assert grove_access_py_module.problems() == []
