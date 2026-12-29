import json
import subprocess
from functools import partial
from pathlib import Path

import pytest

import py_bootstrap

import artifact_history_py_module
import bring_staging_in_py_module
import coding_agent_harness_py_module as harnesses
import concept_py_module
import grove_version_control_py_module
from mdai_file_py_module import MdaiFile
import orchard_py_module
import plant_a_work_grove_py_module
import prepare_an_agent_py_module
import prepare_an_agent_py_script
import py_lib_py_module
import start_a_session_py_module
import system_probe_py_module
import user_profile_py_module
import version_control_py_module
import version_control_repository_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# An agent arrives in a folder which other agents may still be changing.
# The opening belongs to whoever is working directly with the user.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_each_call_gets_a_file_of_its_own(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	payload = {"files": {"Hello": "# Hello\n"}}
	first = prepare_an_agent_py_module.write_bundle(payload, prefix="prepare-")
	second = prepare_an_agent_py_module.write_bundle({"new": True}, prefix="prepare-")
	assert first != second
	assert first.parent == tmp_path / ".cache"
	assert json.loads(first.read_text(encoding="utf-8")) == payload
	assert json.loads(second.read_text(encoding="utf-8")) == {"new": True}


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_match(test_grove: Path, monkeypatch, tmp_path) -> None:
	payload = _prepare(monkeypatch=monkeypatch, tmp_path=tmp_path, environ=_IN_HARNESS)
	# Only the running harness contributes instructions, even when several are supported.
	harness, *others = harnesses.supported_instances().values()
	parts = _parts_of(harness, payload=payload)
	assert list(parts) == [f"{harness.stem} - At Startup"]
	part = next(iter(parts.values()))
	assert part.startswith("## At Startup\n")
	assert part in harness.read_text(encoding="utf-8")
	assert harness.stem not in payload["files"]
	assert all(not _parts_of(other, payload=payload) for other in others)
	assert payload["files"]["User Profile Artifact"] == "notes"
	assert payload["files"]["Grove Version Control Digest"]
	assert payload["files"][_TENETS] and payload["files"][_CULTIVARS] and payload["files"][_ROUTERS]
	assert "warnings" not in payload


def test_an_agent_under_wsl_is_told_its_system_and_each_base(prepare) -> None:
	payload = prepare(
		environ=_IN_HARNESS,
		platform="linux",
		release={"ID": "ubuntu"},
		kernel="6.18.58.1-microsoft-standard-WSL2",
	)
	assert sorted(payload["operating_systems"]) == ["Ubuntu OS", "Unix OS", "WSL OS"]
	assert "WSL OS" not in payload["files"]
	assert "warnings" not in payload


def test_an_agent_on_ubuntu_alone_is_told_it_and_no_wsl(prepare) -> None:
	payload = prepare(
		environ=_IN_HARNESS,
		platform="linux",
		release={"ID": "ubuntu"},
	)
	assert payload["operating_systems"] == ["Ubuntu OS", "Unix OS"]
	assert "warnings" not in payload


def test_an_agent_on_windows_is_told_windows_with_no_warning(prepare) -> None:
	payload = prepare(environ=_IN_HARNESS)
	assert payload["operating_systems"] == ["Windows OS"]
	assert "warnings" not in payload


@pytest.mark.parametrize("release", [{"ID": "debian"}, {"ID": "fedora"}, {}])
def test_an_agent_on_linux_with_no_more_specific_match_is_told_unix(prepare, release) -> None:
	payload = prepare(
		environ=_IN_HARNESS,
		platform="linux",
		release=release,
	)
	assert payload["operating_systems"] == ["Unix OS"]
	assert "warnings" not in payload


def test_a_system_with_no_instance_is_a_warning(prepare) -> None:
	payload = prepare(
		environ=_IN_HARNESS,
		platform="unknown",
	)
	assert payload["operating_systems"] == []
	assert payload["warnings"] == ["no `@Operating System` `@Instance` matches this `@Machine`"]


def test_no_match(prepare) -> None:
	payload = prepare(environ={})
	assert all(not _parts_of(path, payload=payload) for path in harnesses.supported_instances().values())
	assert payload["files"]["Grove Version Control Digest"]
	assert payload["warnings"] == [prepare_an_agent_py_module.harness_detection.not_detected_warning()]


