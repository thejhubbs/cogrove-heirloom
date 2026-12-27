from collections.abc import Iterator
from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401

import artifact_history_py_module
import concept_py_module
import stub_artifacts_py_module
import system_probe_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A seed shop is one `@Cultivar`, Seed Shop, and `@The User` keeps three kinds
# of `@Artifact` in its `@Grove`.
#
# The Seed Catalog and the Planting Calendar are each one `@Artifact`, which
# `@The System` names: each `@Concept` carries a File Template whose Format block is
# named for it, Seed Catalog Artifact and Planting Calendar Artifact.
#
# A Seed Packet is one `@Artifact` of many, and `@The User` names each one, so the
# `@Mdai File Title` in its File Template is a placeholder.
#
# The shop's `@Grove` is checked out fresh, so it holds each template and no
# `@Artifact`. `@The User` has filled the Planting Calendar there and nothing
# else. `@Stub Artifacts` then runs in that checkout twice, and each test
# below reads what one of the two runs returned and left on disk.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The shop's three templates are in the checkout as Staging lists them, and
# both runs came back with what each wrote and kept.
def test_the_shop_is_staged_and_the_py_script_runs(checkout: Path, the_runs: tuple[dict, dict]) -> None:
	listed = [path for path in version_control_py_module.tracked_paths(root=checkout) if path.startswith(f"{_SHOP_ROOT}/")]
	assert sorted(path for path in listed if path) == sorted(f"{_SHOP_ROOT}/{path}" for path in _TEMPLATES)
	for result in the_runs:
		assert sorted(result) == ["kept", "written"]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# stub_artifacts
#
# `@Stub Artifacts` runs in the checkout...


# ...and the Seed Catalog, which no code names and the folder lacks, is
# written as a stub: its H1 and its separator.
def test_a_named_artifact_the_folder_lacks_is_stubbed(checkout: Path, the_runs: tuple[dict, dict]) -> None:
	first, _ = the_runs
	assert _record(_CATALOG) in first["written"]
	assert _record(_CATALOG) not in first["kept"]
	assert _text(checkout / _record(_CATALOG)) == "# Seed Catalog Artifact\n\n---\n"


def test_the_application_can_keep_a_setting_beside_its_own_files(test_grove: Path) -> None:
	name = concept_py_module.grove_promise_facet().stem
	title = f"{name} Artifact"
	template = test_grove / f"{name} File Template.mdai"
	_write(template, text=_template(name, mdai_file_title=title))
	head = version_control_py_module.commit_paths([template.name], message="Give this shop a setting")

	path = f"Artifacts/{title}/{title}.mdai"
	assert path in stub_artifacts_py_module.stub_artifacts()["written"]
	assert path in stub_artifacts_py_module.stub_artifacts()["kept"]
	assert version_control_py_module.current_commit() == head
	assert path not in version_control_py_module.listed_paths()
	assert artifact_history_py_module.snapshot().read_text(path) == f"# {title}\n\n---\n"
	_write(test_grove / path, text=f"# {title}\n\nOpen Sundays.\n")
	assert concept_py_module.Concept.parse(title).path == test_grove / path
	for on_disk in (False, True):
		records = system_probe_py_module.scan_system_probe_records(on_disk=on_disk)
		record = next(r for r in records if r["path"] == path)
		assert (record["concept"], record["concept_kind"], record["parent_concept"]) == (title, "artifact", name)
		assert record["cultivar"] is None and record["structural_error"] is None
		assert record["definition"] == ("Open Sundays." if on_disk else None)


def test_only_new_stubs_enter_the_private_history(checkout: Path, the_runs: tuple[dict, dict]) -> None:
	view = artifact_history_py_module.snapshot(root=checkout)
	assert view.commit is not None
	assert sorted(the_runs[0]["written"]) == view.paths()
	assert view.read_text(_record(_CATALOG)) == "# Seed Catalog Artifact\n\n---\n"
	assert view.read_bytes(_record(_CALENDAR)) is None


#     ...And the Planting Calendar, which `@The User` filled, is listed as
#        kept and says what it said before.
def test_a_filled_artifact_is_kept_as_it_is(checkout: Path, the_runs: tuple[dict, dict]) -> None:
	first, _ = the_runs
	assert _record(_CALENDAR) in first["kept"]
	assert _record(_CALENDAR) not in first["written"]
	assert _text(checkout / _record(_CALENDAR)) == _FILLED_CALENDAR


#     ...And the Seed Packet gets no `@Artifact`, since `@The User` names each
#        one and `@The System` cannot name one ahead of them.
def test_a_template_with_a_placeholder_as_its_mdai_file_title_names_no_artifact(checkout: Path, the_runs: tuple[dict, dict]) -> None:
	first, _ = the_runs
	packets = f"{_SHOP_ROOT}/{_CONCEPTS}/{_PACKET}/"
	assert not [path for path in first["written"] + first["kept"] if path.startswith(packets)]
	assert not (checkout / packets / "Artifacts").exists()


