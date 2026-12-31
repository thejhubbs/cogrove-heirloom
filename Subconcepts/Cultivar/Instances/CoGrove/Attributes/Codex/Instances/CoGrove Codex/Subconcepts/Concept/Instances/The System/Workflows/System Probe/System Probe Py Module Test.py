import inspect
import json
from collections.abc import Iterator
from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401

import concept_py_module
import artifact_history_py_module
from mdai_file_py_module import MdaiFile
import system_probe_py_module
import system_probe_py_script
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A shop makes and sells Fancy Gadgets, and relies on a Backroom Widget to
# keep things moving. The shop is one `@Cultivar`, Gadget Shop, and the tests
# below read what the probe makes of it.
#
# Fancy Gadget is what the shop sells. A `@Ts Module` shows it on the shop's
# storefront, and a `@Workflow`, Build a Fancy Gadget, holds the instructions.
#
# Backroom Widget keeps track of inventory, in a `@Py Module`.
#
# Customer Complaints sits at the shop's root, incorrectly, since nobody
# knew where else to put it.
#
# The shop also hangs files at the `@Grove` `@Folder - Root`, outside every
# `@Cultivar`. Fancy Gadget claims the sign. Nobody claims the umbrella.
#
# The shop holds more than these three, and has misfiled more than the one.
# Each further file is told at the test that reads it. Staging, at the foot
# of this file, lists them all and writes the shop into a copy of the `@Grove`.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# We can probe the `@Grove`.
def test_the_grove_probes() -> None:
	assert system_probe_py_module.probe_system()["system_probe_records"]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# probe_system
#
# We probe the shop...


# ...and get both counts, the filters echoed back, and each `@System Probe - Record`.
def test_a_probe_returns_its_counts_filters_and_system_probe_records(shop_system_probe_records: list[dict]) -> None:
	assert system_probe_py_module.probe_system(system_probe_records=shop_system_probe_records) == {
		"scanned_count": len(shop_system_probe_records),
		"filtered_count": len(shop_system_probe_records),
		"filters": {
			"facet": None,
			"concept_kind": None,
			"parent_concept": None,
			"name_glob": None,
			"cultivar": None,
			"filetype": None,
		},
		"system_probe_records": shop_system_probe_records,
	}


# ...Searching by `@Cultivar`, among every `@Cultivar` the `@Grove` holds, which keeps each file at the `@Grove` `@Folder - Root` the shop claims.
def test_a_cultivar_keeps_its_own_system_probe_records(
	grove_system_probe_records: list[dict],
	shop_system_probe_records: list[dict],
	root_files: dict[str, dict],
) -> None:
	payload = system_probe_py_module.probe_system(cultivar=["Gadget Shop"], system_probe_records=grove_system_probe_records)
	sign = root_files["Gadget Shop Sign.md"]
	expected = sorted([*shop_system_probe_records, sign], key=lambda system_probe_record: system_probe_record["path"])
	assert payload["system_probe_records"] == expected
	assert payload["scanned_count"] == len(grove_system_probe_records)
	assert payload["filtered_count"] == len(expected)
	assert payload["filters"]["cultivar"] == ["Gadget Shop"]


