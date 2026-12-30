import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401

import artifact_history_py_module
import heading_hook_py_module
import install_what_arrived_py_module
import machineai_py_module
import operating_system_py_module
import operating_system_py_script
import py_lib_py_module
import version_control_py_module
from concept_py_module import Concept
from mdai_file_py_module import MdaiFile
from operating_system_py_module import SystemRecord


def _record(name: str, *, detection: tuple[str, ...] = (), parent: str | None = None) -> SystemRecord:
	tests = MdaiFile.from_text(f"# {name}\n\n---\n\n## Detection\n\n" + "\n".join(detection) + "\n")
	return SystemRecord(
		name=name,
		detection=tests.key_block("Detection"),
		parent=parent,
		text=f"# {name}\n",
	)


FAMILY = _record("Family")
DISTRO = _record("Distro", parent="Family")
INSIDE = _record("Inside", detection=("env INSIDE_NAME",), parent="Distro")
VERSION = _record("Version", detection=("platform linux", "env VERSION_MARK"), parent="Distro")
OTHER = _record("Other", detection=("platform win32",))
NAMED = _record("Named", detection=("release ID=named",), parent="Family")
HOSTED = _record("Hosted", detection=("kernel hosted-by",), parent="Distro")
RECORDS = [DISTRO, FAMILY, HOSTED, INSIDE, NAMED, OTHER, VERSION]


def _names(
	environ: dict[str, str],
	*,
	platform: str,
	release: dict[str, str] | None = None,
	kernel: str = "",
) -> tuple[list[str], list[str]]:
	carried, warnings = operating_system_py_module.resolve_systems(
		RECORDS, environ=environ, platform=platform, release=release or {}, kernel=kernel
	)
	return [record.name for record in carried], warnings


def test_a_match_carries_each_parent_above_it() -> None:
	assert _names({"INSIDE_NAME": "x"}, platform="linux") == (["Inside", "Distro", "Family"], [])


def test_an_instance_with_no_parent_is_carried_alone() -> None:
	assert _names({}, platform="win32") == (["Other"], [])


def test_two_matches_share_their_parent_once() -> None:
	names, warnings = _names({"INSIDE_NAME": "x", "VERSION_MARK": "1"}, platform="linux")
	assert names == ["Inside", "Distro", "Family", "Version"]
	assert warnings == []


def test_every_test_of_an_instance_must_hold() -> None:
	assert _names({"VERSION_MARK": "1"}, platform="darwin") == ([], [operating_system_py_module.NO_SYSTEM_DETECTED])


def test_a_blank_variable_is_not_set() -> None:
	assert _names({"INSIDE_NAME": " "}, platform="linux") == ([], [operating_system_py_module.NO_SYSTEM_DETECTED])


def test_a_release_test_holds_when_the_file_gives_the_key_that_value() -> None:
	assert _names({}, platform="linux", release={"ID": "named"}) == (["Named", "Family"], [])


def test_a_release_test_fails_on_another_value_and_on_a_missing_key() -> None:
	assert _names({}, platform="linux", release={"ID": "else"}) == ([], [operating_system_py_module.NO_SYSTEM_DETECTED])
	assert _names({}, platform="linux", release={"NAME": "named"}) == ([], [operating_system_py_module.NO_SYSTEM_DETECTED])


def test_a_kernel_test_holds_when_the_release_contains_the_text_in_any_case() -> None:
	assert _names({}, platform="linux", kernel="6.1.0-Hosted-By-x") == (
		["Hosted", "Distro", "Family"],
		[],
	)


def test_a_kernel_test_fails_on_another_kernel_and_on_none() -> None:
	assert _names({}, platform="linux", kernel="6.1.0-generic") == ([], [operating_system_py_module.NO_SYSTEM_DETECTED])
	assert _names({}, platform="linux") == ([], [operating_system_py_module.NO_SYSTEM_DETECTED])


def test_the_kernel_release_is_what_the_platform_gives(monkeypatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "platform_release", lambda: "6.1.0-hosted-by-x")
	assert operating_system_py_module.kernel_release() == "6.1.0-hosted-by-x"


def test_a_system_with_no_release_file_has_no_field(monkeypatch) -> None:
	def missing() -> dict[str, str]:
		raise OSError("no release file")

	monkeypatch.setattr(operating_system_py_module, "freedesktop_os_release", missing)
	assert operating_system_py_module.release_fields() == {}


