import subprocess
from pathlib import Path

import pytest

import artifact_history_py_module
import plant_a_work_grove_py_module
import version_control_branch_py_module
import version_control_py_module
import work_grove_py_module


_KEPT = "Subconcepts/Cultivar/Instances/Kept"
_DEEP = "Subconcepts/Cultivar/Instances/Kept/Subconcepts/" + "/".join(f"Level {n}" for n in range(12))
_FRESH = "Subconcepts/Cultivar/Instances/Fresh"


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args], check=True, capture_output=True, text=True
	).stdout.strip()


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root = tmp_path / "grove"
	root.mkdir()
	_git("init", "-q", "--initial-branch=master", root=root)
	_write(root / "py_entry.py", text="# Grove Python entry 1\n")
	_write(root / ".gitignore", text=".env\n.cache/\n**/Artifacts/\n/.worktrees/\n")
	_write(root / f"{_KEPT}/Kept.mdai", text="# Kept\n")
	_write(root / f"{_DEEP}/Level 11.mdai", text="# Level 11\n")
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", "base", root=root)
	_git("branch", "-m", "master", "main", root=root)
	_git("branch", "staging", root=root)
	_git("switch", "-q", "-c", "dev", root=root)
	_write(root / f"{_FRESH}/Fresh.mdai", text="# Fresh\n")
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", "direct work", root=root)

	_write(root / ".env", text="SECRET=1\n")
	_write(root / f"{_KEPT}/Artifacts/Note/Note.mdai", text="# Note\n")
	_write(root / f"{_KEPT}/Artifacts/Note/Assets/inner.txt", text="inner")
	_write(root / f"{_DEEP}/Artifacts/Card/Card.mdai", text="# Card\n")
	_write(root / f"{_FRESH}/Artifacts/New/New.mdai", text="# New\n")
	artifact_history_py_module.commit_paths(work_grove_py_module.artifact_files(root), message="File the notes", root=root)
	return root


@pytest.fixture
def steps(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Path]]:
	seen: list[tuple[str, Path]] = []

	def fake_run_py_script(name: str, *, root: Path, args=(), python=None) -> dict:
		seen.append((name, root))
		assert name == "install_what_arrived_py_script" and args == ()
		checks = [
			{"name": "git", "status": "ok", "detail": ""},
			{"name": "forge sign-in", "status": "warn", "detail": "sign-in failed"},
		]
		return {
			"ok": True, "steps": [], "findings": checks[1:],
			"install_dependencies": {"mode": "lock"}, "check": {"ok": True, "checks": checks},
		}

	monkeypatch.setattr(plant_a_work_grove_py_module.install_what_arrived_py_module.create_a_grove_py_module, "run_py_script", fake_run_py_script)
	return seen


def _install_fails(monkeypatch: pytest.MonkeyPatch) -> None:
	# The install in the `@Work Grove` fails, as one does when npm cannot reach its registry.
	create_a_grove = plant_a_work_grove_py_module.install_what_arrived_py_module.create_a_grove_py_module
	stood_in = create_a_grove.run_py_script

	def run_py_script(name: str, **kwargs) -> dict:
		if name == "install_what_arrived_py_script":
			raise create_a_grove.CreateAGroveError(f"{name} failed: npm install failed")
		return stood_in(name, **kwargs)

	monkeypatch.setattr(create_a_grove, "run_py_script", run_py_script)


