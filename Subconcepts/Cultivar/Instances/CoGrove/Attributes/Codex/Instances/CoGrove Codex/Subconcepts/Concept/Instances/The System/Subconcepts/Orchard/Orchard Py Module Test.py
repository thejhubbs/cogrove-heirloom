import subprocess
from pathlib import Path

import pytest

import orchard_py_module


def _git(*args: str, root: Path) -> None:
	subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	)


def _grove(folder: Path) -> Path:
	folder.mkdir(parents=True)
	_git("init", "-q", root=folder)
	return folder.resolve()


def test_the_grove_in_the_reserved_attribute_serves_the_orchard(tmp_path: Path) -> None:
	heirloom = _grove(tmp_path / "Orchard/Attributes/Heirloom Grove")
	(tmp_path / "Orchard/Subconcepts/Grove/Instances").mkdir(parents=True)
	assert orchard_py_module.orchard_place(root=heirloom) == (
		orchard_py_module.HEIRLOOM_GROVE,
		(tmp_path / "Orchard").resolve(),
	)
	assert orchard_py_module.is_heirloom(root=heirloom)


def test_an_immediate_grove_instance_belongs_to_the_orchard(tmp_path: Path) -> None:
	(tmp_path / "Orchard/Attributes/Heirloom Grove").mkdir(parents=True)
	inside = _grove(tmp_path / "Orchard/Subconcepts/Grove/Instances/Sandbox")
	assert orchard_py_module.orchard_place(root=inside) == (
		orchard_py_module.INSIDE_GROVES,
		(tmp_path / "Orchard").resolve(),
	)
	assert not orchard_py_module.is_heirloom(root=inside)


def test_a_root_missing_either_folder_is_no_orchard(tmp_path: Path) -> None:
	nowhere = (orchard_py_module.NO_ORCHARD, None)
	alone = _grove(tmp_path / "Alone/Attributes/Heirloom Grove")
	assert orchard_py_module.orchard_place(root=alone) == nowhere
	orphan = _grove(tmp_path / "Orphan/Subconcepts/Grove/Instances/Sandbox")
	assert orchard_py_module.orchard_place(root=orphan) == nowhere
	# Beside both folders and inside neither.
	(tmp_path / "Orchard/Attributes/Heirloom Grove").mkdir(parents=True)
	(tmp_path / "Orchard/Subconcepts/Grove/Instances").mkdir(parents=True)
	beside = _grove(tmp_path / "Orchard/Sandbox")
	assert orchard_py_module.orchard_place(root=beside) == nowhere


def test_a_work_grove_answers_as_its_primary_grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	heirloom = _grove(tmp_path / "Orchard/Attributes/Heirloom Grove")
	(tmp_path / "Orchard/Subconcepts/Grove/Instances").mkdir(parents=True)
	(heirloom / "file").write_text("", encoding="utf-8")
	_git("add", "file", root=heirloom)
	_git("commit", "-q", "-m", "root", root=heirloom)
	_git("worktree", "add", "-q", "-b", "work/alpha", ".worktrees/alpha", root=heirloom)
	assert orchard_py_module.orchard_place(root=heirloom / ".worktrees/alpha") == (
		orchard_py_module.HEIRLOOM_GROVE,
		(tmp_path / "Orchard").resolve(),
	)


def test_outside_a_repository_is_refused(tmp_path: Path) -> None:
	with pytest.raises(RuntimeError):
		orchard_py_module.orchard_place(root=tmp_path)


def _orchard(folder: Path) -> Path:
	(folder / "Attributes/Heirloom Grove").mkdir(parents=True)
	(folder / "Subconcepts/Grove/Instances").mkdir(parents=True)
	return folder.resolve()


