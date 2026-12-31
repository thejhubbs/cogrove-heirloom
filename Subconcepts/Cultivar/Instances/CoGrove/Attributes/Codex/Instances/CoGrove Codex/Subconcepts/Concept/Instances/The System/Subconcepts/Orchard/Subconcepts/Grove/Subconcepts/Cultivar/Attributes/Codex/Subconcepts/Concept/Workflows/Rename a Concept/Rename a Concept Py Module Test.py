from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

import py_bootstrap

import artifact_history_py_module
import rename_a_concept_py_module
import system_probe_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A shop makes and sells Fancy Gadgets, and relies on a Backroom Widget to
# keep things moving. The shop is one `@Cultivar`, Gadget Shop. Today the
# Fancy Gadget becomes the Deluxe Gadget, with each `@Concept` filed under it,
# and each test below reads what that rename left behind, a plan for a
# rename, or a rename that was refused.
#
# The Fancy Gadget holds a `@Skill` and a `@Py Module` named for it, and two files
# that are not: a README, and a leaflet whose name only begins with the same
# letters.
#
# Five `@Concept`s are filed under it. Its Guide, its Wrapping and a Prototype
# begin with the word that is replaced. The `@Workflow` that builds it and its
# Fancypants Edition do not.
#
# The Fancy Gadget Stand is filed beside the Gadget, not under it, and
# refers to it.
#
# The shop holds more than these, and each further `@Concept` is told at the
# test that reads it. Staging, at the foot of this file, lists them all and
# writes the shop into a copy of the `@Grove`. The Fancy Gadget is renamed
# once, in a copy of its own, and each test that reads the rename reads
# that copy.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The shop is in the copy as Staging lists it, and the Fancy Gadget's rename
# ran to its end.
def test_the_shop_is_staged_and_the_rename_runs(shop: Path, the_rename: dict) -> None:
	assert _tracked(shop) == sorted(_SHOP)
	assert the_rename["operations_executed"]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# rename
#
# We rename the Fancy Gadget to Deluxe Gadget, and ask for each `@Concept`
# under it to follow...


# ...and its folder, its `@Promise Facet` and the `@Mdai File Title` of the `@Promise Facet` take the new name.
def test_renaming_a_concept_changes_its_folder_its_promise_facet_and_its_title(renamed_shop: Path) -> None:
	assert not (renamed_shop / _GADGET).exists()
	assert _text(renamed_shop / _DELUXE / "Deluxe Gadget.mdai").startswith("# Deluxe Gadget\n")


#     ...And so does each file of it named for it: its `@Skill`, with the
#        `@Mdai File Title` of the `@Skill`, and its `@Py Module`.
def test_each_file_named_for_the_concept_takes_the_new_name(renamed_shop: Path) -> None:
	assert _text(renamed_shop / _DELUXE / "Deluxe Gadget Skill.mdai") == "# Deluxe Gadget Skill\n"
	py_module = f"{_GADGET}/Fancy Gadget Py Module.py"
	assert _text(renamed_shop / _DELUXE / "Deluxe Gadget Py Module.py") == _SHOP[py_module]


#     ...And a file of it that is not named for it keeps its name: its
#        README, and the leaflet, whose name only begins with the same
#        letters.
def test_a_file_not_named_for_the_concept_keeps_its_name(renamed_shop: Path) -> None:
	for name in ("README.md", "Fancy Gadgets Leaflet.md"):
		assert _text(renamed_shop / _DELUXE / name) == _SHOP[f"{_GADGET}/{name}"]