def test_no_profile(prepare) -> None:
	payload = prepare(
		environ=_IN_HARNESS,
		profile=None,
	)
	assert _parts_of(next(iter(harnesses.supported_instances().values())), payload=payload)
	assert "User Profile Artifact" not in payload["files"]
	assert any("`@User Profile Artifact`" in warning and "Autoload" in warning for warning in payload["warnings"])


def test_what_is_acted_on_is_written_before_the_files(prepare) -> None:
	payload = prepare(environ={})
	assert list(payload)[0] == "warnings"
	assert list(payload)[-1] == "files"


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

def test_an_agent_on_another_branch_knows_where_it_is(tmp_path, monkeypatch) -> None:
	root = _grove(tmp_path / "grove", monkeypatch=monkeypatch, first="master")
	payload, warnings = _folder()
	assert payload["orchard"] == {"place": "no_orchard", "path": None}
	assert payload["folder"] == {"kind": "primary_grove", "version_control_branch": "master", "path": str(root)}
	assert warnings == []


def test_a_heirloom_left_on_the_main_branch_is_named(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Orchard"
	orchard_py_module.groves_folder(orchard).mkdir(parents=True)
	_grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	_commit_orchard(orchard)
	payload, warnings = _folder()
	assert payload["orchard"] == {"place": "heirloom_grove", "path": str(orchard.resolve()), "name": orchard.name}
	assert payload["folder"]["kind"] == "primary_grove"
	assert payload["files"] == {}
	assert warnings == []


def test_the_heirloom_and_another_grove_read_the_same_machine_purpose(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Bakery Orchard"
	heirloom = _grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	sandbox = _grove(orchard_py_module.groves_folder(orchard) / "Sandbox", monkeypatch=monkeypatch, first="main")
	work = sandbox / ".worktrees" / "alpha"
	_run("worktree", "add", "-q", "-b", "work/alpha", str(work), "main", root=sandbox)
	promise_facet = "# Bakery Orchard\n\nThe bakery can try a new recipe without changing the menu.\n"
	purpose = "# Bakery Orchard Charter\n\n---\n\n## Framing\n\nWe test new recipes here.\n"
	(orchard / "Bakery Orchard.mdai").write_text(promise_facet, encoding="utf-8")
	(orchard / "Bakery Orchard Charter.mdai").write_text(purpose, encoding="utf-8")
	(orchard / "Other Charter.mdai").write_text("Another purpose", encoding="utf-8")
	_commit_orchard(orchard)
	charter = orchard_py_module.charter_path(orchard)
	charter.write_text("Bake for delivery.", encoding="utf-8")
	for root, place in ((sandbox, "inside_groves"), (work, "inside_groves"), (heirloom, "heirloom_grove")):
		monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
		payload, warnings = _folder()
		assert payload["orchard"]["place"] == place
		assert payload["orchard"]["name"] == "Bakery Orchard"
		assert payload["files"] == {"Bakery Orchard": promise_facet, "Bakery Orchard Charter": purpose}
		assert warnings == []
	version_control_py_module.commit_paths([charter.name], root=orchard, message="Deliver bread")
	assert _folder()[0]["files"]["Bakery Orchard Charter"] == "Bake for delivery."


def test_an_empty_orchard_charter_is_optional_and_an_unreadable_one_gives_a_warning(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Workshop"
	orchard_py_module.groves_folder(orchard).mkdir(parents=True)
	_grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	promise_facet = "# Workshop\n\nEach project has its own tools.\n"
	orchard_py_module.promise_facet_path(orchard).write_text(promise_facet, encoding="utf-8")
	charter = orchard_py_module.charter_path(orchard)
	_commit_orchard(orchard)
	payload, warnings = _folder()
	assert payload["files"] == {"Workshop": promise_facet}
	assert warnings == []
	charter.write_text("  \n", encoding="utf-8")
	version_control_py_module.commit_paths([charter.name], root=orchard, message="Leave the charter blank")
	payload, warnings = _folder()
	assert payload["files"] == {"Workshop": promise_facet}
	assert warnings == []

	charter.write_bytes(b"\xff")
	version_control_py_module.commit_paths([charter.name], root=orchard, message="A broken charter")
	payload, warnings = _folder()
	assert payload["files"] == {"Workshop": promise_facet}
	assert len(warnings) == 1
	assert str(charter) in warnings[0]


def test_the_named_charter_survives_a_missing_or_unreadable_promise_facet(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Workshop"
	orchard_py_module.groves_folder(orchard).mkdir(parents=True)
	_grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	orchard_py_module.charter_path(orchard).write_text("Try new tools here.", encoding="utf-8")
	_commit_orchard(orchard)
	payload, warnings = _folder()
	assert payload["files"] == {"Workshop Charter": "Try new tools here."}
	assert warnings == []
	promise_facet = orchard_py_module.promise_facet_path(orchard)
	promise_facet.write_bytes(b"\xff")
	version_control_py_module.commit_paths([promise_facet.name], root=orchard, message="Break the orchard file")
	payload, warnings = _folder()
	assert payload["files"] == {"Workshop Charter": "Try new tools here."}
	assert len(warnings) == 1
	assert str(promise_facet) in warnings[0]


def test_the_orchard_promise_facet_cannot_replace_another_bundled_file(tmp_path: Path) -> None:
	promise_facet = _write(tmp_path, rel="Workshop.mdai", text="Machine")
	files = {"Workshop": "Application"}
	warnings = []
	_commit_orchard(tmp_path)
	prepare_an_agent_py_module._bundle_named_file(
		promise_facet, source=prepare_an_agent_py_module.CommittedFiles(root=tmp_path), files=files, warnings=warnings
	)
	assert files == {"Workshop": "Application"}
	assert len(warnings) == 1
	assert str(promise_facet) in warnings[0]


def test_a_grove_inside_groves_is_named_on_the_dev_branch(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Orchard"
	orchard_py_module.heirloom_folder(orchard).mkdir(parents=True)
	root = _grove(orchard_py_module.groves_folder(orchard) / "Sandbox", monkeypatch=monkeypatch, first="main")
	_run("switch", "-q", "-c", "dev", root=root)
	payload, _ = _folder()
	assert payload["orchard"] == {"place": "inside_groves", "path": str(orchard.resolve()), "name": orchard.name}
	assert payload["folder"]["kind"] == "primary_grove"


def test_an_agent_on_dev_sees_only_its_own_folder(grove: Path) -> None:
	_run("worktree", "add", "-q", "-b", "trial/alpha", str(grove / ".worktrees" / "alpha"), "dev", root=grove)
	_run("worktree", "add", "-q", "-b", "work/beta", str(grove / ".worktrees" / "beta"), "staging", root=grove)
	payload, warnings = _folder()
	assert payload == {
		"files": {},
		"orchard": {"place": "no_orchard", "path": None},
		"folder": {"kind": "primary_grove", "dev_branch": "dev", "path": str(grove)},
	}
	assert warnings == []


def test_an_agent_in_a_work_grove_is_told_where_it_is(grove: Path, monkeypatch) -> None:
	work_grove = grove / ".worktrees" / "alpha"
	_run("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)
	head = _head(work_grove)
	payload, warnings = _folder()
	assert payload == {
		"files": {},
		"orchard": {"place": "no_orchard", "path": None},
		"folder": {
			"kind": "work_grove",
			"name": "alpha",
			"work_grove_branch": "work/alpha",
			"path": str(work_grove),
			"primary_grove_folder": str(grove.resolve()),
		},
	}
	assert warnings == []
	assert _head(work_grove) == head


def test_an_agent_in_a_trial_is_told_its_kind(grove: Path, monkeypatch) -> None:
	trial = grove / ".worktrees" / "alpha"
	_run("worktree", "add", "-q", "-b", "trial/alpha", str(trial), "dev", root=grove)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", trial)
	payload, warnings = _folder()
	assert payload["folder"] == {
		"kind": "trial_work_grove",
		"name": "alpha",
		"work_grove_branch": "trial/alpha",
		"path": str(trial),
		"primary_grove_folder": str(grove.resolve()),
	}
	assert warnings == []


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_the_profile_reaches_every_reader_only_when_committed(test_grove: Path) -> None:
	_keep_named_readings(test_grove)
	path = user_profile_py_module.profile_path()
	rel = path.relative_to(test_grove).as_posix()
	other = path.with_name("Other.mdai")
	moved = other.relative_to(test_grove).as_posix()

	def check(expected):
		report = prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})
		assert report["files"].get(path.stem) == expected
		assert any(f"`@{path.stem}`" in line for line in report.get("warnings", [])) == (expected is None)
		status, _ = user_profile_py_module.check_grove(root=test_grove, environ={})
		assert status == ("warn" if expected is None else "ok")

	check(None)
	text = "# User Profile Artifact\n\n---\n\n## User Profile\n\nDetailed answers.\n"
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text)
	check(None)
	artifact_history_py_module.commit_paths([rel], message="Set preferences")
	edited = text.replace("Detailed", "Short")
	path.write_text(edited)
	check(text)
	artifact_history_py_module.commit_paths([rel], message="Change preferences")
	check(edited)
	path.rename(other)
	check(edited)
	artifact_history_py_module.commit_paths([rel, moved], message="Move the profile")
	check(None)
	other.rename(path)
	artifact_history_py_module.commit_paths([rel, moved], message="Put the profile back")
	path.unlink()
	check(edited)
	artifact_history_py_module.commit_paths([rel], message="Remove the profile")
	check(None)


def test_preparation_follows_the_snapshot_even_after_a_trial_or_a_resume(test_grove: Path, monkeypatch) -> None:
	_keep_named_readings(test_grove)
	monkeypatch.setattr(
		plant_a_work_grove_py_module.install_what_arrived_py_module, "install_what_arrived",
		lambda *, root: {"ok": True, "install_dependencies": {}, "check": {}},
	)
	_run("branch", "staging", root=test_grove)
	profile = user_profile_py_module.profile_path()
	rel = profile.relative_to(test_grove).as_posix()
	original = "# User Profile Artifact\n\n---\n\n## User Profile\n\nShort answers.\n"
	updated = original.replace("Short", "Detailed")
	_write(test_grove, rel=rel, text=original)
	artifact_history_py_module.commit_paths([rel], message="Set preferences")
	profile.write_text(updated)
	work = Path(plant_a_work_grove_py_module.plant("alpha", root=test_grove)["work_grove"])
	_write(work, rel=rel, text=original.replace("Short", "Local"))
	artifact_history_py_module.commit_paths([rel], message="Change preferences")
	plant_a_work_grove_py_module.plant("alpha", root=test_grove)
	trial = Path(plant_a_work_grove_py_module.plant("beta", root=work, trial=True)["work_grove"])

	for folder, expected in ((test_grove, updated), (work, original), (trial, original)):
		monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", folder)
		report = prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})
		assert report["files"][profile.stem] == expected
	assert (work / rel).read_text() == original.replace("Short", "Local")


def test_a_profile_that_cannot_be_read_reports_a_failure_without_serving_the_draft(test_grove: Path) -> None:
	path = user_profile_py_module.profile_path()
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text("unfinished instructions")
	artifact_history_py_module.history_folder().mkdir()
	payload = prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})
	assert path.stem not in payload["files"]
	assert payload["files"][_TENETS] and payload["files"][_CULTIVARS] and payload["files"][_ROUTERS]
	assert any("`@Artifact History`" in line for line in payload["warnings"])
	assert any("`@User Profile Artifact`" in line for line in payload["warnings"])