# `@Stub Artifacts` runs in the checkout a second time...


# ...and writes nothing, since the stub the first run wrote is one that
# exists, and is kept as the filled one is.
def test_a_second_run_writes_nothing(checkout: Path, the_runs: tuple[dict, dict]) -> None:
	_, second = the_runs
	assert second["written"] == []
	assert _record(_CATALOG) in second["kept"]
	assert _record(_CALENDAR) in second["kept"]
	assert _text(checkout / _record(_CALENDAR)) == _FILLED_CALENDAR


# named_artifacts
#
# Both runs are done, and the checkout is asked what `@The System` names...


# ...and it names the Seed Catalog and the Planting Calendar, whether stubbed
# or filled, and no Seed Packet.
def test_each_named_artifact_is_listed_whether_or_not_the_folder_holds_it(
	checkout: Path, the_runs: tuple[dict, dict]
) -> None:
	first, _ = the_runs
	named = stub_artifacts_py_module.named_artifacts()
	assert named == sorted(first["written"] + first["kept"])
	assert _record(_CATALOG) in named and _record(_CALENDAR) in named
	assert not [path for path in named if f"/{_PACKET}/" in path]


def test_a_template_names_an_artifact_only_when_committed(test_grove: Path) -> None:
	rel = f"{_SHOP_ROOT}/{_CONCEPTS}/{_PACKET}/{_PACKET} File Template.mdai"
	path = test_grove / rel
	_write(path, text=_template(_PACKET, mdai_file_title="[ The packet's name ]"))
	version_control_py_module.commit_paths([rel], message="Let the owner name each packet")
	_write(path, text=_template(_PACKET, mdai_file_title="Seed Packet Artifact"))
	assert _record(_PACKET) not in stub_artifacts_py_module.stub_artifacts()["written"]
	version_control_py_module.commit_paths([rel], message="Keep one packet")
	assert _record(_PACKET) in stub_artifacts_py_module.stub_artifacts()["written"]


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None. The one internal of `@Stub Artifacts Py Module` reads the `@Mdai File Title`
# in a template, and each case of it above is shown through `stub_artifacts`.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None. `@Stub Artifacts Py Module` makes room for no other `@Concept`.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_SHOP_ROOT = "Subconcepts/Cultivar/Instances/Seed Shop"
_CONCEPTS = "Attributes/Codex/Instances/Seed Shop Codex/Subconcepts/Concept/Instances"
_CATALOG = "Seed Catalog"
_CALENDAR = "Planting Calendar"
_PACKET = "Seed Packet"


# A File Template as its `@Concept` carries it, with the H1 its Format block
# gives the `@Artifact`.
def _template(concept: str, *, mdai_file_title: str) -> str:
	return (
		f"# {concept} File Template\n\n---\n\n## Instructions\n\n---\n\n## Format\n\n"
		f"```mdai\n# {mdai_file_title}\n\n---\n\n## Entries\n```\n"
	)


# Each file of the shop that git tracks, by its path under the shop's root,
# with what it says.
_TEMPLATES: dict[str, str] = {
	f"{_CONCEPTS}/{_CATALOG}/{_CATALOG} File Template.mdai": _template(_CATALOG, mdai_file_title="Seed Catalog Artifact"),
	f"{_CONCEPTS}/{_CALENDAR}/{_CALENDAR} File Template.mdai": _template(_CALENDAR, mdai_file_title="Planting Calendar Artifact"),
	f"{_CONCEPTS}/{_PACKET}/{_PACKET} File Template.mdai": _template(_PACKET, mdai_file_title="[ The packet's name ]"),
}

# The Planting Calendar as `@The User` filled it.
_FILLED_CALENDAR = "# Planting Calendar Artifact\n\n---\n\n## Entries\n\n### March\n\nSow the peas.\n"


# Where the one `@Artifact` of a `@Concept` goes, by its path from the `@Grove` `@Folder - Root`.
def _record(concept: str) -> str:
	return f"{_SHOP_ROOT}/{_CONCEPTS}/{concept}/Artifacts/{concept} Artifact/{concept} Artifact.mdai"


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes(text.encode("utf-8"))


# What a file says, byte for byte.
def _text(path: Path) -> str:
	return path.read_bytes().decode("utf-8")


# The shop's `@Grove` checked out fresh: one copy of the `@Grove` with the three
# templates committed, and the Planting Calendar filled, which git ignores.
@pytest.fixture(scope="module")
def checkout(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("checkout")) as grove:
		for path, text in _TEMPLATES.items():
			_write(grove / _SHOP_ROOT / path, text=text)
		version_control_py_module.commit_paths(["."], message="The shop opens", root=grove)
		_write(grove / _record(_CALENDAR), text=_FILLED_CALENDAR)
		yield grove


# What `@Stub Artifacts` returned each of the two times it ran in the checkout.
@pytest.fixture(scope="module")
def the_runs(checkout: Path) -> tuple[dict, dict]:
	return stub_artifacts_py_module.stub_artifacts(), stub_artifacts_py_module.stub_artifacts()