#     ...And each `@Concept` under it that begins with the word replaced takes
#        the new word. Fancy becomes Deluxe, so the Guide and the Prototype
#        follow, and so does the Wrapping, which shares that word alone.
def test_each_concept_under_it_that_begins_with_the_replaced_word_follows(renamed_shop: Path) -> None:
	for promise_facet in (
		"Subconcepts/Deluxe Gadget Guide/Deluxe Gadget Guide.mdai",
		"Subconcepts/Deluxe Wrapping/Deluxe Wrapping.mdai",
		"Instances/Deluxe Gadget Prototype/Deluxe Gadget Prototype.mdai",
	):
		assert _text(renamed_shop / _DELUXE / promise_facet) == f"# {Path(promise_facet).stem}\n"
	assert (renamed_shop / _DELUXE / "Subconcepts/Deluxe Gadget Guide/Deluxe Gadget Guide Py Module.py").is_file()


#     ...And a `@Concept` under it that begins otherwise keeps its name: the
#        `@Workflow`, which holds the words in its middle, and the Fancypants
#        Edition, which only begins with the same letters. No file of the
#        shop is left under an old name, and none is lost.
def test_a_concept_under_it_that_begins_otherwise_keeps_its_name(renamed_shop: Path) -> None:
	for promise_facet in (
		"Workflows/Build a Fancy Gadget/Build a Fancy Gadget.mdai",
		"Variants/Fancypants Edition/Fancypants Edition.mdai",
	):
		assert _text(renamed_shop / _DELUXE / promise_facet) == _SHOP[f"{_GADGET}/{promise_facet}"]
	assert _tracked(renamed_shop) == sorted(_RENAMED.get(path, path) for path in _SHOP)


#     ...And a `@Concept` beside it keeps its name, though it begins with the
#        Gadget's whole name: only what is filed under the Gadget follows.
#        The Stand stays the Fancy Gadget Stand, and the `@Concept Reference`
#        in it follows.
def test_a_concept_beside_it_keeps_its_name(renamed_shop: Path) -> None:
	assert _text(renamed_shop / _STAND) == _mdai("Fancy Gadget Stand", body="Holds one `@Deluxe Gadget`.")


#     ...And each `@Concept Reference` to what was renamed follows it: the
#        one in the shop to the Gadget, and each in the Gadget to its Guide
#        and to itself.
def test_each_concept_reference_to_what_was_renamed_follows_it(renamed_shop: Path) -> None:
	assert _text(renamed_shop / "Gadget Shop.mdai") == _mdai("Gadget Shop", body="Sells each `@Deluxe Gadget`.")
	assert _text(renamed_shop / _DELUXE / "Deluxe Gadget.mdai") == _mdai(
		"Deluxe Gadget",
		body="Read `@Deluxe Gadget Guide` before the first use of a `@Deluxe Gadget`.",
	)


#     ...And each file and each folder that takes a name is moved by a
#        commit of its own, and nothing is left for us to commit. That is
#        eleven moves: three files and a folder for the Gadget, two files
#        and a folder for the Guide, and a file and a folder each for the
#        Wrapping and the Prototype.
def test_each_move_of_a_rename_is_a_commit_of_its_own(renamed_shop: Path, the_rename: dict) -> None:
	assert the_rename["operations_planned"] == 11
	assert the_rename["operations_executed"] == 11
	commits = _commits_after_the_first(renamed_shop)
	assert sum(title.startswith("@Move Files") for title in commits) == the_rename["operations_executed"]
	assert len(commits) == the_rename["operations_executed"]
	assert _uncommitted(renamed_shop) == ""