def test_a_folder_not_yet_made_sits_in_the_orchard_its_place_gives(tmp_path: Path) -> None:
	orchard = _orchard(tmp_path / "Orchard")
	assert orchard_py_module.orchard_of(orchard / "Subconcepts/Grove/Instances/Sandbox") == orchard
	# A `@Folder` already made answers too, and needs no `@Version Control Repository` in it.
	assert orchard_py_module.orchard_of(orchard / "Attributes/Heirloom Grove") == orchard


def test_a_relative_folder_is_read_from_the_current_directory(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	orchard = _orchard(tmp_path / "Orchard")
	monkeypatch.chdir(orchard / "Attributes/Heirloom Grove")
	assert orchard_py_module.orchard_of(Path("../../Subconcepts/Grove/Instances/Sandbox")) == orchard


def test_a_folder_anywhere_else_sits_in_no_orchard(tmp_path: Path) -> None:
	orchard = _orchard(tmp_path / "Orchard")
	# Beside both folders, and two levels below the folder that holds the applications.
	assert orchard_py_module.orchard_of(orchard / "Sandbox") is None
	assert orchard_py_module.orchard_of(orchard / "Subconcepts/Grove/Instances/Sandbox/Inner") is None
	# One folder of the two is missing.
	(tmp_path / "Orphan/Subconcepts/Grove/Instances").mkdir(parents=True)
	assert orchard_py_module.orchard_of(tmp_path / "Orphan/Subconcepts/Grove/Instances/Sandbox") is None
	assert orchard_py_module.orchard_of(tmp_path / "Alone/Attributes/Heirloom Grove") is None


def _marked(folder: Path) -> Path:
	folder.mkdir(parents=True, exist_ok=True)
	for marker in orchard_py_module.GROVE_MARKERS:
		(folder / marker).write_text("", encoding="utf-8")
	return folder


def test_a_folder_that_holds_both_markers_is_a_grove(tmp_path: Path) -> None:
	assert orchard_py_module.is_grove(_marked(tmp_path / "Sandbox"))


def test_a_folder_short_of_a_marker_is_no_grove(tmp_path: Path) -> None:
	bare = tmp_path / "Bare"
	bare.mkdir()
	assert not orchard_py_module.is_grove(bare)
	for marker in orchard_py_module.GROVE_MARKERS:
		short = _marked(tmp_path / f"Short of {marker}")
		(short / marker).unlink()
		assert not orchard_py_module.is_grove(short)
		# A folder of the marker's name is no marker.
		(short / marker).mkdir()
		assert not orchard_py_module.is_grove(short)
	# Neither is a path with no folder at it.
	assert not orchard_py_module.is_grove(tmp_path / "Unmade")
	(bare / "file.txt").write_text("", encoding="utf-8")
	assert not orchard_py_module.is_grove(bare / "file.txt")


def test_an_orchard_lists_the_heirloom_then_each_grove_inside_groves(tmp_path: Path) -> None:
	orchard = _orchard(tmp_path / "Orchard")
	_marked(orchard / "Attributes/Heirloom Grove")
	assert orchard_py_module.orchard_groves(orchard) == [orchard / "Attributes/Heirloom Grove"]
	for folder in ("Subconcepts/Grove/Instances/Sandbox", "Subconcepts/Grove/Instances/Atelier", "Subconcepts/Grove/Instances/Atelier/Inner", "Elsewhere/Waiting"):
		_marked(orchard / folder)
	assert orchard_py_module.orchard_groves(orchard) == [
		orchard / "Attributes/Heirloom Grove",
		orchard / "Subconcepts/Grove/Instances/Atelier",
		orchard / "Subconcepts/Grove/Instances/Sandbox",
	]


def test_a_folder_that_is_no_grove_is_left_out_of_an_orchards_groves(tmp_path: Path) -> None:
	orchard = _orchard(tmp_path / "Orchard")
	sandbox = _marked(orchard / "Subconcepts/Grove/Instances/Sandbox")
	# An `@Heirloom` not yet cloned into, a folder a plant left behind, and the file git uses
	# to keep the empty folder.
	leftover = orchard / "Subconcepts/Grove/Instances/Leftover"
	leftover.mkdir()
	(leftover / orchard_py_module.GROVE_MARKERS[0]).write_text("", encoding="utf-8")
	(orchard / "Subconcepts/Grove/Instances/.gitkeep").write_text("", encoding="utf-8")
	assert orchard_py_module.orchard_groves(orchard) == [sandbox]


def test_the_heirloom_path_is_known_before_the_clone(tmp_path: Path) -> None:
	# Read from where it sits, so it answers before the folder is cloned into.
	assert orchard_py_module.heirloom_folder(tmp_path / "Orchard") == tmp_path / "Orchard/Attributes/Heirloom Grove"
	assert orchard_py_module.HEIRLOOM_CHANNELS == ("main", "staging")


def test_the_destination_and_named_files_are_known_before_the_orchard_exists(tmp_path: Path) -> None:
	orchard = tmp_path / "Workshop Orchard"
	assert orchard_py_module.groves_folder(orchard) == orchard / "Subconcepts/Grove/Instances"
	assert orchard_py_module.promise_facet_path(orchard) == orchard / "Workshop Orchard.mdai"
	assert orchard_py_module.charter_path(orchard) == orchard / "Workshop Orchard Charter.mdai"
	assert not orchard.exists()


def test_grove_named_finds_only_listed_groves_by_their_exact_name(tmp_path: Path) -> None:
	orchard = _orchard(tmp_path / "Orchard")
	heirloom = _marked(orchard / "Attributes/Heirloom Grove")
	bakery = _marked(orchard / "Subconcepts/Grove/Instances/Corner Bakery")
	(orchard / "Subconcepts/Grove/Instances/Leftover").mkdir()
	assert orchard_py_module.grove_named(orchard, name="Heirloom Grove") == heirloom
	assert orchard_py_module.grove_named(orchard, name="Corner Bakery") == bakery
	for name in ("Leftover", "corner bakery", "../../../Attributes/Heirloom Grove"):
		with pytest.raises(ValueError, match="Heirloom Grove, Corner Bakery"):
			orchard_py_module.grove_named(orchard, name=name)


def test_same_name_requires_the_exact_orchard_path(tmp_path: Path) -> None:
	orchard = _orchard(tmp_path / "Orchard")
	serving = _marked(orchard / "Attributes/Heirloom Grove")
	working = _marked(orchard / "Subconcepts/Grove/Instances/Heirloom Grove")
	with pytest.raises(ValueError, match="Attributes/Heirloom Grove or Subconcepts/Grove/Instances/Heirloom Grove"):
		orchard_py_module.grove_named(orchard, name="Heirloom Grove")
	for grove in (serving, working):
		assert orchard_py_module.grove_named(orchard, name=grove.relative_to(orchard).as_posix()) == grove
	for name in ("Attributes/../Attributes/Heirloom Grove", str(working), "Subconcepts/Grove/Instances/Missing"):
		with pytest.raises(ValueError, match="holds no"):
			orchard_py_module.grove_named(orchard, name=name)


def test_only_the_reserved_path_makes_a_grove_the_heirloom(tmp_path: Path) -> None:
	orchard = _orchard(tmp_path / "Orchard")
	heirloom = _marked(orchard / "Attributes/Heirloom Grove")
	working = _marked(_grove(orchard / "Subconcepts/Grove/Instances/Official Heirloom Grove"))
	assert orchard_py_module.orchard_place(root=working) == (orchard_py_module.INSIDE_GROVES, orchard)
	for other in ("Heirloom", "Groves/Bakery", "Attributes/Bakery", "Other/Heirloom Grove", "Subconcepts/Other/Instances/Bakery"):
		assert orchard_py_module.orchard_of(_marked(orchard / other)) is None
	assert orchard_py_module.orchard_groves(orchard) == [heirloom, working]