def test_plant_makes_a_whole_work_grove_from_the_staging_branch(grove: Path, steps: list) -> None:
	planted = plant_a_work_grove_py_module.plant("alpha", root=grove)
	work_grove = grove.resolve() / ".worktrees/alpha"

	assert planted["work_grove"] == str(work_grove)
	assert planted["work_grove_branch"] == "work/alpha"
	assert planted["source"] == str(grove.resolve())
	assert planted["started_from"] == _git("rev-parse", "staging", root=grove)
	assert planted["resumed"] is False
	assert planted["dev_branch_ahead_of_staging_branch"] == 1
	assert _git("symbolic-ref", "--short", "HEAD", root=work_grove) == "work/alpha"
	assert not (work_grove / f"{_FRESH}/Fresh.mdai").exists()

	assert (work_grove / ".env").read_text(encoding="utf-8") == "SECRET=1\n"
	assert (work_grove / f"{_KEPT}/Artifacts/Note/Assets/inner.txt").read_text(encoding="utf-8") == "inner"
	assert (work_grove / f"{_DEEP}/Artifacts/Card/Card.mdai").is_file()
	assert not (work_grove / f"{_FRESH}/Artifacts").exists()
	assert planted["artifacts"] == {
		"copied": 2,
		"files": 3,
		"left_behind": [f"{_FRESH}/Artifacts/New"],
	}

	assert steps == [("install_what_arrived_py_script", work_grove)]
	assert planted["check_a_grove"] == {
		"ok": True,
		"not_ok": [{"name": "forge sign-in", "status": "warn", "detail": "sign-in failed"}],
	}
	assert _git("status", "--porcelain", root=grove) == ""
	assert _git("status", "--porcelain", root=work_grove) == ""
	assert _git("symbolic-ref", "--short", "HEAD", root=grove) == "dev"


@pytest.mark.parametrize("missing", ["install_dependencies", "check"])
def test_a_missing_installation_result_leaves_a_rerunnable_work_grove(grove: Path, steps: list, monkeypatch, missing: str) -> None:
	arrival = plant_a_work_grove_py_module.install_what_arrived_py_module
	install = arrival.install_in_updated_grove

	def incomplete(*, root):
		report = install(root=root)
		del report[missing]
		return report

	with monkeypatch.context() as patch:
		patch.setattr(arrival, "install_in_updated_grove", incomplete)
		with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="half planted.*again finishes it"):
			plant_a_work_grove_py_module.plant("alpha", root=grove)
	assert plant_a_work_grove_py_module.plant("alpha", root=grove)["resumed"]


def test_plant_from_inside_a_work_grove_plants_beside_it(grove: Path, steps: list) -> None:
	plant_a_work_grove_py_module.plant("alpha", root=grove)
	planted = plant_a_work_grove_py_module.plant("beta", root=grove / ".worktrees/alpha" / _KEPT)

	assert planted["work_grove"] == str(grove.resolve() / ".worktrees/beta")
	assert planted["primary_grove_folder"] == str(grove.resolve())
	assert planted["artifacts"]["copied"] == 2


def test_a_rerun_finishes_a_half_plant_and_keeps_each_edit(
	grove: Path, steps: list, monkeypatch: pytest.MonkeyPatch
) -> None:
	with monkeypatch.context() as patch:
		_install_fails(patch)
		with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="half planted.*again finishes it"):
			plant_a_work_grove_py_module.plant("alpha", root=grove)

	work_grove = grove / ".worktrees/alpha"
	(work_grove / f"{_KEPT}/Artifacts/Note/Note.mdai").write_text("# Note\n\nEdited.\n", encoding="utf-8")
	card = f"{_DEEP}/Artifacts/Card/Card.mdai"
	(work_grove / card).unlink()
	_write(grove / card, text="newer private version")
	artifact_history_py_module.commit_paths([card], message="Update the card", root=grove)

	planted = plant_a_work_grove_py_module.plant("alpha", root=grove)
	assert planted["resumed"] is True
	assert planted["started_from"] == _git("rev-parse", "staging", root=grove)
	assert planted["artifacts"]["files"] == 1
	assert "Edited." in (work_grove / f"{_KEPT}/Artifacts/Note/Note.mdai").read_text(encoding="utf-8")
	assert (work_grove / card).read_text() == "# Card\n"


def test_a_grove_with_no_staging_branch_is_refused_before_anything_is_written(grove: Path, steps: list) -> None:
	_git("branch", "-m", "staging", "trunk", root=grove)
	with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="no `@Staging Branch`"):
		plant_a_work_grove_py_module.plant("alpha", root=grove)
	assert not (grove / ".worktrees").exists()
	assert _git("branch", "--list", "work/*", root=grove) == ""
	assert steps == []