def test_an_instance_with_no_test_never_matches_by_itself() -> None:
	carried, warnings = operating_system_py_module.resolve_systems(
		[FAMILY, DISTRO], environ={}, platform="linux", release={}, kernel=""
	)
	assert carried == []
	assert warnings == [operating_system_py_module.NO_SYSTEM_DETECTED]


def test_an_unknown_test_is_a_warning_and_no_match() -> None:
	odd = _record("Odd", detection=("arch arm64",))
	carried, warnings = operating_system_py_module.resolve_systems(
		[odd, OTHER], environ={}, platform="win32", release={}, kernel=""
	)
	assert [record.name for record in carried] == ["Other"]
	assert warnings == ["Odd: unknown detection test 'arch arm64'"]


def test_a_release_test_that_names_no_value_is_unknown() -> None:
	bare = _record("Bare", detection=("release named",))
	carried, warnings = operating_system_py_module.resolve_systems(
		[bare, OTHER], environ={}, platform="win32", release={"named": ""}, kernel=""
	)
	assert [record.name for record in carried] == ["Other"]
	assert warnings == ["Bare: unknown detection test 'release named'"]


def test_a_kernel_test_that_names_no_text_is_unknown() -> None:
	bare = _record("Bare", detection=("kernel",))
	carried, warnings = operating_system_py_module.resolve_systems(
		[bare, OTHER], environ={}, platform="win32", release={}, kernel="anything"
	)
	assert [record.name for record in carried] == ["Other"]
	assert warnings == ["Bare: unknown detection test 'kernel'"]


# Harbor OS is filed as an `@Instance`, Pier OS as its `@Variant`, and Dock OS as a
# `@Variant` of Pier OS.
def test_an_instance_takes_the_one_it_is_a_variant_of_as_its_parent(harbor: Path) -> None:
	parents = {record.name: record.parent for record in operating_system_py_module.system_records()}
	assert {name: parents[name] for name in _HARBOR} == {
		"Harbor OS": None,
		"Pier OS": "Harbor OS",
		"Dock OS": "Pier OS",
	}


def test_detection_follows_the_commit(test_grove: Path, monkeypatch) -> None:
	_on(monkeypatch, platform="linux", kernel="generic", release={"ID": "ubuntu"})
	promise_facet = Concept.parse(value="Ubuntu OS").to_file_path()
	promise_facet.write_text(promise_facet.read_text().replace("release ID=ubuntu", "release ID=another"))
	assert operating_system_py_module.this_system() == "Ubuntu OS"
	version_control_py_module.commit_paths(
		[promise_facet.relative_to(test_grove).as_posix()], message="Change Ubuntu detection"
	)
	assert operating_system_py_module.this_system() == "Unix OS"


def test_the_filed_instances_resolve_under_wsl_on_ubuntu_alone_and_on_windows() -> None:
	records = operating_system_py_module.system_records()
	ubuntu = {"ID": "ubuntu"}
	# A job cron starts under WSL holds none of the variables of a WSL session.
	under_wsl, warnings = operating_system_py_module.resolve_systems(
		records,
		environ={},
		platform="linux",
		release=ubuntu,
		kernel="6.18.58.1-microsoft-standard-WSL2",
	)
	assert [record.name for record in under_wsl] == ["Ubuntu OS", "Unix OS", "WSL OS"]
	assert warnings == []
	alone, warnings = operating_system_py_module.resolve_systems(
		records, environ={}, platform="linux", release=ubuntu, kernel="6.8.0-45-generic"
	)
	assert [record.name for record in alone] == ["Ubuntu OS", "Unix OS"]
	assert warnings == []
	on_windows, warnings = operating_system_py_module.resolve_systems(
		records, environ={}, platform="win32", release={}, kernel="11"
	)
	assert [record.name for record in on_windows] == ["Windows OS"]
	assert warnings == []


def _on(monkeypatch, *, platform: str, kernel: str, release: dict[str, str]) -> None:
	monkeypatch.setattr(sys, "platform", platform)
	monkeypatch.setattr(operating_system_py_module, "kernel_release", lambda: kernel)
	monkeypatch.setattr(operating_system_py_module, "release_fields", lambda: release)


