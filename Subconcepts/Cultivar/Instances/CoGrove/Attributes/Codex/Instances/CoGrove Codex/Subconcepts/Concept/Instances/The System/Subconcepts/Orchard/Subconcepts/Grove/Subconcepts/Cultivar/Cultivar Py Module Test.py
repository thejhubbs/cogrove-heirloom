from collections.abc import Iterator
from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401

import cultivar_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A shop makes and sells Fancy Gadgets. The shop is one `@Cultivar`, Gadget
# Shop, and it sits in the `@Cultivar - Ecosystem` of a copy of the
# `@Grove`, beside each `@Cultivar` the `@Grove` already holds. The Fancy
# Gadget is a `@Concept` of the shop, filed inside its Codex.
#
# Each test below asks the `@Cultivar - Ecosystem` for a `@Cultivar` by a
# name.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The shop is in the copy's `@Cultivar - Ecosystem`, with the Fancy Gadget inside it.
def test_the_shop_is_staged(ecosystem: Path) -> None:
	assert (ecosystem / "Gadget Shop/Gadget Shop.mdai").is_file()
	assert (ecosystem / _FANCY_GADGET).is_file()


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_only_a_package_at_the_application_root_owns_a_file(ecosystem: Path) -> None:
	shop = ecosystem / "Gadget Shop"
	nested = shop / "Subconcepts/Cultivar/Instances/Example"
	nested.mkdir(parents=True)
	assert cultivar_py_module.find_cultivar_root(nested) == shop
	assert cultivar_py_module.find_cultivar_root(shop) == shop
	assert cultivar_py_module.find_cultivar_root(ecosystem) is None
	assert cultivar_py_module.find_cultivar_root(ecosystem.parent / "Elsewhere") is None


# resolve_cultivar
#
# We ask the `@Cultivar - Ecosystem` for a `@Cultivar` by its name...


# ...and get the shop's folder.
def test_a_cultivar_is_found_by_its_name(ecosystem: Path) -> None:
	assert cultivar_py_module.resolve_cultivar("Gadget Shop") == ecosystem / "Gadget Shop"


#     ...And the name may be given as it stands in a file, with the at sign
#        in front.
def test_a_name_given_as_a_concept_reference_finds_the_cultivar(ecosystem: Path) -> None:
	assert cultivar_py_module.resolve_cultivar("@Gadget Shop") == ecosystem / "Gadget Shop"


#     ...And a space or a line break copied along with the name is dropped.
def test_space_around_a_name_is_dropped(ecosystem: Path) -> None:
	assert cultivar_py_module.resolve_cultivar(" Gadget Shop\n") == ecosystem / "Gadget Shop"


# ...But the `@Cultivar - Ecosystem` holds no `@Cultivar` of that name.


#     ...Because we left the h off Shop.
def test_a_name_no_cultivar_has_is_refused(ecosystem: Path) -> None:
	with pytest.raises(RuntimeError, match="unknown `@Cultivar` 'Gadget Sop'"):
		cultivar_py_module.resolve_cultivar("Gadget Sop")


#     ...Because it is the Fancy Gadget, a `@Concept` inside the shop.
def test_a_concept_inside_a_cultivar_is_no_cultivar(ecosystem: Path) -> None:
	with pytest.raises(RuntimeError, match="unknown `@Cultivar` 'Fancy Gadget'"):
		cultivar_py_module.resolve_cultivar("Fancy Gadget")


#     ...Because it is a path to a folder inside the shop, and a `@Cultivar` is
#        a folder of the `@Cultivar - Ecosystem` itself.
def test_a_path_into_a_cultivar_is_no_cultivar(ecosystem: Path) -> None:
	assert (ecosystem / "Gadget Shop/Attributes").is_dir()
	with pytest.raises(RuntimeError, match="unknown `@Cultivar`"):
		cultivar_py_module.resolve_cultivar("Gadget Shop/Attributes")


#     ...Because it is blank, a lone at sign or a dot, each of which is the
#        folder of the `@Cultivar - Ecosystem` when read as a path, or two dots, which is the
#        folder above it.
@pytest.mark.parametrize("name", ["", "@", ".", ".."])
def test_a_name_that_is_blank_or_a_dot_is_no_cultivar(ecosystem: Path, name: str) -> None:
	with pytest.raises(RuntimeError, match="unknown `@Cultivar`"):
		cultivar_py_module.resolve_cultivar(name)


# The other exports of `@Cultivar Py Module` hold no test yet.


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None. `@Cultivar Py Module` holds no internal.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None for `resolve_cultivar`: it makes room for no other `@Concept`.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# The `@Promise Facet` of the Fancy Gadget, by its path under the `@Cultivar - Ecosystem`.
_FANCY_GADGET = (
	"Gadget Shop/Attributes/Codex/Instances/Gadget Shop Codex"
	"/Subconcepts/Concept/Instances/Fancy Gadget/Fancy Gadget.mdai"
)

# Each file of the shop, by its path under the `@Cultivar - Ecosystem`, with what it says.
_SHOP: dict[str, str] = {
	"Gadget Shop/Gadget Shop.mdai": "# Gadget Shop\n",
	_FANCY_GADGET: "# Fancy Gadget\n",
}


# The `@Cultivar - Ecosystem` of one copy of the `@Grove`, with the shop written into it.
# No test changes the copy, so each one reads the same graph.
@pytest.fixture(scope="module")
def ecosystem(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("ecosystem")) as grove:
		for path, text in _SHOP.items():
			(grove / "Subconcepts/Cultivar/Instances" / path).parent.mkdir(parents=True, exist_ok=True)
			(grove / "Subconcepts/Cultivar/Instances" / path).write_text(text, encoding="utf-8")
		yield grove / "Subconcepts/Cultivar/Instances"