def test_a_file_its_section_and_its_group_share_one_reading_of_each_history(test_grove: Path, monkeypatch) -> None:
	recipe = "Artifacts/Bakery Recipe/Bakery Recipe.mdai"
	guide = "Subconcepts/Cultivar/Instances/Bakery Guide/Bakery Guide.mdai"
	profile = user_profile_py_module.profile_path().relative_to(test_grove).as_posix()
	original = "# Bakery Recipe\n\nBread for two.\n\n---\n\n## Baking\n\nBake for an hour.\n"
	promise = "# Bakery Guide\n\nThe daily bake.\n"
	path = _write(test_grove, rel=recipe, text=original)
	_write(test_grove, rel=guide, text=promise)
	_write(test_grove, rel=profile, text="# User Profile Artifact\n")
	artifact_history_py_module.commit_paths([recipe, profile], message="Save the recipe and the profile")
	flags = '--name-glob "Bakery *" --read text'
	_set_readings(test_grove, lines=[
		"`@Bakery Recipe`", "`@Bakery Recipe - Baking`", "`@Bakery Guide`", f"`@System Probe` `{flags}`",
	])
	path.write_text("Draft", encoding="utf-8")
	scan = system_probe_py_module.scan_system_probe_records

	def scan_after_commit(**kwargs):
		path.write_text(original.replace("an hour", "half an hour"), encoding="utf-8")
		artifact_history_py_module.commit_paths([recipe], message="Bake for less time")
		return scan(**kwargs)

	with monkeypatch.context() as patch:
		patch.setattr(system_probe_py_module, "scan_system_probe_records", scan_after_commit)
		files = prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})["files"]
	assert "User Profile Artifact" not in files
	assert files["Bakery Guide"] == promise
	assert files["Bakery Recipe"] == original
	assert files["Bakery Recipe - Baking"].strip() == "## Baking\n\nBake for an hour."
	assert files[flags] == {"Bakery Recipe": original, "Bakery Guide": promise}
	later = prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})["files"]
	assert later["Bakery Recipe"] == later[flags]["Bakery Recipe"] == path.read_text(encoding="utf-8")
	assert "half an hour" in later["Bakery Recipe - Baking"]


