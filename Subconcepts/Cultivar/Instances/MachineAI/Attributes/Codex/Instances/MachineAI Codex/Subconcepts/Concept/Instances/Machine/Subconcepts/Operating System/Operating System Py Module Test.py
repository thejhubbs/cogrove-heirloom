import importlib
import sys
from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401

import operating_system_py_module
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


# WSL runs Ubuntu, so both match there, and the more specific one is the answer. A
# Linux nothing names goes by the family.
@pytest.mark.parametrize(
	("platform", "kernel", "release", "system"),
	[
		("linux", "6.18.58.1-microsoft-standard-WSL2", {"ID": "ubuntu"}, "WSL OS"),
		("linux", "6.8.0-52-generic", {"ID": "ubuntu"}, "Ubuntu OS"),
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


def test_the_way_of_this_system_is_given_and_a_gap_is_named(monkeypatch) -> None:
	_on(monkeypatch, platform="darwin", kernel="25.1.0", release={})
	assert operating_system_py_module.way_here({"Mac OS": "kettle"}, job="boil water") == "kettle"
	for ways in ({"Mac OS": None, "Ubuntu OS": "kettle"}, {"Ubuntu OS": "kettle"}):
		with pytest.raises(operating_system_py_module.OperatingSystemError, match="`@Mac OS` has no way to boil water"):
			operating_system_py_module.way_here(ways, job="boil water")


# A new `@Operating System`, or a new job, leaves no gap unsaid.
def test_the_ways_of_each_job_name_every_operating_system() -> None:
	systems = {record.name for record in operating_system_py_module.system_records()}
	jobs = sorted(Concept.parse(value="Operating System").collector("Subconcepts").glob("*/* Py Module.py"))
	assert jobs
	for job in jobs:
		module = importlib.import_module(job.stem.lower().replace(" ", "_"))
		assert set(module._WAYS) == systems, job.stem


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
		spec = instances / folder / f"{name}.mdai"
		spec.parent.mkdir(parents=True)
		spec.write_text(f"# {name}\n\n---\n", encoding="utf-8")
	version_control_py_module.run_git("add", "-A", root=test_grove)
	version_control_py_module.run_git("commit", "-q", "-m", "File the harbor", root=test_grove)
	return test_grove