def test_an_older_staging_entry_stops_before_opening_a_work_grove(test_grove: Path, steps: list) -> None:
	entry = test_grove / "py_entry.py"
	current = entry.read_bytes()
	entry.write_text("# old entry\n", encoding="utf-8")
	older = version_control_py_module.commit_paths([entry.name], message="Start with an older entry")
	version_control_branch_py_module.create_branch("staging", commit=older)
	entry.write_bytes(current)
	version_control_py_module.commit_paths([entry.name], message="Update dev alone")
	with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="staging.*py_entry.py") as stopped:
		plant_a_work_grove_py_module.plant("alpha", root=test_grove)
	assert str(test_grove) in str(stopped.value)
	assert not (test_grove / ".worktrees").exists()
	assert _git("branch", "--list", "work/*", root=test_grove) == ""
	assert steps == []


def test_what_is_in_the_way_is_refused(grove: Path, steps: list) -> None:
	with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="not a `@Work Grove` name"):
		plant_a_work_grove_py_module.plant("Not A Slug", root=grove)
	_git("branch", "work/taken", "staging", root=grove)
	with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="already exists"):
		plant_a_work_grove_py_module.plant("taken", root=grove)
	(grove / ".worktrees/busy").mkdir(parents=True)
	with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="in the way"):
		plant_a_work_grove_py_module.plant("busy", root=grove)
	assert steps == []


def test_a_trial_starts_from_the_folder_it_is_planted_in(grove: Path, steps: list) -> None:
	planted = plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)
	work_grove = grove.resolve() / ".worktrees/alpha"

	assert planted["work_grove_branch"] == "trial/alpha"
	assert planted["source"] == str(grove.resolve())
	assert planted["started_from"] == _git("rev-parse", "dev", root=grove)
	assert planted["resumed"] is False
	assert _git("symbolic-ref", "--short", "HEAD", root=work_grove) == "trial/alpha"
	assert (work_grove / f"{_FRESH}/Fresh.mdai").is_file()

	assert (work_grove / ".env").read_text(encoding="utf-8") == "SECRET=1\n"
	assert (work_grove / f"{_FRESH}/Artifacts/New/New.mdai").is_file()
	assert planted["artifacts"] == {"copied": 3, "files": 4, "left_behind": []}

	assert steps == [("install_what_arrived_py_script", work_grove)]
	assert _git("branch", "--list", "work/*", root=grove) == ""
	assert _git("status", "--porcelain", root=grove) == ""
	assert _git("status", "--porcelain", root=work_grove) == ""
	assert _git("symbolic-ref", "--short", "HEAD", root=grove) == "dev"


def test_a_trial_planted_in_a_work_grove_takes_what_that_work_grove_holds(grove: Path, steps: list) -> None:
	plant_a_work_grove_py_module.plant("alpha", root=grove)
	piece = grove / ".worktrees/alpha"
	_write(piece / f"{_KEPT}/Piece.mdai", text="# Piece\n")
	_git("add", "-A", root=piece)
	_git("commit", "-q", "-m", "piece work", root=piece)
	_write(piece / f"{_KEPT}/Loose.mdai", text="# Loose\n")
	_write(piece / f"{_KEPT}/Artifacts/Note/Note.mdai", text="# Note\n\nChanged by the piece of work.\n")
	_write(piece / ".env", text="SECRET=2\n")

	planted = plant_a_work_grove_py_module.plant("beta", trial=True, root=piece / _KEPT)
	trial = grove.resolve() / ".worktrees/beta"

	assert planted["work_grove"] == str(trial)
	assert planted["source"] == str(piece.resolve())
	assert planted["started_from"] == _git("rev-parse", "work/alpha", root=grove)
	assert (trial / f"{_KEPT}/Piece.mdai").is_file()
	assert not (trial / f"{_KEPT}/Loose.mdai").exists()
	assert not (trial / f"{_FRESH}/Fresh.mdai").exists()
	assert (trial / f"{_KEPT}/Artifacts/Note/Note.mdai").read_text(encoding="utf-8") == "# Note\n"
	assert (trial / ".env").read_text(encoding="utf-8") == "SECRET=2\n"
	assert planted["artifacts"]["left_behind"] == []