def test_a_name_in_both_histories_is_ambiguous(test_grove: Path) -> None:
	path = "Artifacts/Bakery Menu/Bakery Menu.mdai"
	_write(test_grove, rel=path, text="# Bakery Menu\n\nToday's specials.\n")
	artifact_history_py_module.commit_paths([path], message="Choose the specials")
	_write(test_grove, rel="Subconcepts/Cultivar/Instances/Bakery Menu/Bakery Menu.mdai", text="# Bakery Menu\n\nBreakfast.\n")
	_set_readings(test_grove, lines=["`@Bakery Menu`", "`@Agent Standard`"])
	report = prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})
	assert "Bakery Menu" not in report["files"]
	assert report["files"]["Agent Standard"]
	assert any(path in line and "Instances/Bakery Menu/" in line for line in report["warnings"])


def test_the_bundle_reads_the_named_application_and_only_its_own_charter(test_grove: Path) -> None:
	def reading() -> dict:
		report = prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})
		assert "application" not in report
		group = report["files"][_GROVE]
		assert group.keys().isdisjoint(report["files"])
		return group

	name = "Corner Bakery"
	old = concept_py_module.grove_promise_facet().stem
	(test_grove / f"{old}.mdai").unlink()
	promise_facet = _write(test_grove, rel=f"{name}.mdai", text=f"# {name}\n\nBread for the whole street.\n")
	_write(test_grove, rel="README.md", text="Old promises.\n")
	before_commit = reading()
	assert old in before_commit and name not in before_commit
	version_control_py_module.commit_paths(
		[f"{old}.mdai", promise_facet.name], message="Name the bakery"
	)
	promise = {name: promise_facet.read_text(encoding="utf-8")}
	assert reading() == promise

	charter = _write(test_grove, rel=f"{name} Charter.mdai", text=f"# {name} Charter\n\n---\n\n## Dream\n\nBread.\n")
	assert reading() == promise
	version_control_py_module.commit_paths([charter.name], message="Set the bakery's purpose")
	assert reading() == {**promise, charter.stem: charter.read_text(encoding="utf-8")}


