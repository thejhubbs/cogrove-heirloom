import subprocess
from pathlib import Path

import pytest

import work_grove_py_module


def _git(*args: str, root: Path) -> None:
	subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)


def test_each_folder_of_the_grove_names_the_same_work_grove(tmp_path: Path) -> None:
	grove = tmp_path / "grove"
	grove.mkdir()
	_git("init", "-q", root=grove)
	(grove / "file.txt").write_text("base", encoding="utf-8")
	_git("add", "file.txt", root=grove)
	_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base", root=grove)
	_git("worktree", "add", "-q", "-b", "work/alpha", ".worktrees/alpha", root=grove)
	expected = grove.resolve() / ".worktrees" / "beta-2"

	for root in (grove, grove / ".worktrees" / "alpha"):
		assert work_grove_py_module.work_grove_folder("beta-2", root=root) == expected
	assert work_grove_py_module.work_grove_branch("beta-2") == "work/beta-2"
	assert work_grove_py_module.trial_work_grove_branch("beta-2") == "trial/beta-2"


def test_a_version_control_branch_says_whether_its_work_grove_is_a_trial() -> None:
	assert work_grove_py_module.is_trial_work_grove_branch(work_grove_py_module.trial_work_grove_branch("alpha"))
	assert not work_grove_py_module.is_trial_work_grove_branch(work_grove_py_module.work_grove_branch("alpha"))
	assert not work_grove_py_module.is_trial_work_grove_branch("dev")
	assert not work_grove_py_module.is_trial_work_grove_branch("trial")
	assert not work_grove_py_module.is_trial_work_grove_branch(None)


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")


def test_artifact_files_lists_each_artifact_file_at_any_depth(tmp_path: Path) -> None:
	folder = tmp_path / "grove"
	folder.mkdir()
	_git("init", "-q", root=folder)
	deep = "Subconcepts/Cultivar/Instances/A/Subconcepts/" + "/".join(f"Level {n}" for n in range(12))
	_write(folder / ".gitignore", text="**/Artifacts/\n/ignored.txt\nnode_modules/\n")
	_write(folder / "Subconcepts/Cultivar/Instances/A/A.mdai", text="# A\n")
	_write(folder / "ignored.txt", text="not an artifact")
	_write(folder / "Subconcepts/Cultivar/Instances/A/node_modules/x.js", text="not an artifact")
	_write(folder / "Subconcepts/Cultivar/Instances/A/Artifacts/Note/Note.mdai", text="# Note\n")
	_write(folder / "Subconcepts/Cultivar/Instances/A/Artifacts/Note/Assets/inner.txt", text="inner")
	_write(folder / f"{deep}/Artifacts/Card/Card.mdai", text="# Card\n")

	files = work_grove_py_module.artifact_files(folder)

	assert files == sorted([
		"Subconcepts/Cultivar/Instances/A/Artifacts/Note/Assets/inner.txt",
		"Subconcepts/Cultivar/Instances/A/Artifacts/Note/Note.mdai",
		f"{deep}/Artifacts/Card/Card.mdai",
	])
	assert work_grove_py_module.artifact_of(f"{deep}/Artifacts/Card/Card.mdai") == (deep, f"{deep}/Artifacts/Card")
	assert work_grove_py_module.artifact_of("Subconcepts/Cultivar/Instances/A/Artifacts/Note/Assets/inner.txt") == (
		"Subconcepts/Cultivar/Instances/A",
		"Subconcepts/Cultivar/Instances/A/Artifacts/Note",
	)


@pytest.mark.parametrize(
	"name",
	["", "Alpha", "two words", "a--b", "-a", "a-", "a/b", "..", "a_b", "x" * 25],
)
def test_a_name_that_is_not_a_slug_is_refused(name: str, tmp_path: Path) -> None:
	with pytest.raises(ValueError, match="not a `@Work Grove` name"):
		work_grove_py_module.work_grove_branch(name)
	with pytest.raises(ValueError, match="not a `@Work Grove` name"):
		work_grove_py_module.trial_work_grove_branch(name)
	with pytest.raises(ValueError, match="not a `@Work Grove` name"):
		work_grove_py_module.work_grove_folder(name, root=tmp_path)


def test_a_run_is_inside_a_folder_by_its_root_or_its_shell(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	folder = (tmp_path / "grove/.worktrees/alpha").resolve()
	(folder / "deep").mkdir(parents=True)
	beside = folder.parent / "alpha-2"
	beside.mkdir()
	monkeypatch.chdir(tmp_path)

	assert work_grove_py_module.runs_inside(folder, root=folder)
	assert work_grove_py_module.runs_inside(folder, root=folder / "deep")
	assert not work_grove_py_module.runs_inside(folder, root=folder.parent)
	assert not work_grove_py_module.runs_inside(folder, root=beside)

	monkeypatch.chdir(folder / "deep")
	assert work_grove_py_module.runs_inside(folder, root=folder.parent)


def test_outside_links_names_each_link_to_a_folder_out_of_the_work_grove(tmp_path: Path) -> None:
	folder = (tmp_path / "work-grove").resolve()
	outside = (tmp_path / "outside").resolve()
	(folder / "a/b").mkdir(parents=True)
	(folder / "inner").mkdir()
	outside.mkdir()
	_write(outside / "file.txt", text="keep")
	(folder / "a/b/out").symlink_to(outside, target_is_directory=True)
	(folder / "a/in").symlink_to(folder / "inner", target_is_directory=True)
	(folder / "a/file").symlink_to(outside / "file.txt")

	assert work_grove_py_module.outside_links(folder) == [{"path": "a/b/out", "target": str(outside)}]


def test_files_under_lists_each_file_at_any_depth(tmp_path: Path) -> None:
	_write(tmp_path / "z/held.txt", text="held")
	_write(tmp_path / "a/b/c.txt", text="c")
	(tmp_path / "empty").mkdir()

	assert work_grove_py_module.files_under(tmp_path) == ["a/b/c.txt", "z/held.txt"]