def test_the_work_grove_and_its_trial_keep_the_original_even_when_both_copies_change(grove: Path, steps: list) -> None:
	note = f"{_KEPT}/Artifacts/Note/Note.mdai"
	draft = f"{_KEPT}/Artifacts/Draft/Draft.mdai"
	first = artifact_history_py_module.snapshot(root=grove)
	_write(grove / note, text="primary draft")
	_write(grove / draft, text="never committed")
	work = Path(plant_a_work_grove_py_module.plant("alpha", root=grove)["work_grove"])
	assert (work / note).read_text() == "# Note\n"
	assert not (work / draft).exists()
	_write(work / note, text="local edit")
	artifact_history_py_module.commit_paths([note], message="Commit the primary edit", root=grove)
	trial = Path(plant_a_work_grove_py_module.plant("beta", trial=True, root=work)["work_grove"])
	for folder in (work, trial):
		snapshot = artifact_history_py_module.snapshot(root=folder)
		assert snapshot.commit == first.commit
		assert snapshot.read_text(note) == "# Note\n"
		assert snapshot.read_text(draft) is None
	assert (trial / note).read_text() == "# Note\n"
	assert (work / note).read_text() == "local edit"
	assert artifact_history_py_module.snapshot(root=grove).read_text(note) == "primary draft"


def test_a_refresh_respects_edits_on_both_sides_and_only_uses_committed_files(grove: Path, steps: list) -> None:
	work = Path(plant_a_work_grove_py_module.plant("alpha", root=grove)["work_grove"])
	note = f"{_KEPT}/Artifacts/Note/Note.mdai"
	card = f"{_DEEP}/Artifacts/Card/Card.mdai"
	new = f"{_KEPT}/Artifacts/New/New.mdai"
	gone = f"{_KEPT}/Artifacts/Note/Assets/inner.txt"
	local = f"{_KEPT}/Artifacts/Local/Local.mdai"
	_write(work / note, text="still editing")
	_write(work / local, text="local addition")
	_write(grove / note, text="updated")
	_write(grove / card, text="corrected")
	_write(grove / new, text="added")
	_write(grove / local, text="other addition")
	(grove / gone).unlink()
	head = artifact_history_py_module.commit_paths([note, card, new, gone, local], message="Update", root=grove)
	_write(grove / card, text="primary draft")

	refreshed = plant_a_work_grove_py_module.refresh_artifacts("alpha", root=work)

	assert refreshed == {"commit": head, "refreshed": sorted([card, new, gone]), "kept": sorted([note, local])}
	assert (work / note).read_text() == "still editing"
	assert (work / local).read_text() == "local addition"
	assert (work / card).read_text() == "corrected"
	assert (work / new).read_text() == "added"
	assert not (work / gone).exists()
	assert (grove / card).read_text() == "primary draft"
	assert artifact_history_py_module.snapshot(root=work).read_text(note) == "updated"
	with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="inside"):
		plant_a_work_grove_py_module.refresh_artifacts("alpha", root=grove)


def test_retrying_an_interrupted_refresh_finishes_only_the_untouched_copies(grove: Path, steps: list, monkeypatch) -> None:
	work = Path(plant_a_work_grove_py_module.plant("alpha", root=grove)["work_grove"])
	before = artifact_history_py_module.snapshot(root=work)
	added = f"{_KEPT}/Artifacts/Added/Added.mdai"
	gone = f"{_KEPT}/Artifacts/Note/Assets/inner.txt"
	note = f"{_KEPT}/Artifacts/Note/Note.mdai"
	card = f"{_DEEP}/Artifacts/Card/Card.mdai"
	_write(grove / added, text="added")
	(grove / gone).unlink()
	_write(grove / note, text="updated")
	_write(grove / card, text="corrected")
	head = artifact_history_py_module.commit_paths([added, gone, note, card], message="Refresh the notes", root=grove)
	write = plant_a_work_grove_py_module.py_lib_py_module.write_closed

	def interrupt(path, *, content):
		if path.name == "copy" and content == b"corrected":
			raise OSError("No space left")
		write(path, content=content)

	with monkeypatch.context() as patch:
		patch.setattr(plant_a_work_grove_py_module.py_lib_py_module, "write_closed", interrupt)
		with pytest.raises(OSError, match="No space left"):
			plant_a_work_grove_py_module.refresh_artifacts("alpha", root=work)
	assert artifact_history_py_module.snapshot(root=work) == before
	assert (work / added).read_text() == "added"
	assert not (work / gone).exists()
	assert (work / note).read_text() == "updated"
	assert (work / card).read_text() == "# Card\n"
	_write(work / note, text="edited between attempts")

	retried = plant_a_work_grove_py_module.refresh_artifacts("alpha", root=work)
	assert retried == {"commit": head, "refreshed": [card], "kept": [note]}
	assert (work / note).read_text() == "edited between attempts"
	assert (work / card).read_text() == "corrected"
	assert artifact_history_py_module.snapshot(root=work).commit == head