def test_each_agent_reads_the_last_commit_and_only_its_harness(test_grove: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	_keep_named_readings(test_grove)

	def opening(*args, **kwargs):
		pytest.fail("an agent preparing to work repeated a duty of the live opening")

	monkeypatch.setattr(bring_staging_in_py_module, "bring_staging_in", opening)
	monkeypatch.setattr(start_a_session_py_module, "_raised_problems", opening)
	standard = next(test_grove.rglob("Agent Standard.mdai"))
	original = standard.read_text(encoding="utf-8")
	monkeypatch.delenv("CLAUDE_CODE_CHILD_SESSION", raising=False)
	monkeypatch.delenv("_DISPATCH_AN_AGENT_DEPTH", raising=False)
	monkeypatch.setenv("CODEX_THREAD_ID", "live")
	first = _prepare_file(test_grove, capsys=capsys)
	edited = original + "\n---\n\n## Today's Work\n\nRead the new menu.\n"
	standard.write_text(edited, encoding="utf-8")
	# The harness can dispatch a reviewer without setting a Python dispatch depth.
	reviewer = _prepare_file(test_grove, capsys=capsys)
	version_control_py_module.commit_paths([standard.relative_to(test_grove).as_posix()], message="Read the menu")
	monkeypatch.setenv("_DISPATCH_AN_AGENT_DEPTH", "2")
	monkeypatch.delenv("CODEX_THREAD_ID")
	monkeypatch.setenv("CLAUDE_CODE_CHILD_SESSION", "nested")
	nested = _prepare_file(test_grove, capsys=capsys)
	monkeypatch.setenv("_DISPATCH_AN_AGENT_DEPTH", "1")
	scheduled = _prepare_file(test_grove, capsys=capsys)

	assert len({first, reviewer, nested, scheduled}) == 4
	for path in (first, reviewer, nested, scheduled):
		payload = json.loads(path.read_text(encoding="utf-8"))
		assert "bring_staging_in" not in payload
		assert "Start a Session Skill" not in payload["files"]
		assert payload["files"]["Prepare an Agent Skill"]
		assert payload["files"]["Agent Standard"] == (original if path in (first, reviewer) else edited)
		assert payload["folder"]["path"] == str(test_grove)
		harness = "Codex Harness" if path in (first, reviewer) else "Claude Code Harness"
		assert [key for key in payload["files"] if key.endswith(" - At Startup")] == [f"{harness} - At Startup"]


# An author commits the shop while another agent is starting. That agent
# finishes on the earlier commit. The next one gets the shop in one reading.
def test_a_single_commit_supplies_every_reading(test_grove: Path, monkeypatch) -> None:
	shop = "Subconcepts/Cultivar/Instances/Corner Bakery"
	promise_facet = _write(test_grove, rel=f"{shop}/Corner Bakery.mdai", text="# Corner Bakery\n\nFresh bread.\n")
	routes = "# Corner Bakery Router\n\n---\n\n## Orders\n\nOrder by noon.\n"
	router = _write(test_grove, rel=f"{shop}/Corner Bakery Router.mdai", text=routes)
	tenets = next(test_grove.rglob("AI Worldview Tenet.mdai")).parent / "Instances"
	tenet = _write(tenets, rel="Taste First/Taste First.mdai", text="# Taste First\n\nTry the bread before selling it.\n")
	scans = []
	scan = system_probe_py_module.scan_system_probe_records

	def count_scan(**kwargs):
		scans.append(kwargs)
		return scan(**kwargs)

	with py_lib_py_module.one_commit() as started:
		result = grove_version_control_py_module.commit_writeset_result(
			[promise_facet, router, tenet], message="Open the bakery"
		)
		assert result["committed"] == _head(test_grove)
		assert _head(test_grove, ref="HEAD^") == started.commit
		for path in (promise_facet, router, tenet):
			path.write_text("Draft\n")
		earlier = prepare_an_agent_py_module.prepare_an_agent()
		assert earlier["commit"] == started.commit
		assert "Corner Bakery" not in earlier["files"][_CULTIVARS]
		assert "Corner Bakery Router" not in earlier["files"][_ROUTERS]
		assert "Taste First" not in earlier["files"][_TENETS]

	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", count_scan)
	later = prepare_an_agent_py_module.prepare_an_agent()
	assert later["commit"] == result["committed"]
	assert later["files"][_CULTIVARS]["Corner Bakery"] == "Fresh bread."
	assert later["files"][_ROUTERS]["Corner Bakery Router"] == routes
	assert later["files"][_TENETS]["Taste First"] == "Try the bread before selling it."
	assert len(scans) == 1
	assert scans[0]["files"][f"{shop}/Corner Bakery Router.mdai"] == routes.encode()
	assert scans[0]["include_text"]


def test_the_autoload_list_can_request_another_group(test_grove: Path) -> None:
	flags = '--read text --name-glob "Shop Guide"'
	guide = "# Shop Guide\n\nFind us on the square.\n"
	_write(test_grove, rel="Subconcepts/Cultivar/Instances/Shop Guide/Shop Guide.mdai", text=guide)
	_set_readings(test_grove, lines=[f"`@System Probe` `{flags}`"])
	files = prepare_an_agent_py_module.prepare_an_agent()["files"]
	assert files[flags] == {"Shop Guide": guide}
	assert _GROVE not in files and concept_py_module.grove_promise_facet().stem not in files


def test_each_failed_reading_names_its_line_and_leaves_the_others_in_the_bundle(test_grove: Path, capsys) -> None:
	(test_grove / "Burnt Recipe.mdai").write_bytes(b"\xff")
	bad = {
		"`@Missing Recipe`": "Missing Recipe.mdai",
		"`@Burnt Recipe`": "decode",
		"`@Agent - Missing Heading`": "Missing Heading",
		"`@System Probe` --facet router --read text": "Invalid entry",
		"`@System Probe` `--facet router`": "Choose --read",
		"`@System Probe` `--facter router --read text`": "--facter",
		"`@System Probe` `--on-disk --read text`": "--on-disk",
		"`@System Probe` `--facet router --read title`": "title",
		"`@System Probe` `--name-glob NoSuchFile --read text`": "No files matched",
		"`@Agent`": "Repeated entry",
		f"`@System Probe` `{_ROUTERS}`": "Repeated entry",
	}
	_set_readings(test_grove, lines=[
		"`@Agent`", f"`@System Probe` `{_ROUTERS}`",
		*bad,
		"`@Agent Standard`", f"`@System Probe` `{_TENETS}`",
	])
	payload = json.loads(_prepare_file(test_grove, capsys=capsys).read_text(encoding="utf-8"))
	for key in ("Agent", _ROUTERS, "Agent Standard", _TENETS):
		assert payload["files"][key]
	assert not {"Missing Recipe", "Burnt Recipe"}.intersection(payload["files"])
	warnings = [warning for warning in payload["warnings"] if "## Autoload" in warning]
	for (line, problem), warning in zip(bad.items(), warnings, strict=True):
		assert line in warning and problem in warning


def test_a_list_with_no_successful_readings_still_reports_each_problem(test_grove: Path) -> None:
	_set_readings(test_grove, lines=["`@Missing Recipe`", "`@Missing Menu`"])
	report = prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})
	assert "Missing Recipe" in report["warnings"][0]
	assert "Missing Menu" in report["warnings"][1]
	assert report["files"]["Codex Harness - At Startup"]