#     ...And by several: the shop, and Py from the `@Grove`.
def test_several_cultivars_keep_the_system_probe_records_of_each(grove_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(cultivar=["Gadget Shop", "Py"], system_probe_records=grove_system_probe_records)
	assert {system_probe_record["cultivar"] for system_probe_record in payload["system_probe_records"]} == {"Gadget Shop", "Py"}


#     ...But the name is no `@Cultivar`.
def test_an_unknown_cultivar_is_refused(shop_system_probe_records: list[dict]) -> None:
	with pytest.raises(RuntimeError, match="No Such Cultivar"):
		system_probe_py_module.probe_system(cultivar=["No Such Cultivar"], system_probe_records=shop_system_probe_records)


# ...Searching by `@Facet`.
def test_the_promise_facet_filter_keeps_the_files_named_for_their_concepts(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(facet=["promise_facet"], system_probe_records=shop_system_probe_records)
	expected = [
		record for record in shop_system_probe_records
		if record["concept"] and Path(record["path"]).name == f"{record['concept']}.mdai"
	]
	assert expected
	assert payload["system_probe_records"] == expected


def test_a_facet_keeps_the_files_playing_that_role(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(facet=["py_module"], system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == ["Backroom Widget Py Module.py"]


#     ...And by a `@Facet` above it, which keeps an `@Executable Module` in either language.
def test_an_ancestor_facet_keeps_every_facet_beneath_it(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(facet=["executable_module"], system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == ["Backroom Widget Py Module.py", "Fancy Gadget Ts Module.ts"]


#     ...And a misfiled file is no `@Facet`, so none keeps it.
def test_an_unclassified_file_matches_no_facet(shop_system_probe_records: list[dict]) -> None:
	every_facet = list(system_probe_py_module.facet_choices())
	payload = system_probe_py_module.probe_system(facet=every_facet, system_probe_records=shop_system_probe_records)
	assert "Customer Complaints.mdai" not in _file_names(payload)
	assert payload["system_probe_records"] == [
		system_probe_record for system_probe_record in shop_system_probe_records if system_probe_record["facet"]
	]


#     ...But the slug is no `@Facet`.
def test_an_unknown_facet_is_refused(shop_system_probe_records: list[dict]) -> None:
	with pytest.raises(ValueError, match="no_such_facet"):
		system_probe_py_module.probe_system(facet=["no_such_facet"], system_probe_records=shop_system_probe_records)


# ...Searching by `@Concept Kind`.
def test_a_concept_kind_keeps_the_concepts_of_that_kind(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(concept_kind=["workflow"], system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == ["Build a Fancy Gadget.mdai"]


#     ...But the slug is no `@Concept Kind`.
def test_an_unknown_concept_kind_is_refused(shop_system_probe_records: list[dict]) -> None:
	with pytest.raises(ValueError, match="no_such_kind"):
		system_probe_py_module.probe_system(concept_kind=["no_such_kind"], system_probe_records=shop_system_probe_records)


# ...Searching by parent `@Concept`.
def test_a_parent_concept_keeps_its_children(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(parent_concept="Fancy Gadget", system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == ["Build a Fancy Gadget.mdai", "Deluxe Gadget.mdai", "First Sale.mdai"]


#     ...But they spell it as a slug.
def test_a_parent_concept_spelled_as_a_slug_matches_nothing(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(parent_concept="fancy_gadget", system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == []


# ...Searching by name glob.
def test_a_name_glob_keeps_the_stems_it_matches(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(name_glob="Fancy Gadget*", system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == [
		"Fancy Gadget File Template.mdai",
		"Fancy Gadget Ts Module Wrapper.mdai",
		"Fancy Gadget Ts Module.ts",
		"Fancy Gadget.mdai",
	]


#     ...But they add a file suffix to the pattern.
def test_a_name_glob_with_a_file_suffix_matches_nothing(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(name_glob="*.mdai", system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == []


#     ...But they get the case wrong.
def test_a_name_glob_in_the_wrong_case_matches_nothing(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(name_glob="fancy gadget*", system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == []


# ...Searching by filetype.
def test_a_filetype_keeps_the_files_with_that_suffix(shop_system_probe_records: list[dict]) -> None:
	payload = system_probe_py_module.probe_system(filetype=[".ts"], system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == ["Fancy Gadget Ts Module.ts"]


# ...Searching by several filters at once.
def test_several_filters_keep_what_passes_them_all(shop_system_probe_records: list[dict]) -> None:
	filters = {
		"facet": ["executable"],
		"concept_kind": ["subconcept"],
		"parent_concept": "Gadget Shop",
		"name_glob": "Fancy Gadget*",
		"cultivar": ["Gadget Shop"],
		"filetype": [".mdai"],
	}
	payload = system_probe_py_module.probe_system(**filters, system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == ["Fancy Gadget Ts Module Wrapper.mdai"]
	assert payload["filters"] == filters


# ...Probing twice over one scan.
def test_a_probe_given_system_probe_records_filters_them_without_a_new_walk(
	shop_system_probe_records: list[dict],
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	def no_walk() -> list[dict]:
		raise AssertionError("the probe walked the `@Grove` again")

	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", no_walk)
	promise_facets = system_probe_py_module.probe_system(
		facet=["promise_facet"], system_probe_records=shop_system_probe_records,
	)
	executable_modules = system_probe_py_module.probe_system(facet=["executable_module"], system_probe_records=shop_system_probe_records)
	assert promise_facets["scanned_count"] == executable_modules["scanned_count"] == len(shop_system_probe_records)


# A reading gives only what the caller asked for, under each matching stem.
def test_a_definition_comes_from_the_given_records(shop_system_probe_records: list[dict]) -> None:
	assert system_probe_py_module.probe_system(
		system_probe_records=shop_system_probe_records, name_glob="Fancy Gadget", read="definition",
	) == {"Fancy Gadget": "What the shop makes and sells."}


def test_a_reading_needs_a_known_field_and_a_match(shop_system_probe_records: list[dict]) -> None:
	with pytest.raises(ValueError, match="title"):
		system_probe_py_module.probe_system(system_probe_records=shop_system_probe_records, read="title")
	with pytest.raises(RuntimeError, match="No files matched"):
		system_probe_py_module.probe_system(system_probe_records=shop_system_probe_records, name_glob="Missing", read="text")


def test_a_reading_never_opens_a_file_to_fill_a_gap(shop_system_probe_records: list[dict]) -> None:
	with pytest.raises(RuntimeError, match="include_text=True"):
		system_probe_py_module.probe_system(system_probe_records=shop_system_probe_records, name_glob="Fancy Gadget", read="text")
	with pytest.raises(RuntimeError, match="Gadget Shop.mdai"):
		system_probe_py_module.probe_system(system_probe_records=shop_system_probe_records, name_glob="Gadget Shop", read="definition")
	with pytest.raises(RuntimeError, match="Sign.md"):
		system_probe_py_module.probe_system(system_probe_records=[{"path": "Sign.md", "text": None}], read="text")


def test_a_reading_names_both_files_when_their_stems_match() -> None:
	records = [{"path": f"{place}/Sign.{suffix}", "text": ""} for place, suffix in (("Shop", "md"), ("Stall", "txt"))]
	with pytest.raises(RuntimeError, match=r"Shop/Sign.md.*Stall/Sign.txt"):
		system_probe_py_module.probe_system(system_probe_records=records, read="text")
	assert system_probe_py_module.probe_system(system_probe_records=records, filetype=[".txt"], read="text") == {"Sign": ""}


# scan_system_probe_records
#
# We scan the `@Grove`, and each file of the shop comes back as one `@System Probe - Record`...


# ...whether the shop filed it well or not.
def test_each_file_comes_back_as_one_system_probe_record(shop: dict[str, dict]) -> None:
	assert sorted(shop) == sorted([*_FILED_WELL, *_MISFILED])
	assert {system_probe_record["cultivar"] for system_probe_record in shop.values()} == {"Gadget Shop"}


#     ...And each misfiled file carries a structural error, which no other file does.
def test_only_a_misfiled_file_carries_a_structural_error(shop: dict[str, dict]) -> None:
	flagged = [path for path, system_probe_record in shop.items() if system_probe_record["structural_error"]]
	assert sorted(flagged) == sorted(_MISFILED)


def test_the_application_has_ordinary_facets_and_its_own_name(test_grove: Path) -> None:
	promise = concept_py_module.grove_promise_facet()
	name = promise.stem
	charter = f"{name} Charter.mdai"
	narrative = f"{name} Narrative.mdai"
	prices = f"{name} Price List.json"
	files = version_control_py_module.files_at(commit=version_control_py_module.current_commit())
	facet = concept_py_module.path_to_file("Facet").parent.relative_to(test_grove)
	files[f"{facet.as_posix()}/Variants/Price List/Price List.mdai"] = b"# Price List\n"
	files.pop(charter, None)
	files[promise.name] = f"# {name}\n\n---\n\n## Assets Table\n\n### Prices\n\n#### Path\n\n`prices.txt`\n".encode()
	files["prices.txt"] = b"One loaf 8\n"
	files[narrative] = f"# {name} Narrative\n\nThe story.\n".encode()
	files[prices] = b"[8]"

	def at_root() -> dict[str, dict]:
		records = system_probe_py_module.scan_system_probe_records(files=files, artifacts={})
		return {r["path"]: r for r in records if "/" not in r["path"]}

	first = at_root()
	assert first[promise.name]["facet"] == "promise_facet"
	assert first[narrative]["facet"] == "narrative"
	assert first[narrative]["definition"] == "The story."
	assert first[prices]["facet"] == "price_list"
	assert first["package.json"]["facet"] == "asset"
	assert charter not in first
	assert first["prices.txt"]["facet"] == "asset"
	assert first["prices.txt"]["concept"] == name
	assert first["prices.txt"]["cultivar"] is None
	assert first["LICENSE"]["facet"] == "asset"
	assert first["LICENSE"]["concept"] == "Grove"

	files[charter] = f"# {name} Charter\n".encode()
	files["Earlier Name Charter.mdai"] = b"# Earlier Name Charter\n"
	loose = [f"{name}.json", "Earlier Name Price List.json", f"{name} Py Script.py", f"{name} Ts Module.ts"]
	for path in loose:
		files[path] = b""
	second = at_root()
	assert second[charter]["facet"] == "charter"
	assert "Earlier Name" in second["Earlier Name Charter.mdai"]["structural_error"]
	for path in loose:
		assert second[path]["facet"] is None
		assert second[path]["structural_error"]
	for path in (promise.name, charter, narrative, prices):
		record = second[path]
		assert record["concept"] == name
		assert record["concept_chain"] == [name.lower().replace(" ", "_")]
		assert record["cultivar"] is None
		assert (record["concept_kind"], record["parent_concept"]) == ("instance", "Grove")
		assert record["structural_error"] is None

	del files[promise.name]
	missing = at_root()
	assert missing[narrative]["structural_error"]
	assert missing[prices]["structural_error"]


#     ...And each file the shop hung at the `@Grove` `@Folder - Root` comes back too: the shop sign, which takes the `@Concept` and the `@Cultivar` of the Fancy Gadget, whose `@Promise Facet` claims it from `/`.
def test_a_root_file_takes_the_concept_that_claims_it(shop: dict[str, dict], root_files: dict[str, dict]) -> None:
	promise_facet = shop["Subconcepts/Fancy Gadget/Fancy Gadget.mdai"]
	sign = root_files["Gadget Shop Sign.md"]
	assert _classification(sign) == {**_classification(promise_facet), "facet": "asset", "facet_chain": ["asset"]}
	assert (sign["cultivar"], sign["structural_error"]) == ("Gadget Shop", None)


#         ...But nothing claims the umbrella, so it carries a structural error and no `@Cultivar`.
def test_a_root_file_nothing_claims_is_an_error(root_files: dict[str, dict]) -> None:
	umbrella = root_files["Lost Umbrella.md"]
	assert umbrella["cultivar"] is None
	assert "no `@Concept` claims" in _unclassified_reason(umbrella)


#         ...And the Sign Painter claims the shop sign as well, so its `@Promise Facet` is flagged.
def test_a_second_claim_flags_the_promise_facet_that_makes_it(shop: dict[str, dict]) -> None:
	promise_facet = shop["Subconcepts/Sign Painter/Sign Painter.mdai"]
	assert promise_facet["facet"] == "promise_facet"
	assert "already claims" in promise_facet["structural_error"]
	assert "@Fancy Gadget" in promise_facet["structural_error"]


# ...The `@Promise Facet` of the Fancy Gadget, named as its folder is.
def test_a_promise_facet_is_classified_by_its_folders_name(shop: dict[str, dict]) -> None:
	promise_facet = shop["Subconcepts/Fancy Gadget/Fancy Gadget.mdai"]
	assert _classification(promise_facet) == {
		"facet": "promise_facet",
		"facet_chain": ["promise_facet"],
		"concept": "Fancy Gadget",
		"concept_chain": ["fancy_gadget"],
		"concept_kind": "subconcept",
		"parent_concept": "Gadget Shop",
	}


#     ...And the `@Promise Facet` of the shop itself, which is an `@Instance` of `@Cultivar`.
def test_a_cultivars_own_promise_facet_is_an_instance_of_cultivar(shop: dict[str, dict]) -> None:
	promise_facet = shop["Gadget Shop.mdai"]
	assert promise_facet["facet"] == "promise_facet"
	assert promise_facet["concept"] == "Gadget Shop"
	assert promise_facet["concept_kind"] == "instance"
	assert promise_facet["parent_concept"] == "Cultivar"


#     ...And Sales Digest, a `@Concept` whose name ends in the name of a `@Facet`, which still holds a `@Promise Facet`.
def test_a_concept_named_for_a_facet_word_holds_a_promise_facet(shop: dict[str, dict]) -> None:
	promise_facet = shop["Subconcepts/Sales Digest/Sales Digest.mdai"]
	assert promise_facet["facet"] == "promise_facet"
	assert promise_facet["concept"] == "Sales Digest"


# ...The Fancy Gadget's `@Ts Module`, named for its `@Concept` and its `@Facet`.
def test_a_facet_file_carries_its_facet_and_the_chain_above_it(shop: dict[str, dict]) -> None:
	ts_module = shop["Subconcepts/Fancy Gadget/Fancy Gadget Ts Module.ts"]
	assert ts_module["concept"] == "Fancy Gadget"
	assert ts_module["facet"] == "ts_module"
	assert ts_module["facet_chain"][0] == "facet"
	assert ts_module["facet_chain"][-1] == "ts_module"
	assert "executable_module" in ts_module["facet_chain"]


#     ...And its File Template, whose name ends in the name of more than one `@Facet`, so its folder decides.
def test_a_file_template_is_not_read_as_a_template(shop: dict[str, dict]) -> None:
	template = shop["Subconcepts/Fancy Gadget/Fancy Gadget File Template.mdai"]
	assert template["facet"] == "file_template"
	assert template["concept"] == "Fancy Gadget"


# ...An .mdai file carries its `@Mdai File Title` and its `@Mdai Definition`, and a code file carries neither.
def test_an_mdai_system_probe_record_carries_its_mdai_file_title_and_definition(shop: dict[str, dict]) -> None:
	promise_facet = shop["Subconcepts/Fancy Gadget/Fancy Gadget.mdai"]
	code = shop["Subconcepts/Fancy Gadget/Fancy Gadget Ts Module.ts"]
	assert promise_facet["mdai_file_title"] == "Fancy Gadget"
	assert promise_facet["definition"] == "What the shop makes and sells."
	assert (code["mdai_file_title"], code["definition"]) == (None, None)


# ...A Deluxe Gadget, under the Fancy Gadget's Variants, carries its is-a chain.
def test_a_variant_carries_the_chain_of_concepts_it_is(shop: dict[str, dict]) -> None:
	deluxe = shop["Subconcepts/Fancy Gadget/Variants/Deluxe Gadget/Deluxe Gadget.mdai"]
	assert deluxe["concept_kind"] == "variant"
	assert deluxe["concept_chain"] == ["fancy_gadget", "deluxe_gadget"]


#     ...And a Pop Up Shop is a variant of the shop itself, so its chain starts from the `@Cultivar - Name`.
def test_a_chain_reaching_the_cultivar_root_starts_from_the_cultivars_name(shop: dict[str, dict]) -> None:
	assert shop["Variants/Pop Up Shop/Pop Up Shop.mdai"]["concept_chain"] == ["gadget_shop", "pop_up_shop"]


# ...The shop's First Sale, under the Fancy Gadget's Artifacts, takes its kind
# from that collector, as each `@Concept` does from its own.
def test_a_file_under_artifacts_is_an_artifact_of_its_parent(shop: dict[str, dict]) -> None:
	sale = shop["Subconcepts/Fancy Gadget/Artifacts/First Sale/First Sale.mdai"]
	assert sale["facet"] == "promise_facet"
	assert sale["concept"] == "First Sale"
	assert sale["concept_kind"] == "artifact"
	assert sale["parent_concept"] == "Fancy Gadget"


# ...But no reading fits a file, and the `@System Probe - Record` of that file carries the reason and nothing else.


#     ...Because a `@Skill` for the Backroom Widget was saved in the Fancy Gadget's folder.
def test_a_facet_file_in_another_concepts_folder_is_an_error(shop: dict[str, dict]) -> None:
	reason = _unclassified_reason(shop["Subconcepts/Fancy Gadget/Backroom Widget Skill.mdai"])
	assert "'Backroom Widget'" in reason
	assert "'Fancy Gadget'" in reason


#     ...Because Stock Count is named for neither its folder nor a `@Facet`.
def test_a_name_with_no_folder_and_no_facet_is_an_error(shop: dict[str, dict]) -> None:
	assert "no `@Facet` suffix" in _unclassified_reason(shop["Subconcepts/Backroom Widget/Stock Count.mdai"])


#     ...Because Opening Hours sits bare in a collector, with no `@Concept - Folder`.
def test_a_bare_file_in_a_collector_is_an_error(shop: dict[str, dict]) -> None:
	reason = _unclassified_reason(shop["Subconcepts/Opening Hours.mdai"])
	assert "'Opening Hours'" in reason
	assert "'Subconcepts'" in reason


#     ...Because Spare Parts has a `@Concept - Folder`, which sits under no collector.
def test_a_concept_folder_under_no_collector_is_an_error(shop: dict[str, dict]) -> None:
	reason = _unclassified_reason(shop["Subconcepts/Backroom Widget/Spare Parts/Spare Parts.mdai"])
	assert "'Spare Parts'" in reason
	assert "'Backroom Widget'" in reason


#     ...Because Customer Complaints, and a Digest of them, sit at the shop's root.
@pytest.mark.parametrize("name", ["Customer Complaints.mdai", "Customer Complaints Digest.mdai"])
def test_a_misnamed_file_at_a_cultivar_root_is_an_error(shop: dict[str, dict], name: str) -> None:
	reason = _unclassified_reason(shop[name])
	assert "'Customer Complaints'" in reason
	assert "'Gadget Shop'" in reason


# ...But two readings fit a file, and the `@System Probe - Record` of that file names each.
#     ...Because the `@Grove` gains a `@Facet` named Review Scratch, and the shop holds Returns Review Scratch:
#        a Review Scratch of Returns, or a Scratch named Returns Review.
#
# A new `@Facet` changes how every file reads, so this case takes a copy of its own.
def test_two_fitting_readings_are_an_error_naming_each(test_grove: Path) -> None:
	_write(concept_py_module.path_to_file("Scratch").parent / "Variants/Review Scratch/Review Scratch.mdai")
	_write(test_grove / _SHOP_ROOT / "Subconcepts/Returns/Returns.mdai")
	_write(test_grove / _SHOP_ROOT / "Subconcepts/Returns/Returns Review Scratch.mdai")

	shop = _under_the_shop(system_probe_py_module.scan_system_probe_records(on_disk=True))

	reason = _unclassified_reason(shop["Subconcepts/Returns/Returns Review Scratch.mdai"])
	assert "'Review Scratch' -> `@Returns`" in reason
	assert "'Scratch' -> `@Returns Review`" in reason


# translate_filter
#
# We write a search as a `@Command - Line`...


# ...and get the arguments probe_system takes.
def test_a_filter_string_becomes_probe_arguments(shop_system_probe_records: list[dict]) -> None:
	arguments = system_probe_py_module.translate_filter("--facet promise_facet --concept-kind workflow")
	assert arguments == {"facet": ["promise_facet"], "concept_kind": ["workflow"]}
	payload = system_probe_py_module.probe_system(**arguments, system_probe_records=shop_system_probe_records)
	assert _file_names(payload) == ["Build a Fancy Gadget.mdai"]


#     ...And a flag given twice gathers both values.
def test_a_repeated_flag_gathers_into_a_list() -> None:
	arguments = system_probe_py_module.translate_filter("--facet promise_facet --facet py_module")
	assert arguments == {"facet": ["promise_facet", "py_module"]}


#     ...And a value with a space is quoted.
def test_a_quoted_value_keeps_its_spaces() -> None:
	arguments = system_probe_py_module.translate_filter('--parent-concept "Fancy Gadget"')
	assert arguments == {"parent_concept": "Fancy Gadget"}


#     ...And each of the six flags has its argument.
def test_each_flag_becomes_its_argument() -> None:
	arguments = system_probe_py_module.translate_filter(
		'--cultivar "Gadget Shop" --facet promise_facet --concept-kind workflow'
		' --parent-concept "Fancy Gadget" --name-glob "Build*" --filetype .mdai'
	)
	assert arguments == {
		"cultivar": ["Gadget Shop"],
		"facet": ["promise_facet"],
		"concept_kind": ["workflow"],
		"parent_concept": "Fancy Gadget",
		"name_glob": "Build*",
		"filetype": [".mdai"],
	}


#     ...And each filter probe_system takes is a flag `@System Probe Py Script Wrapper` lists, so a search can be
#     written with it, as a filter string and at the terminal.
def test_each_filter_is_a_flag_of_the_py_script_wrapper() -> None:
	filters = set(inspect.signature(system_probe_py_module.probe_system).parameters) - {"system_probe_records"}
	py_script_wrapper = MdaiFile.from_path(Path(system_probe_py_module.__file__).with_name("System Probe Py Script Wrapper.mdai"))
	flags = {argument.id for argument in py_script_wrapper.mdai_table("Arguments Table").rows}
	flags.remove("refresh-ts-paths")  # A request to write the map uses the whole scan.
	assert {flag.replace("-", "_") for flag in flags} == filters
	for flag in flags - {"on-disk"}:
		assert set(system_probe_py_module.translate_filter(f"--{flag} x")) == {flag.replace("-", "_")}


def test_a_reading_can_come_before_or_after_the_filters() -> None:
	for flags in ("--facet router --read text", "--read text --facet router"):
		assert system_probe_py_module.translate_filter(flags) == {"read": "text", "facet": ["router"]}
	with pytest.raises(RuntimeError, match="one --read"):
		system_probe_py_module.translate_filter("--read definition --read text")


# ...But a flag is not one the probe takes.
def test_an_unknown_flag_is_refused() -> None:
	with pytest.raises(RuntimeError, match="--concept"):
		system_probe_py_module.translate_filter('--concept "Fancy Gadget"')


# ...But a flag has no value after it.
def test_a_flag_with_no_value_is_refused() -> None:
	with pytest.raises(RuntimeError, match="requires a value"):
		system_probe_py_module.translate_filter("--facet")
	with pytest.raises(RuntimeError, match="requires a value"):
		system_probe_py_module.translate_filter("--name-glob --read text")


# facet_choices
#
# We ask which `@Facet` a search can name.
def test_the_choices_hold_every_facet_its_ancestors_promise_facet_and_asset() -> None:
	choices = system_probe_py_module.facet_choices()
	assert {"py_module", "executable_module", "facet", "promise_facet", "asset"}.issubset(choices)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None. Each case of the classifier and the chain builder is a file the scan
# reads, so each is told above through `scan_system_probe_records`.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The shop and the sale are committed separately. While both are being
# edited, the editor sees the drafts and the next reader sees both originals.
def test_the_command_reads_committed_files_unless_asked_for_the_working_folder(test_grove: Path, capsys) -> None:
	promise_facet = f"{_SHOP_ROOT}/Gadget Shop.mdai"
	sale = f"{_SHOP_ROOT}/Artifacts/First Sale/First Sale.mdai"
	_write(test_grove / promise_facet, text="# Gadget Shop\n\nOpen.\n")
	version_control_py_module.commit_paths([promise_facet], message="Open the shop")
	artifact_history_py_module.save_changes({sale: b"# First Sale\n\nOne.\n"}, message="Make a sale")
	_write(test_grove / promise_facet, text="# Gadget Shop\n\nClosed.\n")
	_write(test_grove / sale, text="# First Sale\n\nTwo.\n")

	def definitions(*flags: str) -> dict:
		assert system_probe_py_script.main(["--cultivar", "Gadget Shop", *flags]) == 0
		return {r["path"]: r["definition"] for r in json.loads(capsys.readouterr().out)["system_probe_records"]}

	assert definitions() == {promise_facet: "Open.", sale: "One."}
	scan = system_probe_py_module.scan_system_probe_records(include_text=True)
	assert {r["path"]: r["text"] for r in scan if r["cultivar"] == "Gadget Shop"} == {
		promise_facet: "# Gadget Shop\n\nOpen.\n", sale: "# First Sale\n\nOne.\n",
	}
	assert definitions("--on-disk") == {promise_facet: "Closed.", sale: "Two."}
	args = ["--cultivar", "Gadget Shop", "--read"]
	assert system_probe_py_script.main([*args, "definition"]) == 0
	assert json.loads(capsys.readouterr().out) == {"Gadget Shop": "Open.", "First Sale": "One."}
	assert system_probe_py_script.main([*args, "text", "--on-disk"]) == 0
	assert json.loads(capsys.readouterr().out) == {"Gadget Shop": "# Gadget Shop\n\nClosed.\n", "First Sale": "# First Sale\n\nTwo.\n"}
	assert system_probe_py_script.main([*args, "title"]) == 1
	assert "title" in json.loads(capsys.readouterr().out)["error"]
	assert system_probe_py_script.main([*args, "text", "--name-glob", "Missing"]) == 1
	assert "No files matched" in json.loads(capsys.readouterr().out)["error"]
	version_control_py_module.commit_paths([promise_facet], message="Close the shop")
	assert definitions() == {promise_facet: "Closed.", sale: "One."}


def test_only_the_editor_can_request_the_map_and_filters_leave_its_names_alone(test_grove: Path, capsys) -> None:
	module = f"{_SHOP_ROOT}/Gadget Shop Ts Module.ts"
	_write(test_grove / module, text="export {};")
	cache = test_grove / ".cache/tsconfig.paths.json"
	assert system_probe_py_script.main(["--refresh-ts-paths"]) == 1
	assert "--on-disk" in json.loads(capsys.readouterr().out)["error"]
	assert system_probe_py_script.main(["--on-disk", "--facet", "promise_facet"]) == 0
	capsys.readouterr()
	assert not cache.exists()
	assert system_probe_py_script.main(["--on-disk", "--refresh-ts-paths", "--facet", "promise_facet"]) == 0
	results = json.loads(capsys.readouterr().out)["system_probe_records"]
	assert module not in {r["path"] for r in results}
	assert system_probe_py_script.main(["--on-disk", "--refresh-ts-paths", "--name-glob", "Gadget Shop Ts Module", "--read", "text"]) == 0
	assert json.loads(capsys.readouterr().out) == {"Gadget Shop Ts Module": "export {};"}
	assert json.loads(cache.read_bytes())["compilerOptions"]["paths"]["gadget_shop_ts_module"] == ["../" + module]


# The shop moves in the folder. An earlier tree still names its old
# location, the price list and the note's original owner.
def test_the_selected_tree_supplies_names_contents_and_owners(test_grove: Path) -> None:
	promise_facet = "Subconcepts/Fancy Gadget/Fancy Gadget.mdai"
	price = "Subconcepts/Fancy Gadget/price-list.json"
	note = "Subconcepts/Fancy Gadget/Orders Scratch.mdai"
	for path in (promise_facet, price, note):
		_write(test_grove / _SHOP_ROOT / path, text=_TEXT.get(path))
	_write(test_grove / "Gadget Shop Sign.md")
	head = version_control_py_module.commit_paths([_SHOP_ROOT, "Gadget Shop Sign.md"], message="Open the shop")
	files = version_control_py_module.files_at(commit=head)
	shop_folder = test_grove / _SHOP_ROOT
	shop_folder.rename(shop_folder.with_name("New Shop"))
	(test_grove / "Gadget Shop Sign.md").unlink()
	shop = _under_the_shop(system_probe_py_module.probe_system(cultivar=["Gadget Shop"])["system_probe_records"])
	assert shop[promise_facet]["structural_error"] is None
	assert shop[note]["facet"] == "scratch"
	assert shop[price]["facet"] == "asset"
	assert all("text" not in record for record in shop.values())
	scan = system_probe_py_module.scan_system_probe_records(include_text=True)
	by_path = {record["path"]: record.get("text") for record in scan}
	for path in (f"{_SHOP_ROOT}/{price}", "Gadget Shop Sign.md"):
		assert by_path[path] == files[path].decode("utf-8")
	with pytest.raises(RuntimeError, match="Gadget Shop"):
		system_probe_py_module.probe_system(cultivar=["Gadget Shop"], on_disk=True)
	version_control_py_module.commit_paths(["."], message="Move the shop")
	assert not _under_the_shop(system_probe_py_module.scan_system_probe_records())
	assert system_probe_py_module.probe_system(
		system_probe_records=scan, cultivar=["Gadget Shop"], name_glob="Fancy Gadget", read="text",
	) == {"Fancy Gadget": _TEXT[promise_facet]}
	assert _under_the_shop(system_probe_py_module.scan_system_probe_records(files=files, artifacts={})) == shop


# A new `@Facet` takes effect only when its declaration is committed.
def test_the_facet_vocabulary_follows_the_selected_files(test_grove: Path) -> None:
	_write(concept_py_module.path_to_file("Scratch").parent / "Variants/Order Note/Order Note.mdai")
	_write(test_grove / _SHOP_ROOT / "Gadget Shop Order Note.mdai")
	with pytest.raises(ValueError, match="order_note"):
		system_probe_py_module.probe_system(facet=["order_note"])
	assert _file_names(system_probe_py_module.probe_system(facet=["order_note"], on_disk=True)) == [
		"Gadget Shop Order Note.mdai"
	]
	version_control_py_module.commit_paths(["."], message="File the order")
	assert _file_names(system_probe_py_module.probe_system(facet=["order_note"])) == ["Gadget Shop Order Note.mdai"]


# We probe a shop in which each special kind of `@Facet` is held by a `@Concept`...


# ...including a declared Asset, the Fancy Gadget's price list, which takes the `@Concept` of the `@Promise Facet` that declares it.
def test_a_declared_asset_joins_the_concept_that_declares_it(shop: dict[str, dict]) -> None:
	promise_facet = shop["Subconcepts/Fancy Gadget/Fancy Gadget.mdai"]
	asset = shop["Subconcepts/Fancy Gadget/price-list.json"]
	assert _classification(asset) == {**_classification(promise_facet), "facet": "asset", "facet_chain": ["asset"]}


#     ...But the `@Promise Facet` of the Shop Window declares a file nobody saved.
def test_a_missing_declared_asset_flags_the_promise_facet_that_declares_it(shop: dict[str, dict]) -> None:
	promise_facet = shop["Subconcepts/Shop Window/Shop Window.mdai"]
	assert promise_facet["facet"] == "promise_facet"
	assert "'display.json'" in promise_facet["structural_error"]


#     ...But the `@Promise Facet` of the Gift Wrap names a ribbon and gives no path for it.
def test_a_declared_asset_with_no_path_flags_the_promise_facet_that_declares_it(shop: dict[str, dict]) -> None:
	promise_facet = shop["Subconcepts/Gift Wrap/Gift Wrap.mdai"]
	assert promise_facet["facet"] == "promise_facet"
	assert "'Ribbon'" in promise_facet["structural_error"]


# ...including a `@Py Module` and its `@Py Module Wrapper`, which pass as a pair: the Backroom Widget's.
def test_a_py_module_and_its_py_module_wrapper_pass_together(shop: dict[str, dict]) -> None:
	py_module = shop["Subconcepts/Backroom Widget/Backroom Widget Py Module.py"]
	py_module_wrapper = shop["Subconcepts/Backroom Widget/Backroom Widget Py Module Wrapper.mdai"]
	assert (py_module["facet"], py_module["structural_error"]) == ("py_module", None)
	assert (py_module_wrapper["facet"], py_module_wrapper["structural_error"]) == ("py_module_wrapper", None)


#     ...But one half is missing.
#         ...Because the Cash Register's `@Py Module` has no `@Py Module Wrapper`.
def test_a_py_module_without_a_py_module_wrapper_is_an_error(shop: dict[str, dict]) -> None:
	reason = _unclassified_reason(shop["Subconcepts/Cash Register/Cash Register Py Module.py"])
	assert "no matching `py_module_wrapper`" in reason


#         ...Because the Loyalty Card's `@Py Module Wrapper` has no `@Py Module`.
def test_a_py_module_wrapper_without_a_py_module_is_an_error(shop: dict[str, dict]) -> None:
	reason = _unclassified_reason(shop["Subconcepts/Loyalty Card/Loyalty Card Py Module Wrapper.mdai"])
	assert "no matching `py_module`" in reason


# ...including a `@Py Service` and its `@Py Service Wrapper`, which keep the Backroom Widget counting while the shop is open.
def test_a_py_service_and_its_py_service_wrapper_carry_their_facets(shop: dict[str, dict]) -> None:
	service = shop["Subconcepts/Backroom Widget/Backroom Widget Py Service.py"]
	py_service_wrapper = shop["Subconcepts/Backroom Widget/Backroom Widget Py Service Wrapper.mdai"]
	assert (service["facet"], service["structural_error"]) == ("py_service", None)
	assert "executable_service" in service["facet_chain"]
	assert (py_service_wrapper["facet"], py_service_wrapper["structural_error"]) == ("py_service_wrapper", None)


# ...including a Scratch, Restock Ideas, named for its note and not its folder.
def test_a_scratch_takes_its_notes_name_and_its_folders_concept(shop: dict[str, dict]) -> None:
	scratch = shop["Subconcepts/Backroom Widget/Restock Ideas Scratch.mdai"]
	assert scratch["facet"] == "scratch"
	assert scratch["concept"] == "Restock Ideas"
	assert scratch["parent_concept"] == "Backroom Widget"
	assert scratch["concept_chain"] is None
	assert scratch["concept_kind"] is None


#     ...But no `@Promise Facet` sits beside it: a rota, left in the Staff Room.
def test_a_scratch_beside_no_promise_facet_is_an_error(shop: dict[str, dict]) -> None:
	reason = _unclassified_reason(shop["Subconcepts/Staff Room/Rota Scratch.mdai"])
	assert "'Rota'" in reason
	assert "'Staff Room'" in reason


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_SHOP_ROOT = "Subconcepts/Cultivar/Instances/Gadget Shop"

# Each file of the shop, by its path under the shop's root.
_FILED_WELL = (
	"Gadget Shop.mdai",
	"Variants/Pop Up Shop/Pop Up Shop.mdai",
	"Subconcepts/Fancy Gadget/Fancy Gadget.mdai",
	"Subconcepts/Fancy Gadget/Fancy Gadget Ts Module.ts",
	"Subconcepts/Fancy Gadget/Fancy Gadget Ts Module Wrapper.mdai",
	"Subconcepts/Fancy Gadget/Fancy Gadget File Template.mdai",
	"Subconcepts/Fancy Gadget/price-list.json",
	"Subconcepts/Fancy Gadget/Workflows/Build a Fancy Gadget/Build a Fancy Gadget.mdai",
	"Subconcepts/Fancy Gadget/Variants/Deluxe Gadget/Deluxe Gadget.mdai",
	"Subconcepts/Fancy Gadget/Artifacts/First Sale/First Sale.mdai",
	"Subconcepts/Backroom Widget/Backroom Widget.mdai",
	"Subconcepts/Backroom Widget/Backroom Widget Py Module.py",
	"Subconcepts/Backroom Widget/Backroom Widget Py Module Wrapper.mdai",
	"Subconcepts/Backroom Widget/Backroom Widget Py Service.py",
	"Subconcepts/Backroom Widget/Backroom Widget Py Service Wrapper.mdai",
	"Subconcepts/Backroom Widget/Restock Ideas Scratch.mdai",
	"Subconcepts/Sales Digest/Sales Digest.mdai",
	"Subconcepts/Cash Register/Cash Register.mdai",
	"Subconcepts/Loyalty Card/Loyalty Card.mdai",
)

# Each file whose `@System Probe - Record` carries a structural error, in the order the tests tell them.
_MISFILED = (
	"Subconcepts/Fancy Gadget/Backroom Widget Skill.mdai",
	"Subconcepts/Backroom Widget/Stock Count.mdai",
	"Subconcepts/Opening Hours.mdai",
	"Subconcepts/Backroom Widget/Spare Parts/Spare Parts.mdai",
	"Customer Complaints.mdai",
	"Customer Complaints Digest.mdai",
	"Subconcepts/Shop Window/Shop Window.mdai",
	"Subconcepts/Gift Wrap/Gift Wrap.mdai",
	"Subconcepts/Cash Register/Cash Register Py Module.py",
	"Subconcepts/Loyalty Card/Loyalty Card Py Module Wrapper.mdai",
	"Subconcepts/Staff Room/Rota Scratch.mdai",
	"Subconcepts/Sign Painter/Sign Painter.mdai",
)

# Each file the shop hangs at the `@Grove` `@Folder - Root`, with what it says.
_ROOT_FILES = {
	"Gadget Shop Sign.md": "Fancy Gadgets\n",
	"Lost Umbrella.md": "Black, with a bent spoke.\n",
}

# The files written with more than an `@Mdai File Title`: a definition, and an `@Asset - Assets Table Section` in each.
_TEXT = {
	"Subconcepts/Fancy Gadget/Fancy Gadget.mdai": (
		"# Fancy Gadget\n\nWhat the shop makes and sells.\n\n---\n\n## Assets Table\n\n### Price List\n\n#### Path\n\n`price-list.json`\n"
		"\n### Shop Sign\n\n#### Path\n\n`/Gadget Shop Sign.md`\n"
	),
	"Subconcepts/Sign Painter/Sign Painter.mdai": "# Sign Painter\n\n---\n\n## Assets Table\n\n### Sign\n\n#### Path\n\n`/Gadget Shop Sign.md`\n",
	"Subconcepts/Shop Window/Shop Window.mdai": "# Shop Window\n\n---\n\n## Assets Table\n\n### Display\n\n#### Path\n\n`display.json`\n",
	"Subconcepts/Gift Wrap/Gift Wrap.mdai": "# Gift Wrap\n\n---\n\n## Assets Table\n\n### Ribbon\n\n#### Description\n\nWhat ties each box.\n",
}


# An .mdai file is written with its `@Mdai File Title` alone and a code file empty, unless its text is given.
def _write(path: Path, *, text: str | None = None) -> None:
	if text is None:
		text = f"# {path.stem}\n" if path.suffix == ".mdai" else ""
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")


# Each `@System Probe - Record` of the shop is picked by its path and never
# by `cultivar`, so a search by `@Cultivar` has something to be checked against.
def _under_the_shop(system_probe_records: list[dict]) -> dict[str, dict]:
	root = f"{_SHOP_ROOT}/"
	return {
		system_probe_record["path"].removeprefix(root): system_probe_record
		for system_probe_record in system_probe_records
		if system_probe_record["path"].startswith(root)
	}


# Each `@System Probe - Record` of one copy of the `@Grove` with the shop written into it,
# scanned once for the whole file. The copy stays the `@Grove` until the last
# test here ends, so a search can name the shop as a `@Cultivar`.
@pytest.fixture(scope="module")
def grove_system_probe_records(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[list[dict]]:
	with open_test_grove(tmp_path_factory.mktemp("shop")) as grove:
		for path in (*_FILED_WELL, *_MISFILED):
			_write(grove / _SHOP_ROOT / path, text=_TEXT.get(path))
		for path, text in _ROOT_FILES.items():
			_write(grove / path, text=text)
		yield system_probe_py_module.scan_system_probe_records(on_disk=True)


# Each `@System Probe - Record` of the shop, keyed by the path of its file under the shop.
@pytest.fixture(scope="module")
def shop(grove_system_probe_records: list[dict]) -> dict[str, dict]:
	return _under_the_shop(grove_system_probe_records)


# Each `@System Probe - Record` of a file the shop hung at the `@Grove` `@Folder - Root`, keyed by its path.
@pytest.fixture(scope="module")
def root_files(grove_system_probe_records: list[dict]) -> dict[str, dict]:
	return {
		system_probe_record["path"]: system_probe_record
		for system_probe_record in grove_system_probe_records
		if system_probe_record["path"] in _ROOT_FILES
	}


# The same, as the list a search takes.
@pytest.fixture(scope="module")
def shop_system_probe_records(shop: dict[str, dict]) -> list[dict]:
	return list(shop.values())


# The names of the files a search kept.
def _file_names(payload: dict) -> list[str]:
	return sorted(Path(system_probe_record["path"]).name for system_probe_record in payload["system_probe_records"])


_CLASSIFICATION_FIELDS = (
	"facet",
	"facet_chain",
	"concept",
	"concept_chain",
	"concept_kind",
	"parent_concept",
)


def _classification(system_probe_record: dict) -> dict:
	return {field: system_probe_record[field] for field in _CLASSIFICATION_FIELDS}


# A file no reading fits carries its reason and no classification at all.
def _unclassified_reason(system_probe_record: dict) -> str:
	assert _classification(system_probe_record) == dict.fromkeys(_CLASSIFICATION_FIELDS)
	return system_probe_record["structural_error"]