def test_a_failed_refresh_leaves_the_first_snapshot_in_place(grove: Path, steps: list, monkeypatch) -> None:
	work = Path(plant_a_work_grove_py_module.plant("alpha", root=grove)["work_grove"])
	before = artifact_history_py_module.snapshot(root=work)
	cache = artifact_history_py_module.snapshot_folder(root=work)
	note = f"{_KEPT}/Artifacts/Note/Note.mdai"
	card = f"{_DEEP}/Artifacts/Card/Card.mdai"
	_write(grove / note, text="updated")
	_write(grove / card, text="corrected")
	artifact_history_py_module.commit_paths([note, card], message="Update the notes", root=grove)
	rename = Path.rename

	def interrupt(path, target):
		if path.name == ".commit" and path.parent.name == "snapshot":
			_write(work / card, text="concurrent edit")
			with pytest.raises(RuntimeError):
				artifact_history_py_module.snapshot(root=work)
			raise OSError("interrupted the refresh")
		return rename(path, target)

	monkeypatch.setattr(Path, "rename", interrupt)
	with pytest.raises(OSError, match="interrupted"):
		plant_a_work_grove_py_module.refresh_artifacts("alpha", root=work)
	assert cache.is_dir()
	assert artifact_history_py_module.snapshot(root=work) == before
	assert (work / note).read_text() == "# Note\n"
	assert (work / card).read_text() == "concurrent edit"


def test_a_rerun_finishes_a_half_planted_trial_where_it_started(
	grove: Path, steps: list, monkeypatch: pytest.MonkeyPatch
) -> None:
	started = _git("rev-parse", "dev", root=grove)
	with monkeypatch.context() as patch:
		_install_fails(patch)
		with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="half planted.*alpha --trial again finishes it"):
			plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)

	_write(grove / f"{_KEPT}/Later.mdai", text="# Later\n")
	_git("add", f"{_KEPT}/Later.mdai", root=grove)
	_git("commit", "-q", "-m", "later direct work", root=grove)

	planted = plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)
	assert planted["resumed"] is True
	assert planted["started_from"] == started
	assert not (grove / f".worktrees/alpha/{_KEPT}/Later.mdai").exists()


def test_a_trial_needs_no_staging_branch(grove: Path, steps: list) -> None:
	_git("branch", "-m", "staging", "trunk", root=grove)

	planted = plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)

	assert planted["started_from"] == _git("rev-parse", "dev", root=grove)
	assert planted["dev_branch_ahead_of_staging_branch"] is None


def test_a_name_holds_one_kind_of_work_grove(grove: Path, steps: list) -> None:
	plant_a_work_grove_py_module.plant("alpha", root=grove)
	plant_a_work_grove_py_module.plant("beta", trial=True, root=grove)
	steps.clear()

	with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="another `@Version Control Branch` than trial/alpha"):
		plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)
	with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="another `@Version Control Branch` than work/beta"):
		plant_a_work_grove_py_module.plant("beta", root=grove)
	assert steps == []


def test_a_rerun_reports_what_the_first_run_left_behind(grove: Path, steps: list, monkeypatch) -> None:
	with monkeypatch.context() as patch:
		_install_fails(patch)
		with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="half planted"):
			plant_a_work_grove_py_module.plant("alpha", root=grove)
	# A later private commit adds nothing to the account of the first run.
	_write(grove / f"{_FRESH}/Artifacts/Later/Later.mdai", text="# Later\n")
	artifact_history_py_module.commit_paths([f"{_FRESH}/Artifacts/Later"], message="Add a later note", root=grove)

	planted = plant_a_work_grove_py_module.plant("alpha", root=grove)
	assert planted["resumed"] is True
	assert planted["artifacts"]["left_behind"] == [f"{_FRESH}/Artifacts/New"]