# The same detection records serve installation and each feature.
def test_linux_cannot_select_a_family_with_no_matching_record(monkeypatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "system_records", lambda: [_record("Unix OS")])
	_on(monkeypatch, platform="linux", kernel="6.8.0-generic", release={"ID": "debian"})
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="matches this"):
		operating_system_py_module.this_system()


# Each distribution carries its family. The most specific match answers.
@pytest.mark.parametrize(
	("platform", "kernel", "release", "system"),
	[
		("linux", "6.18.58.1-microsoft-standard-WSL2", {"ID": "ubuntu"}, "WSL OS"),
		("linux", "6.8.0-52-generic", {"ID": "ubuntu"}, "Ubuntu OS"),
		("linux", "6.8.0-generic", {"ID": "debian"}, "Unix OS"),
		("linux", "6.12.9-arch1-1", {"ID": "arch"}, "Unix OS"),
		("darwin", "25.1.0", {}, "Mac OS"),
		("win32", "11", {}, "Windows OS"),
	],
)
def test_a_process_is_on_the_most_specific_system_that_matches(
	monkeypatch, platform: str, kernel: str, release: dict[str, str], system: str
) -> None:
	_on(monkeypatch, platform=platform, kernel=kernel, release=release)
	assert operating_system_py_module.this_system() == system


@pytest.mark.parametrize(("platform", "kernel", "release", "expected"), [
	("linux", "microsoft-standard-WSL2", {"ID": "ubuntu"}, ["WSL OS", "Ubuntu OS", "Unix OS"]),
	("win32", "11", {}, ["Windows OS"]),
])
def test_detection_needs_no_machine_requirements(
	monkeypatch, capsys, platform: str, kernel: str, release: dict, expected: list[str],
) -> None:
	def unexpected(*args, **kwargs):
		pytest.fail("Detection opened Artifact History")

	monkeypatch.setattr(artifact_history_py_module, "snapshot", unexpected)
	monkeypatch.setattr(artifact_history_py_module, "save_changes", unexpected)
	_on(monkeypatch, platform=platform, kernel=kernel, release=release)
	assert operating_system_py_script.main(["--detect"]) == 0
	assert json.loads(capsys.readouterr().out) == {"detected": expected}


@pytest.mark.parametrize(("platform", "release", "reason"), [
	("unknown", {}, operating_system_py_module.NO_SYSTEM_DETECTED),
	("darwin", {"ID": "ubuntu"}, "Mac OS, Ubuntu OS"),
])
def test_detection_explains_why_it_cannot_choose_one_system(monkeypatch, capsys, platform, release, reason) -> None:
	_on(monkeypatch, platform=platform, kernel="", release=release)
	assert operating_system_py_script.main(["--detect"]) == 1
	reply = json.loads(capsys.readouterr().out)
	assert list(reply) == ["error"]
	assert reason in reply["error"]
	assert "templates" not in reply["error"]


def test_the_way_of_this_system_is_given_and_a_gap_is_named(monkeypatch) -> None:
	_on(monkeypatch, platform="darwin", kernel="25.1.0", release={})
	assert operating_system_py_module.way_here({"Mac OS": "kettle"}, job="boil water") == "kettle"
	for ways in ({"Mac OS": None, "Ubuntu OS": "kettle"}, {"Ubuntu OS": "kettle"}):
		with pytest.raises(operating_system_py_module.OperatingSystemError, match="`@Mac OS` has no way to boil water"):
			operating_system_py_module.way_here(ways, job="boil water")


# Windows can be identified even if a feature mistakenly gives it a way.
def test_a_filed_system_outside_the_family_cannot_run_a_feature(monkeypatch) -> None:
	_on(monkeypatch, platform="win32", kernel="11", release={})
	assert operating_system_py_module.this_system() == "Windows OS"
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="Windows OS"):
		operating_system_py_module.way_here({"Windows OS": "kettle"}, job="boil water")


def test_an_unknown_platform_never_gets_a_unix_feature(monkeypatch) -> None:
	_on(monkeypatch, platform="unknown", kernel="", release={})
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="matches this"):
		operating_system_py_module.way_here({"Unix OS": "kettle"}, job="boil water")


def test_two_siblings_cannot_choose_a_way_by_file_order(monkeypatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "system_records", lambda: RECORDS)
	_on(monkeypatch, platform="linux", kernel="", release={})
	monkeypatch.setenv("INSIDE_NAME", "kitchen")
	monkeypatch.setenv("VERSION_MARK", "1")
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="Inside, Version"):
		operating_system_py_module.this_system()