def test_an_empty_list_leaves_the_harness_instructions_available(test_grove: Path) -> None:
	_set_readings(test_grove, lines=[])
	report = prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})
	assert "Autoload" in report["warnings"][0]
	assert report["files"]["Codex Harness - At Startup"]


def test_the_autoload_list_and_harness_section_come_from_the_same_commit(test_grove: Path) -> None:
	_keep_named_readings(test_grove)

	def files() -> dict:
		return prepare_an_agent_py_module.prepare_an_agent(environ={"CODEX_THREAD_ID": "live"})["files"]

	wrapper = next(test_grove.rglob("Prepare an Agent Py Script Wrapper.mdai"))
	harness = next(test_grove.rglob("Codex Harness.mdai"))
	before = files()
	section = "Codex Harness - At Startup"
	wrapper.write_text(wrapper.read_text().replace("`@Agent Standard`", "`@Agent Standard - Dispatch Brief`"))
	harness.write_text(harness.read_text().replace("## At Startup\n", "## At Startup\n\nRead the menu.\n"))
	assert files() == before
	version_control_py_module.commit_paths(
		[path.relative_to(test_grove).as_posix() for path in (wrapper, harness)], message="Change both instructions"
	)
	after = files()
	assert "Agent Standard" not in after
	assert after["Agent Standard - Dispatch Brief"].startswith("## Dispatch Brief")
	assert "Read the menu." in after[section] and after[section] != before[section]


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_IN_HARNESS = {"IN_THE_HARNESS": "1"}


