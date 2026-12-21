from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401

import grovehost_site_py_module
import operating_system_py_module
import orchard_directory_web_builder_site_py_module
import orchard_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Noor keeps an `@Orchard` on their `@Machine - Local`: the `@Heirloom`, and two `@Grove`s
# planted from it, Bakery and Reading List. The `@Web Builder Site` of the `@Heirloom` is
# `@Orchard Directory Web Builder Site`, and its one page asks the route for each
# `@Grove` each time Noor opens it. The route runs as the `@GroveHost Program` of the
# `@Heirloom`, which sees the `@Heirloom` alone, so it reads each `@Grove` from what
# `@Sync a GroveHost Machine Entry Point` last listed there.
#
# Each test starts once a sync has run, and asks the route as the page does. The
# `@Orchard` is plain folders under a temporary one, and the route is given the
# `@Heirloom`, since the tests may run in any `@Grove`.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# Noor opens the address of the `@Heirloom`, and the page lists each `@Grove` with a
# link to its own.
def test_the_directory_lists_each_grove_with_its_address(orchard: Path) -> None:
	_sync(orchard, address="localhost")
	assert orchard_directory_web_builder_site_py_module.get_groves({}, root=orchard_py_module.heirloom_folder(orchard)) == {
		"groves": [
			{"name": "Heirloom Grove", "address": "http://localhost"},
			{"name": "Bakery", "address": "http://bakery.localhost"},
			{"name": "Reading List", "address": "http://reading-list.localhost"},
		]
	}


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# get_groves


# Noor develops the `@Heirloom` too. The page can label the first link Directory
# even with Bakery between the two copies and no local paths in the response.
def test_the_serving_copy_precedes_its_namesake_in_the_directory(orchard: Path) -> None:
	heirloom = orchard_py_module.heirloom_folder(orchard)
	_plant(orchard_py_module.groves_folder(orchard) / heirloom.name)
	_sync(orchard, address="localhost")
	assert orchard_directory_web_builder_site_py_module.get_groves({}, root=heirloom)["groves"] == [
		{"name": "Heirloom Grove", "address": "http://localhost"},
		{"name": "Bakery", "address": "http://bakery.localhost"},
		{"name": "Heirloom Grove", "address": "http://heirloom-grove.localhost"},
		{"name": "Reading List", "address": "http://reading-list.localhost"},
	]


# Noor rents a `@Remote Machine` for the same `@Orchard`, and each link is the
# address that `@Remote Machine` serves its `@Grove` under.
def test_each_address_is_the_one_this_machine_serves(orchard: Path) -> None:
	_sync(orchard, address="noors-orchard.example")
	listed = orchard_directory_web_builder_site_py_module.get_groves({}, root=orchard_py_module.heirloom_folder(orchard))
	assert [grove["address"] for grove in listed["groves"]] == [
		"https://noors-orchard.example",
		"https://bakery.noors-orchard.example",
		"https://reading-list.noors-orchard.example",
	]


# Noor creates a `@Grove` this morning, and it is listed once the sync that
# serves it has run, which `@Create a Grove` runs.
def test_a_grove_created_today_is_listed_once_the_sync_serves_it(orchard: Path) -> None:
	_sync(orchard, address="localhost")
	_plant(orchard_py_module.groves_folder(orchard) / "Seed Swap")
	seed_swap = {"name": "Seed Swap", "address": "http://seed-swap.localhost"}
	assert seed_swap not in orchard_directory_web_builder_site_py_module.get_groves({}, root=orchard_py_module.heirloom_folder(orchard))["groves"]
	_sync(orchard, address="localhost")
	assert seed_swap in orchard_directory_web_builder_site_py_module.get_groves({}, root=orchard_py_module.heirloom_folder(orchard))["groves"]


# The list holds the address of each `@Grove` alone, and the route passes on a
# name and a link, which is all the page shows.
def test_the_route_passes_on_a_name_and_an_address_alone(orchard: Path) -> None:
	_sync(orchard, address="localhost")
	listed = orchard_directory_web_builder_site_py_module.get_groves({}, root=orchard_py_module.heirloom_folder(orchard))
	assert list(listed) == ["groves"]
	assert all(sorted(grove) == ["address", "name"] for grove in listed["groves"])


# ...But a `@Grove` cloned by a raw `git clone` has a name that makes no hostname, and it is
# listed with no address to link to.
def test_a_grove_whose_name_makes_no_hostname_has_no_address(orchard: Path) -> None:
	_plant(orchard_py_module.groves_folder(orchard) / "Café")
	_sync(orchard, address="localhost")
	listed = orchard_directory_web_builder_site_py_module.get_groves({}, root=orchard_py_module.heirloom_folder(orchard))
	assert {"name": "Café", "address": None} in listed["groves"]


# ...But no sync has run in this `@Orchard`, or the route is asked in Bakery,
# where no sync lists anything. The refusal names the sync.
def test_a_grove_with_no_list_is_refused(orchard: Path) -> None:
	_sync(orchard, address="localhost")
	with pytest.raises(ValueError, match="holds no list of the `@Grove`s of its `@Orchard`") as refused:
		orchard_directory_web_builder_site_py_module.get_groves({}, root=orchard_py_module.groves_folder(orchard) / "Bakery")
	assert "Sync a GroveHost Machine Entry Point" in str(refused.value)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None: `@Orchard Directory Web Builder Site Py Module` holds no internal.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None: the route holds no branch of the code for another `@Concept`.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# Noor's `@Machine - Local` runs Ubuntu, whatever the tests themselves run on, so each
# address is asked for with no port.
@pytest.fixture(autouse=True)
def on_ubuntu(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")


# The folder of a `@Grove`, with the two root files that make it one.
def _plant(grove: Path) -> None:
	grove.mkdir(parents=True)
	for marker in orchard_py_module.GROVE_MARKERS:
		(grove / marker).write_text("", encoding="utf-8")


# What `@Sync a GroveHost Machine Entry Point` lists in the `@Heirloom` of the
# `@Orchard` served at `address`.
def _sync(orchard: Path, *, address: str) -> None:
	grovehost_site_py_module.write_grovehost_site_list(
		orchard=orchard, groves=grovehost_site_py_module.grovehost_sites(orchard=orchard, address=address)
	)


@pytest.fixture
def orchard(tmp_path: Path, stage_orchard) -> Path:
	return stage_orchard(tmp_path / "Orchard", ("Bakery", "Reading List"))