def test_a_feature_on_wsl_uses_the_most_specific_way(monkeypatch) -> None:
	_on(monkeypatch, platform="linux", kernel="Microsoft", release={"ID": "ubuntu"})
	ways = {"Unix OS": "pan", "Ubuntu OS": "pot", "WSL OS": "kettle"}
	assert operating_system_py_module.way_here(ways, job="boil water") == "kettle"


def test_a_variant_never_borrows_a_way_the_feature_gave_only_to_its_parent(monkeypatch) -> None:
	_on(monkeypatch, platform="linux", kernel="Microsoft", release={"ID": "ubuntu"})
	ways = {"Ubuntu OS": "kettle", "WSL OS": None}
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="WSL OS"):
		operating_system_py_module.way_here(ways, job="boil water")


def test_the_declaration_admits_the_whole_family_and_only_that_family(harbor: Path, monkeypatch) -> None:
	_declare(harbor, support="Support extends to the family of `@Harbor OS`.")
	ways = {name: name for name in [*_HARBOR, "Ubuntu OS"]}
	for system in ways:
		monkeypatch.setattr(operating_system_py_module, "this_system", lambda name=system: name)
		if system in _HARBOR:
			assert operating_system_py_module.way_here(ways, job="boil water") == system
		else:
			with pytest.raises(operating_system_py_module.OperatingSystemError, match="Ubuntu OS"):
				operating_system_py_module.way_here(ways, job="boil water")


@pytest.mark.parametrize(
	"support",
	[
		"",
		"The whole family.",
		"`@Unix OS` and `@Windows OS`",
		"`@Ubuntu OS`",
		"`@Missing OS`",
	],
)
def test_an_invalid_declaration_cannot_authorize_a_job(test_grove: Path, monkeypatch, support: str) -> None:
	_declare(test_grove, support=support)
	_on(monkeypatch, platform="darwin", kernel="", release={})
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="Operating System - Support"):
		operating_system_py_module.way_here({"Mac OS": "kettle"}, job="boil water")


# A new `@Operating System`, or a new feature, leaves no gap unsaid.
def test_the_ways_of_each_feature_name_every_operating_system() -> None:
	systems = {record.name for record in operating_system_py_module.system_records()}
	features = sorted(Concept.parse(value="Operating System").collector("Subconcepts").glob("*/* Py Module.py"))
	assert features
	for feature in features:
		module = importlib.import_module(feature.stem.lower().replace(" ", "_"))
		assert set(module._WAYS) == systems, feature.stem
		assert module._WAYS["Windows OS"] is None, feature.stem


# Exercise the routes already in use. A new way can start working without changing these cases.
@pytest.mark.parametrize(
	("system", "features"),
	[
		("Unix OS", ("link", "timer")),
		("Ubuntu OS", ("link", "timer", "service", "notification")),
		("WSL OS", ("link", "timer", "service", "notification")),
		("Mac OS", ("link", "timer", "service", "notification")),
	],
)
def test_each_working_route_still_reaches_its_feature(monkeypatch, system: str, features: tuple[str, ...]) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: system)
	for feature in features:
		module = importlib.import_module(f"operating_system_{feature}_py_module")
		way = operating_system_py_module.way_here(module._WAYS, job=f"run {feature}")
		assert callable(way)


def _declare(root: Path, *, support: str) -> None:
	path = Concept.parse(value="Operating System").to_file_path()
	path.write_text(f"# Operating System\n\n---\n\n## Support\n\n{support}\n", encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="Declare the supported family", root=root)


# Where each `@Operating System` of the harbor is filed, from the `@Collector` of `@Instance`.
_HARBOR = {
	"Harbor OS": "Harbor OS",
	"Pier OS": "Harbor OS/Variants/Pier OS",
	"Dock OS": "Harbor OS/Variants/Pier OS/Variants/Dock OS",
}


# The harbor, filed in a copy of the `@Grove` that lasts for one test, and committed there.
@pytest.fixture
def harbor(test_grove: Path) -> Path:
	instances = Concept.parse(value="Operating System").collector("Instances")
	for name, folder in _HARBOR.items():
		promise_facet = instances / folder / f"{name}.mdai"
		promise_facet.parent.mkdir(parents=True)
		promise_facet.write_text(f"# {name}\n\n---\n", encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="File the harbor", root=test_grove)
	return test_grove