_TENETS = '--facet promise_facet --concept-kind instance --parent-concept "AI Worldview Tenet" --read definition'
_CULTIVARS = "--facet promise_facet --concept-kind instance --parent-concept Cultivar --read definition"
_ROUTERS = "--facet router --read text"
_GROVE = "--facet promise_facet --facet charter --concept-kind instance --parent-concept Grove --read text"


# The groups share one scan per call. A test following a named file
# across commits can keep reading it without the groups.
def _keep_named_readings(root: Path) -> None:
	wrapper = next(root.rglob("Prepare an Agent Py Script Wrapper.mdai"))
	doc = MdaiFile.from_path(wrapper)
	readings = doc.get_mdai_heading("Autoload")
	lines = [line for line in readings.mdai_heading_body_text_lines if not line.strip().startswith("`@System Probe` ")]
	readings.set_mdai_heading_body(lines)
	doc.write()
	version_control_py_module.commit_paths([wrapper.relative_to(root).as_posix()], message="Read named files only")


@pytest.fixture(scope="module")
def named_readings(open_test_grove, tmp_path_factory) -> Path:
	with open_test_grove(tmp_path_factory.mktemp("readings")) as root:
		_keep_named_readings(root)
		return root


@pytest.fixture
def prepare(named_readings: Path, monkeypatch, tmp_path):
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", named_readings)
	return partial(_prepare, monkeypatch=monkeypatch, tmp_path=tmp_path)