#     ...And the next reading of the shop's definition gives the new name.
def test_the_next_reading_names_the_concept_as_it_is_now(renamed_shop: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", _grove(renamed_shop))
	definitions = system_probe_py_module.probe_system(
		facet=["promise_facet"], concept_kind=["instance"], parent_concept="Cultivar", read="definition",
	)
	assert definitions["Gadget Shop"] == "Sells each `@Deluxe Gadget`."


#     ...And the result says what was renamed and to what, that each
#        `@Concept` under it was asked to follow, and gives each move in the
#        order it was made. The `@Promise Facet` of the Gadget is the move before
#        the last, which rewrote its `@Mdai File Title`, and its folder is the last.
#        Each programmatic name rewritten is counted move by move and in
#        all.
def test_the_result_says_what_was_renamed_and_each_move_made(the_rename: dict) -> None:
	assert {key: the_rename[key] for key in ("old_path", "new_name", "recursive")} == {
		"old_path": _at(_GADGET),
		"new_name": "Deluxe Gadget",
		"recursive": True,
	}
	moves = the_rename["operations"]
	assert (moves[-1]["old"], moves[-1]["new"]) == (_at(_GADGET), _at(_DELUXE))
	assert [move["h1_rewritten"] for move in moves[-2:]] == [True, False]
	assert (
		the_rename["total_programmatic_names_rewritten"]
		== sum(move["programmatic_names_rewritten"] for move in moves)
		> 0
	)


#     ...And the result gives each file to look at by the path it has once
#        the rename is done. The `@Promise Facet` of the Gadget was rewritten twice,
#        once when its Guide was renamed and once when it was, and both
#        counts sit under the one path it ends at. The Stand, which did not
#        move, keeps the path it had.
def test_the_result_gives_each_file_by_the_path_it_ends_at(the_rename: dict) -> None:
	counts = the_rename["concept_rewrites"]
	assert {path: counts[_at(path)] for path in _in_the_shop(counts)} == {
		"Gadget Shop.mdai": {"concept_reference": 1},
		_STAND: {"concept_reference": 1},
		f"{_DELUXE}/Deluxe Gadget.mdai": {"concept_reference": 2},
	}
	assert the_rename["total_concept_references_rewritten"] == sum(count["concept_reference"] for count in counts.values())


# ...But the shop already has a `@Concept` of the new name beside it: the
# Backroom Widget. The Gadget's folder is the last thing to move, so each
# new path is checked before the first, and nothing is moved.
def test_a_new_name_already_taken_is_refused_before_the_first_move(shop: Path) -> None:
	with _refused(shop, reason="new path already exists, so nothing was moved: .+/Subconcepts/Backroom Widget$"):
		rename_a_concept_py_module.rename(old_path=_at(_GADGET), new_name="Backroom Widget")


# ...But the shopkeeper is halfway through an edit to the Fancy Gadget
# Stand, which names the Gadget. A move late in the rename would commit it,
# so the whole run is checked before the first move, and nothing is moved.
def test_an_uncommitted_edit_the_rename_would_commit_is_refused_before_the_first_move(fresh_shop: Path) -> None:
	_write(fresh_shop / _STAND, text=_SHOP[_STAND] + "Painted red")
	with _refused(fresh_shop, reason=f"uncommitted changes .+, so nothing was moved.+: {_at(_STAND)}$"):
		rename_a_concept_py_module.rename(old_path=_at(_GADGET), new_name="Deluxe Gadget", recursive=True)


# The application keeps the shopkeeper's display choices. One of them
# names the window whose display has moved to the back of the shop.
def test_the_application_can_rename_a_window_and_its_link_in_private_history(fresh_shop: Path) -> None:
	def order_for(window: str) -> str:
		return _mdai("Display Order", body=f"See `@{window}`.")

	grove = _grove(fresh_shop)
	old = "Artifacts/Front Window/Front Window.mdai"
	new = "Artifacts/Back Window/Back Window.mdai"
	order = "Artifacts/Display Order/Display Order.mdai"
	_write(grove / old, text=_mdai("Front Window"))
	_write(grove / order, text=order_for("Front Window"))
	artifact_history_py_module.commit_paths([old, order], message="Set up the display")
	head = version_control_py_module.current_commit()

	rename_a_concept_py_module.rename(old_path="Artifacts/Front Window", new_name="Back Window")
	view = artifact_history_py_module.snapshot()
	assert view.read_text(old) is None and not (grove / "Artifacts/Front Window").exists()
	assert view.read_text(new) == _text(grove / new) == _mdai("Back Window")
	assert view.read_text(order) == _text(grove / order) == order_for("Back Window")
	assert version_control_py_module.current_commit() == head


# plan_rename
#
# We ask what a rename would move, and nothing moves...


# ...for the Fancy Gadget alone. The plan moves each file of it named for
# it, then its folder, and nothing filed under it.
def test_a_plan_for_one_concept_moves_its_own_files_and_then_its_folder(shop: Path) -> None:
	with _nothing_moved(shop):
		plan = rename_a_concept_py_module.plan_rename(old_path=_at(_GADGET), new_name="Deluxe Gadget")
	assert {key: plan[key] for key in ("old_path", "new_name", "recursive")} == {
		"old_path": _at(_GADGET),
		"new_name": "Deluxe Gadget",
		"recursive": False,
	}
	assert _names(plan) == {
		"Fancy Gadget.mdai": "Deluxe Gadget.mdai",
		"Fancy Gadget Skill.mdai": "Deluxe Gadget Skill.mdai",
		"Fancy Gadget Py Module.py": "Deluxe Gadget Py Module.py",
		"Fancy Gadget": "Deluxe Gadget",
	}
	assert plan["operations"][-1] == (_at(_GADGET), _at(_DELUXE))


# ...for a `@Concept` and each one under it, where the words replaced are not
# the leading ones.


#     ...The Backroom Widget becomes the Widget. The new name is the end of
#        the old one, so only what begins with the whole old name follows:
#        its Ledger does, and the Backroom Shelf does not.
def test_a_new_name_that_drops_a_word_carries_what_begins_with_the_whole_old_name(shop: Path) -> None:
	plan = rename_a_concept_py_module.plan_rename(
		old_path=_at("Subconcepts/Backroom Widget"), new_name="Widget", recursive=True
	)
	assert _names(plan)["Backroom Widget Ledger"] == "Widget Ledger"
	assert "Backroom Shelf" not in _names(plan)


#     ...The Loyalty Card becomes the Gold Loyalty Card. The old name is the
#        end of the new one, and its Stamp still follows.
def test_a_new_name_that_gains_a_word_carries_what_begins_with_the_old_name(shop: Path) -> None:
	plan = rename_a_concept_py_module.plan_rename(
		old_path=_at("Subconcepts/Loyalty Card"), new_name="Gold Loyalty Card", recursive=True
	)
	assert _names(plan)["Loyalty Card Stamp"] == "Gold Loyalty Card Stamp"


#     ...GadgetCare becomes GizmoCare. Each name is one word, so the whole
#        word is replaced: its Terms follow, and the Gadget Crate, which
#        shares only its first letters, does not.
def test_a_name_of_one_word_is_replaced_whole(shop: Path) -> None:
	plan = rename_a_concept_py_module.plan_rename(
		old_path=_at("Subconcepts/GadgetCare"), new_name="GizmoCare", recursive=True
	)
	assert _names(plan)["GadgetCare Terms"] == "GizmoCare Terms"
	assert "Gadget Crate" not in _names(plan)


# ...But the new name is no `@Concept - Name`, so there is no plan. The
# names that are refused are told under `validate_new_name` below.
def test_a_plan_checks_the_new_name(shop: Path) -> None:
	with _refused(shop, reason="must not contain a hyphen"):
		rename_a_concept_py_module.plan_rename(old_path=_at(_GADGET), new_name="Deluxe-Gadget")


# ...But the new name is already the `@Concept - Name`.
def test_the_name_a_concept_already_has_is_refused(shop: Path) -> None:
	with _refused(shop, reason="new_name matches the current folder name"):
		rename_a_concept_py_module.plan_rename(old_path=_at(_GADGET), new_name="Fancy Gadget")


# ...But the path we give leaves the `@Grove`.
def test_a_path_from_outside_the_grove_is_refused(shop: Path) -> None:
	with _refused(shop, reason="old_path is outside the `@Grove`"):
		rename_a_concept_py_module.plan_rename(old_path="../Fancy Gadget", new_name="Deluxe Gadget")


# ...But no `@Concept` sits at the path we give: Customer Complaints is a file
# at the shop's root, where no `@Concept` is filed. What else is no `@Concept` to
# rename is for `@Concept Py Module` to hold.
def test_a_path_that_names_no_concept_is_refused(shop: Path) -> None:
	with _refused(shop, reason="target file belongs to the `@Concept - Folder` it sits in"):
		rename_a_concept_py_module.plan_rename(old_path=_at("Customer Complaints.mdai"), new_name="Customer Feedback")


# validate_new_name
#
# We check a name before anything is planned...


# ...and one of letters, digits and spaces passes, with an apostrophe or a
# comma inside it.
def test_a_name_may_hold_an_apostrophe_and_a_comma() -> None:
	rename_a_concept_py_module.validate_new_name("Fancy Gadget's Box, Size 2")


# ...But it is no `@Concept - Name`.
#
#     ...Because it is blank.
#     ...Because it holds a slash, either way round, and so is a path.
#     ...Because it ends in the extension of a file.
#     ...Because it holds a hyphen, which a `@Concept Reference` reads as the
#        start of an `@Mdai Heading`.
#     ...Because it begins with an at sign, or holds a mark no name does.
@pytest.mark.parametrize(
	("name", "reason"),
	[
		("", "new_name is empty"),
		("Deluxe/Gadget", "no slashes"),
		("Deluxe\\Gadget", "no slashes"),
		("Deluxe Gadget.mdai", "no extension"),
		("Deluxe Gadget.py", "no extension"),
		("Deluxe-Gadget", "must not contain a hyphen"),
		("Deluxe - Gadget", "must not contain a hyphen"),
		("@Deluxe Gadget", "must be letters, digits, spaces"),
		("Deluxe Gadget.ts", "must be letters, digits, spaces"),
		("Deluxe Gadget!", "must be letters, digits, spaces"),
	],
)
def test_a_name_that_is_no_concept_name_is_refused(name: str, reason: str) -> None:
	with pytest.raises(ValueError, match=reason):
		rename_a_concept_py_module.validate_new_name(name)


# execute_rename
#
# We run a plan...


# ...But a move is refused on the way. The plan renames the `@Promise Facet` of the
# Backroom Shelf and then its `@Skill`, which the shop never wrote. The
# first move is made and stays made, the refusal names the second, and each
# is told on stderr as it happens.
def test_a_refused_move_stops_the_run_and_the_moves_before_it_stay_made(
	fresh_shop: Path,
	capsys: pytest.CaptureFixture[str],
) -> None:
	shelf = "Subconcepts/Backroom Widget/Subconcepts/Backroom Shelf"
	plan = {
		"old_path": _at(shelf),
		"new_name": "Backroom Rack",
		"recursive": False,
		"operations": [
			(_at(f"{shelf}/Backroom Shelf.mdai"), _at(f"{shelf}/Backroom Rack.mdai")),
			(_at(f"{shelf}/Backroom Shelf Skill.mdai"), _at(f"{shelf}/Backroom Rack Skill.mdai")),
		],
	}

	with pytest.raises(ValueError, match="rename stopped at .+/Backroom Shelf Skill.mdai → .+/Backroom Rack Skill.mdai: old_path not found"):
		rename_a_concept_py_module.execute_rename(plan)

	assert _text(fresh_shop / shelf / "Backroom Rack.mdai") == "# Backroom Rack\n"
	assert sum(title.startswith("@Move Files") for title in _commits_after_the_first(fresh_shop)) == 1
	told = capsys.readouterr().err
	assert "moved (1/2)" in told
	assert "failed (2/2)" in told


# enumerate_recursive_operations
#
# We ask for the moves of a rename that carries each `@Concept` under it...


# ...and get the ones the Fancy Gadget's rename made, in the order it made
# them: what is filed deepest first, so no move finds its folder renamed.
def test_the_moves_of_a_recursive_rename_are_listed_deepest_first(shop: Path, the_rename: dict) -> None:
	moves = rename_a_concept_py_module.enumerate_recursive_operations(shop / _GADGET, new_name="Deluxe Gadget")
	assert moves == [(move["old"], move["new"]) for move in the_rename["operations"]]


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None. Each internal is reached through a plan or a rename above.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None. `@Rename a Concept Py Module` makes room for no other `@Concept`: each
# one its code names, it is built from.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_SHOP_ROOT = "Subconcepts/Cultivar/Instances/Gadget Shop"

# The `@Concept` that is renamed, before and after, by its path under the
# shop's root.
_GADGET = "Subconcepts/Fancy Gadget"
_DELUXE = "Subconcepts/Deluxe Gadget"

# The `@Concept` filed beside it, whose name begins with the Gadget's.
_STAND = "Subconcepts/Fancy Gadget Stand/Fancy Gadget Stand.mdai"


# An .mdai file: its `@Mdai File Title`, and a line under it when it has one.
def _mdai(mdai_file_title: str, *, body: str = "") -> str:
	return f"# {mdai_file_title}\n\n{body}\n" if body else f"# {mdai_file_title}\n"


# Each file the shop has committed, by its path under the shop's root, with
# what it says.
_SHOP: dict[str, str] = {
	"Gadget Shop.mdai": _mdai("Gadget Shop", body="Sells each `@Fancy Gadget`."),
	"Customer Complaints.mdai": _mdai("Customer Complaints"),
	# The Fancy Gadget, and each file of its own.
	f"{_GADGET}/Fancy Gadget.mdai": _mdai(
		"Fancy Gadget",
		body="Read `@Fancy Gadget Guide` before the first use of a `@Fancy Gadget`.",
	),
	f"{_GADGET}/Fancy Gadget Skill.mdai": _mdai("Fancy Gadget Skill"),
	f"{_GADGET}/Fancy Gadget Py Module.py": (
		"def price() -> int:\n"
		"\treturn 9\n"
	),
	f"{_GADGET}/README.md": "How the gadget is boxed.\n",
	f"{_GADGET}/Fancy Gadgets Leaflet.md": "Two for one, this week.\n",
	# Each `@Concept` filed under the Fancy Gadget.
	f"{_GADGET}/Subconcepts/Fancy Gadget Guide/Fancy Gadget Guide.mdai": _mdai("Fancy Gadget Guide"),
	f"{_GADGET}/Subconcepts/Fancy Gadget Guide/Fancy Gadget Guide Py Module.py": (
		"import fancy_gadget_py_module\n"
		"\n"
		"\n"
		"def pages() -> int:\n"
		"\treturn fancy_gadget_py_module.price()\n"
	),
	f"{_GADGET}/Subconcepts/Fancy Wrapping/Fancy Wrapping.mdai": _mdai("Fancy Wrapping"),
	f"{_GADGET}/Instances/Fancy Gadget Prototype/Fancy Gadget Prototype.mdai": _mdai("Fancy Gadget Prototype"),
	f"{_GADGET}/Workflows/Build a Fancy Gadget/Build a Fancy Gadget.mdai": _mdai("Build a Fancy Gadget"),
	f"{_GADGET}/Variants/Fancypants Edition/Fancypants Edition.mdai": _mdai("Fancypants Edition"),
	_STAND: _mdai("Fancy Gadget Stand", body="Holds one `@Fancy Gadget`."),
	# What else the shop might rename, each with what is filed under it.
	"Subconcepts/Backroom Widget/Backroom Widget.mdai": _mdai("Backroom Widget"),
	"Subconcepts/Backroom Widget/Subconcepts/Backroom Widget Ledger/Backroom Widget Ledger.mdai": _mdai("Backroom Widget Ledger"),
	"Subconcepts/Backroom Widget/Subconcepts/Backroom Shelf/Backroom Shelf.mdai": _mdai("Backroom Shelf"),
	"Subconcepts/Loyalty Card/Loyalty Card.mdai": _mdai("Loyalty Card"),
	"Subconcepts/Loyalty Card/Subconcepts/Loyalty Card Stamp/Loyalty Card Stamp.mdai": _mdai("Loyalty Card Stamp"),
	"Subconcepts/GadgetCare/GadgetCare.mdai": _mdai("GadgetCare"),
	"Subconcepts/GadgetCare/Subconcepts/GadgetCare Terms/GadgetCare Terms.mdai": _mdai("GadgetCare Terms"),
	"Subconcepts/GadgetCare/Subconcepts/Gadget Crate/Gadget Crate.mdai": _mdai("Gadget Crate"),
}

# Each file the Fancy Gadget's rename moves, with the path it ends at.
_RENAMED: dict[str, str] = {
	f"{_GADGET}/Fancy Gadget.mdai": f"{_DELUXE}/Deluxe Gadget.mdai",
	f"{_GADGET}/Fancy Gadget Skill.mdai": f"{_DELUXE}/Deluxe Gadget Skill.mdai",
	f"{_GADGET}/Fancy Gadget Py Module.py": f"{_DELUXE}/Deluxe Gadget Py Module.py",
	f"{_GADGET}/README.md": f"{_DELUXE}/README.md",
	f"{_GADGET}/Fancy Gadgets Leaflet.md": f"{_DELUXE}/Fancy Gadgets Leaflet.md",
	f"{_GADGET}/Subconcepts/Fancy Gadget Guide/Fancy Gadget Guide.mdai": (
		f"{_DELUXE}/Subconcepts/Deluxe Gadget Guide/Deluxe Gadget Guide.mdai"
	),
	f"{_GADGET}/Subconcepts/Fancy Gadget Guide/Fancy Gadget Guide Py Module.py": (
		f"{_DELUXE}/Subconcepts/Deluxe Gadget Guide/Deluxe Gadget Guide Py Module.py"
	),
	f"{_GADGET}/Subconcepts/Fancy Wrapping/Fancy Wrapping.mdai": f"{_DELUXE}/Subconcepts/Deluxe Wrapping/Deluxe Wrapping.mdai",
	f"{_GADGET}/Instances/Fancy Gadget Prototype/Fancy Gadget Prototype.mdai": (
		f"{_DELUXE}/Instances/Deluxe Gadget Prototype/Deluxe Gadget Prototype.mdai"
	),
	f"{_GADGET}/Workflows/Build a Fancy Gadget/Build a Fancy Gadget.mdai": (
		f"{_DELUXE}/Workflows/Build a Fancy Gadget/Build a Fancy Gadget.mdai"
	),
	f"{_GADGET}/Variants/Fancypants Edition/Fancypants Edition.mdai": (
		f"{_DELUXE}/Variants/Fancypants Edition/Fancypants Edition.mdai"
	),
}


# A path under the shop's root, as `plan_rename` takes one: from the `@Grove` `@Folder - Root`.
def _at(path: str) -> str:
	return f"{_SHOP_ROOT}/{path}"


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes(text.encode("utf-8"))


# What a file says, byte for byte.
def _text(path: Path) -> str:
	return path.read_bytes().decode("utf-8")


# The shop as the Scenario tells it, written into one copy of the `@Grove` and
# committed there. No test changes this copy: a plan and a refusal read it,
# and each test that renames something copies it.
@pytest.fixture(scope="module")
def shop(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("shop")) as grove:
		for path, text in _SHOP.items():
			_write(grove / _SHOP_ROOT / path, text=text)
		version_control_py_module.commit_paths(["."], message="The shop opens", root=grove)
		yield grove / _SHOP_ROOT


# The shop in a copy of its own, for the one test that changes it.
# `test_grove` copies what the `@Grove` tracks, and the `@Grove` is the shared
# copy while `shop` is open, so the shop is already committed in this one.
@pytest.fixture
def fresh_shop(shop: Path, test_grove: Path) -> Path:
	return test_grove / _SHOP_ROOT


# The Fancy Gadget renamed once, with each `@Concept` under it, in a copy of
# its own, for each test that reads what the rename left. The copy stops
# being the `@Grove` once the rename is made, and its files stay to be read.
@pytest.fixture(scope="module")
def _the_rename_made_once(
	shop: Path,
	open_test_grove,
	tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, dict]:
	with open_test_grove(tmp_path_factory.mktemp("rename")) as grove:
		result = rename_a_concept_py_module.rename(old_path=_at(_GADGET), new_name="Deluxe Gadget", recursive=True)
	return grove / _SHOP_ROOT, result


# The shop's root in the copy the Fancy Gadget was renamed in.
@pytest.fixture(scope="module")
def renamed_shop(_the_rename_made_once: tuple[Path, dict]) -> Path:
	return _the_rename_made_once[0]


# What `rename` returned for that rename.
@pytest.fixture(scope="module")
def the_rename(_the_rename_made_once: tuple[Path, dict]) -> dict:
	return _the_rename_made_once[1]


# What a plan renames: each file or folder it moves, by its name, with the
# name it is given.
def _names(plan: dict) -> dict[str, str]:
	return {Path(old).name: Path(new).name for old, new in plan["operations"]}


# The copy of the `@Grove` a shop was written into.
def _grove(shop: Path) -> Path:
	return shop.parents[len(Path(py_bootstrap.CULTIVAR_INSTANCES).parts)]


# Each file of the shop under version control, by its path under the shop's root.
def _tracked(shop: Path) -> list[str]:
	return _in_the_shop(version_control_py_module.tracked_paths(root=_grove(shop)))


# The copy holds each file the `@Grove` tracks, this one among them, and a
# rename rewrites whichever of them names what was renamed. A test reads
# what it wrote, so a list of the paths of the `@Grove` is cut down to the shop's,
# each by its path under the shop's root.
def _in_the_shop(paths: Iterable[str]) -> list[str]:
	root = f"{_SHOP_ROOT}/"
	return sorted(path.removeprefix(root) for path in paths if path.startswith(root))


# The last commit, by id and title.
def _last_commit(shop: Path) -> str:
	root = _grove(shop)
	head = version_control_py_module.current_commit(root=root)
	last = version_control_py_module.commits(since=None, until=head, root=root)[0]
	return f"{last['commit']} {last['title']}\n"


# The message of each commit made in a copy after its first, which holds
# the `@Grove` as it was copied.
def _commits_after_the_first(shop: Path) -> list[str]:
	root = _grove(shop)
	head = version_control_py_module.current_commit(root=root)
	return [commit["title"] for commit in version_control_py_module.commits(since=None, until=head, root=root)][:-1]


# Nothing remains uncommitted once a rename has committed all it did.
def _uncommitted(shop: Path) -> str:
	return version_control_py_module.describe_uncommitted(root=_grove(shop))


# Nothing was moved, added or committed inside the block.
@contextmanager
def _nothing_moved(shop: Path) -> Iterator[None]:
	before = (_last_commit(shop), _uncommitted(shop))
	yield
	assert (_last_commit(shop), _uncommitted(shop)) == before


# A refusal: the call inside the block raises ValueError for this reason,
# and nothing was moved on the way to it.
@contextmanager
def _refused(shop: Path, *, reason: str) -> Iterator[None]:
	with _nothing_moved(shop), pytest.raises(ValueError, match=reason):
		yield