# ---------------------------------------------------------------------------
# Machine requirements
# ---------------------------------------------------------------------------

def _artifact(name: str) -> Path:
	title = f"{name} Artifact"
	return Concept.parse(value=name).to_folder_path() / "Artifacts" / title / f"{title}.mdai"


@pytest.mark.parametrize(("platform", "release", "kernel", "expected"), [
	("linux", {"ID": "ubuntu"}, "generic", ["Ubuntu OS", "Unix OS"]),
	("linux", {"ID": "ubuntu"}, "microsoft-standard-WSL2", ["WSL OS", "Ubuntu OS", "Unix OS"]),
	("darwin", {}, "Darwin", ["Mac OS", "Unix OS"]),
])
def test_each_local_system_is_filed_once_and_only_a_mac_needs_the_notifier(
	test_grove: Path, monkeypatch, platform: str, release: dict, kernel: str, expected: list[str],
) -> None:
	_on(monkeypatch, platform=platform, kernel=kernel, release=release)
	result = operating_system_py_module.file_artifacts()
	assert result["detected"] == expected
	assert len(result["written"]) == 4
	times = {}
	for name in ("Mac OS", "Unix OS", "Ubuntu OS", "WSL OS"):
		path = _artifact(name)
		assert path.is_relative_to(test_grove)
		assert bool(MdaiFile.from_path(path).mdai_body_sections) == (name in expected)
		times[path] = path.stat().st_mtime_ns
	commands = {item.name for item in machineai_py_module.declared_commands(test_grove)}
	assert ("terminal-notifier" in commands) == ("Mac OS" in expected)
	assert operating_system_py_module.file_artifacts()["written"] == []
	assert all(path.stat().st_mtime_ns == modified for path, modified in times.items())
	assert not version_control_py_module.uncommitted_paths(root=test_grove)


def test_first_install_files_the_committed_template(test_grove: Path, monkeypatch) -> None:
	_on(monkeypatch, platform="darwin", kernel="Darwin", release={})
	path = _artifact("Mac OS")
	template = path.parents[2] / "Mac OS File Template.mdai"
	template.write_text(template.read_text().replace("terminal-notifier", "new-notifier"))
	relative = path.relative_to(test_grove).as_posix()
	operating_system_py_module.install()
	assert "terminal-notifier" in artifact_history_py_module.snapshot().read_text(relative)
	version_control_py_module.commit_paths([template.relative_to(test_grove).as_posix()], message="Change the notifier")
	operating_system_py_module.install()
	assert "new-notifier" in artifact_history_py_module.snapshot().read_text(relative)


def test_arrival_refreshes_an_old_mac_template_before_reading_the_declarations(test_grove: Path, monkeypatch) -> None:
	_on(monkeypatch, platform="darwin", kernel="Darwin", release={})
	operating_system_py_module.file_artifacts()
	path = _artifact("Mac OS")
	expected = path.read_text()
	path.write_text(expected.replace(
		"## Introduces `@MachineAI` Dependencies\n\n`@MachineAI - Provides a Heading Hook - Introduces MachineAI Dependencies`",
		"## Depends On\n\n`@Dependency - Provides a Heading Hook - Depends On`",
	))
	relative = path.relative_to(test_grove).as_posix()
	artifact_history_py_module.commit_paths([relative], message="Start with the earlier notifier declaration")
	assert "terminal-notifier" not in {item.name for item in machineai_py_module.declared_commands(test_grove)}

	def before(section):
		assert section["concept"] == "Operating System"
		return operating_system_py_module

	# The database and host may both need packages this copy still lacks.
	monkeypatch.setattr(heading_hook_py_module, "consumer_module", before)
	(step,) = install_what_arrived_py_module.install_concepts(phase="before")
	assert step["state"] == "done" and step["written"] == [relative]
	assert artifact_history_py_module.snapshot().read_text(relative) == expected
	assert "terminal-notifier" in {item.name for item in machineai_py_module.declared_commands(test_grove)}
	assert not (test_grove / ".venv").exists()
	(repeat,) = install_what_arrived_py_module.install_concepts(phase="before")
	assert repeat["state"] == "not_needed"