def _set_readings(root: Path, *, lines: list[str]) -> None:
	wrapper = next(root.rglob("Prepare an Agent Py Script Wrapper.mdai"))
	doc = MdaiFile.from_path(wrapper)
	readings = doc.get_mdai_heading("Autoload")
	readings.set_mdai_heading_body(lines)
	doc.write()
	version_control_py_module.commit_paths(["."], message="Choose the readings")


def _commit_orchard(root: Path) -> None:
	version_control_repository_py_module.start_repository("main", root=root)
	_write(root, rel=".gitignore", text="Attributes/\nSubconcepts/\n")
	version_control_py_module.commit_paths(["."], message="Open the orchard", root=root)


def _prepare_file(root: Path, *, capsys) -> Path:
	assert prepare_an_agent_py_script.main([]) == 0
	return root / json.loads(capsys.readouterr().out)["bundle_path"]


def _prepare(*, monkeypatch, tmp_path, environ, profile="notes", platform="win32", release=None, kernel=""):
	folder = tmp_path / "profile"
	if not folder.exists():
		folder.mkdir()
		_run("init", "-q", root=folder)
	if profile is not None:
		path = user_profile_py_module.profile_path(root=folder)
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(profile, encoding="utf-8")
		artifact_history_py_module.commit_paths([path.relative_to(folder).as_posix()], message="Profile", root=folder)
	read = artifact_history_py_module.snapshot
	monkeypatch.setattr(artifact_history_py_module, "snapshot", lambda *, root=None, commit=None: read(root=folder, commit=commit))
	monkeypatch.setattr(prepare_an_agent_py_module, "_bundle_folder", lambda payload, *, warnings: None)
	monkeypatch.setattr(
		prepare_an_agent_py_module.harness_detection,
		"detected_instance",
		lambda environ: next(iter(harnesses.supported_instances().values())) if environ == _IN_HARNESS else None,
	)
	return prepare_an_agent_py_module.prepare_an_agent(environ=environ, platform=platform, release=release or {}, kernel=kernel)


def _parts_of(path: Path, *, payload: dict) -> dict[str, str]:
	return {name: text for name, text in payload["files"].items() if name.startswith(path.stem + " - ")}


def _run(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _run("rev-parse", ref, root=root).strip()


def _write(root: Path, *, rel: str, text: str) -> Path:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	return path


def _commit_all(root: Path, *, message: str) -> None:
	_run("add", "-A", root=root)
	_run("commit", "-q", "-m", message, root=root)


def _grove(root: Path, *, monkeypatch: pytest.MonkeyPatch, first: str) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root.mkdir(parents=True)
	_run("init", "-q", "-b", first, root=root)
	_write(root, rel="README.md", text="one\ntwo\nthree\n")
	_write(root, rel=".gitignore", text="Artifacts/\n.worktrees/\n")
	_commit_all(root, message="root")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	return root


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	root = _grove(tmp_path / "grove", monkeypatch=monkeypatch, first="main")
	_run("branch", "staging", root=root)
	_run("switch", "-q", "-c", "dev", root=root)
	return root


def _folder() -> tuple[dict, list[str]]:
	payload: dict = {"files": {}}
	warnings: list[str] = []
	prepare_an_agent_py_module._bundle_folder(payload, warnings=warnings)
	return payload, warnings
