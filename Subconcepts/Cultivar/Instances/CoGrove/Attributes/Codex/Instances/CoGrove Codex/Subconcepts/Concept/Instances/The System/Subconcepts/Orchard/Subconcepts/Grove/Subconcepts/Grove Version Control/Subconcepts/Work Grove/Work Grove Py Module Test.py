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
	_write(folder / "Artifacts/House Copy/House Copy.mdai", text="# House Copy\n")
	_write(folder / ".cache/artifact-snapshot/Artifacts/House Copy/House Copy.mdai", text="snapshot")
	_write(folder / ".worktrees/pocket/Artifacts/House Copy/House Copy.mdai", text="another copy")
	_write(folder / "node_modules/library/Artifacts/Build.txt", text="output")
	_write(folder / "Subconcepts/Cultivar/Instances/A/node_modules/x.js", text="not an artifact")
	_write(folder / "Subconcepts/Cultivar/Instances/A/Artifacts/Note/Note.mdai", text="# Note\n")
	_write(folder / "Subconcepts/Cultivar/Instances/A/Artifacts/Note/Assets/inner.txt", text="inner")
	_write(folder / f"{deep}/Artifacts/Card/Card.mdai", text="# Card\n")

	files = work_grove_py_module.artifact_files(folder)

	assert files == sorted([
		"Artifacts/House Copy/House Copy.mdai",
		"Subconcepts/Cultivar/Instances/A/Artifacts/Note/Assets/inner.txt",
		"Subconcepts/Cultivar/Instances/A/Artifacts/Note/Note.mdai",
		f"{deep}/Artifacts/Card/Card.mdai",
	])
	assert work_grove_py_module.artifact_of("Artifacts/House Copy/House Copy.mdai") == (".", "Artifacts/House Copy")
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

	base = {"name": "alpha", "work_grove": str(folder), "primary_grove_folder": str(tmp_path / "grove")}
	where = [folder, folder / "deep", folder.parent, beside]
	found = [work_grove_py_module.inside(base, py_script="retire_a_work_grove_py_script", root=root) for root in where]
	assert [refused and (refused["ok"], refused["status"]) for refused in found] == [(False, "inside"), (False, "inside"), None, None]
	assert f'pycli -C "{tmp_path / "grove"}" retire_a_work_grove_py_script alpha' in found[0]["reason"]

	monkeypatch.chdir(folder / "deep")
	assert work_grove_py_module.inside(base, py_script="retire_a_work_grove_py_script", root=folder.parent) is not None


def test_what_is_left_over_is_named_file_by_file_at_any_depth(tmp_path: Path) -> None:
	_write(tmp_path / "z/held.txt", text="held")
	_write(tmp_path / "a/b/c.txt", text="c")
	(tmp_path / "empty").mkdir()

	result = work_grove_py_module.left_over({"work_grove": str(tmp_path)}, work_grove_branch_deleted="abc")

	assert (result["ok"], result["status"], result["work_grove_branch_deleted"]) == (False, "leftover", "abc")
	assert result["leftover"] == ["a/b/c.txt", "z/held.txt"]