def test_arrival_waits_for_the_author_then_commits_the_new_requirements(test_grove: Path, monkeypatch) -> None:
	_on(monkeypatch, platform="darwin", kernel="Darwin", release={})
	operating_system_py_module.file_artifacts()
	path = _artifact("Mac OS")
	relative = path.relative_to(test_grove).as_posix()
	path.write_text("# Mac OS Artifact\n\n---\n\n## An Edit\n")
	template = path.parents[2] / "Mac OS File Template.mdai"
	template.write_text(template.read_text().replace("terminal-notifier", "new-notifier"))
	assert operating_system_py_module.install()[0]["state"] == "not_needed"
	version_control_py_module.commit_paths([template.relative_to(test_grove).as_posix()], message="Change the notifier")
	with pytest.raises(RuntimeError, match="Mac OS Artifact"):
		operating_system_py_module.install()
	assert "An Edit" in path.read_text()
	assert "terminal-notifier" in artifact_history_py_module.snapshot().read_text(relative)
	artifact_history_py_module.commit_paths([relative], message="Finish the edit")
	(step,) = operating_system_py_module.install()
	assert step["state"] == "done" and step["written"] == [relative]
	assert "new-notifier" in path.read_text()
	assert "new-notifier" in artifact_history_py_module.snapshot().read_text(relative)
	assert operating_system_py_module.install()[0]["state"] == "not_needed"
	assert "new-notifier" in {item.name for item in machineai_py_module.declared_commands(test_grove)}


def test_changing_machines_in_a_work_grove_replaces_only_the_copies(test_grove: Path, monkeypatch) -> None:
	_on(monkeypatch, platform="darwin", kernel="Darwin", release={})
	operating_system_py_module.file_artifacts()
	view = artifact_history_py_module.snapshot()
	copies = artifact_history_py_module.snapshot_folder()
	for rel in view.paths():
		(copies / rel).parent.mkdir(parents=True, exist_ok=True)
		(copies / rel).write_bytes(view.read_bytes(rel))
	(copies / ".commit").write_text(view.commit)
	monkeypatch.setattr(py_lib_py_module, "is_work_grove", lambda **kwargs: True)
	monkeypatch.setattr(artifact_history_py_module, "commit_paths", lambda *args, **kwargs: pytest.fail("opened history"))
	_on(monkeypatch, platform="linux", kernel="generic", release={"ID": "ubuntu"})
	assert operating_system_py_module.file_artifacts()["detected"] == ["Ubuntu OS", "Unix OS"]
	path = _artifact("Mac OS")
	relative = path.relative_to(test_grove).as_posix()
	assert not MdaiFile.from_path(path).mdai_body_sections
	assert operating_system_py_module.file_artifacts()["written"] == []
	assert artifact_history_py_module.snapshot().read_bytes(relative) == view.read_bytes(relative)
	path.write_bytes(b"unfinished")
	with pytest.raises(RuntimeError, match="Mac OS Artifact"):
		operating_system_py_module.file_artifacts()
	assert path.read_bytes() == b"unfinished"


def test_bootstrap_files_the_system_before_any_packages_are_installed(test_grove: Path) -> None:
	assert not (test_grove / ".venv").exists()
	source = py_lib_py_module.CommittedFiles()
	launcher = source.read_text(test_grove / "pycli_launcher.py")
	for name in ("pycli_launcher.py", "py_entry.py", "py_bootstrap.py"):
		(test_grove / name).unlink()
	command = [sys.executable, "-I", "-S", "-c", launcher, "--from-clone", source.commit, "operating_system_py_script"]
	detection = subprocess.run([*command, "--detect"], cwd=test_grove, capture_output=True, text=True, check=True)
	assert not artifact_history_py_module.history_folder().exists()
	first, second = [
		json.loads(subprocess.run(command, cwd=test_grove, capture_output=True, text=True, check=True).stdout)
		for _ in range(2)
	]
	assert first["written"] and second["written"] == []
	assert json.loads(detection.stdout) == {"detected": first["detected"]}
	assert first["detected"] == second["detected"]
	view = artifact_history_py_module.snapshot()
	assert sorted(first["written"]) == view.paths()
	for rel in first["written"]:
		assert view.read_bytes(rel) == (test_grove / rel).read_bytes()