# Both the application and a package have a setting. Either the old pair
# or the new pair must go with the commit a reader sees.
@pytest.mark.parametrize("step", range(6))
def test_an_interrupt_at_any_step_of_publishing_keeps_the_first_snapshot(
	grove: Path, steps: list, monkeypatch, step: int
) -> None:
	house = "Artifacts/House Copy/House Copy.mdai"
	_write(grove / house, text="two")
	artifact_history_py_module.commit_paths([house], message="Print two copies", root=grove)
	work = Path(plant_a_work_grove_py_module.plant("alpha", root=grove)["work_grove"])
	before = artifact_history_py_module.snapshot(root=work)
	assert before.read_text(house) == (work / house).read_text() == "two"
	note = f"{_KEPT}/Artifacts/Note/Note.mdai"
	_write(grove / note, text="updated")
	_write(grove / house, text="three")
	head = artifact_history_py_module.commit_paths([house, note], message="Print three copies of the update", root=grove)
	publish = plant_a_work_grove_py_module._publish_refresh
	rename = Path.rename
	renames = []

	def interrupt_after(path, target):
		# Ctrl-C can land just after a rename, before the next line runs.
		moved = rename(path, target)
		renames.append(path)
		if len(renames) == step + 1:
			raise KeyboardInterrupt
		return moved

	def publishing(**kwargs):
		with monkeypatch.context() as patch:
			patch.setattr(Path, "rename", interrupt_after)
			publish(**kwargs)

	with monkeypatch.context() as patch:
		patch.setattr(plant_a_work_grove_py_module, "_publish_refresh", publishing)
		with pytest.raises(KeyboardInterrupt):
			plant_a_work_grove_py_module.refresh_artifacts("alpha", root=work)
	assert artifact_history_py_module.snapshot(root=work) == before
	assert (work / note).read_text() == "# Note\n"
	assert (work / house).read_text() == "two"

	retried = plant_a_work_grove_py_module.refresh_artifacts("alpha", root=work)
	assert retried["commit"] == head and retried["refreshed"] == [house, note]
	after = artifact_history_py_module.snapshot(root=work)
	assert after.commit == head
	assert after.read_text(note) == (work / note).read_text() == "updated"
	assert after.read_text(house) == (work / house).read_text() == "three"


def test_a_work_grove_without_a_snapshot_says_so_until_a_rerun_takes_one(grove: Path, steps: list) -> None:
	work = Path(plant_a_work_grove_py_module.plant("alpha", root=grove)["work_grove"])
	note = f"{_KEPT}/Artifacts/Note/Note.mdai"
	_write(work / note, text="edited here")
	# As a `@Work Grove` planted before it kept a snapshot.
	cache = artifact_history_py_module.snapshot_folder(root=work)
	for path in sorted(cache.rglob("*"), reverse=True):
		path.rmdir() if path.is_dir() else path.unlink()
	cache.rmdir()

	with pytest.raises(artifact_history_py_module.NoSnapshot, match="no `@Artifact` snapshot"):
		artifact_history_py_module.snapshot(root=work)
	with pytest.raises(plant_a_work_grove_py_module.PlantAWorkGroveError, match="no snapshot"):
		plant_a_work_grove_py_module.refresh_artifacts("alpha", root=work)

	_write(grove / note, text="committed since")
	head = artifact_history_py_module.commit_paths([note], message="Update the note", root=grove)
	plant_a_work_grove_py_module.plant("alpha", root=grove)
	assert artifact_history_py_module.snapshot(root=work).commit == head
	assert (work / note).read_text() == "edited here"


def test_a_copy_without_hard_links_still_leaves_an_existing_file_alone(grove: Path, steps: list, monkeypatch) -> None:
	def refuse(*args, **kwargs):
		raise PermissionError("hard links are not supported here")

	monkeypatch.setattr(plant_a_work_grove_py_module.os, "link", refuse)
	work = Path(plant_a_work_grove_py_module.plant("alpha", root=grove)["work_grove"])
	assert (work / ".env").read_text(encoding="utf-8") == "SECRET=1\n"
	assert (work / f"{_KEPT}/Artifacts/Note/Assets/inner.txt").read_text(encoding="utf-8") == "inner"

	source = grove / ".env"
	target = work / "elsewhere"
	_write(target, text="already here")
	assert plant_a_work_grove_py_module._copy_missing(source=source, target=target) is False
	assert target.read_text() == "already here"
