import json
import subprocess
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

import py_bootstrap

import artifact_history_py_module
import concept_py_module
import grove_version_control_py_module
import move_files_py_module
import py_lib_py_module
import ts_module_py_module
import version_control_merge_py_module
import version_control_py_module
import version_control_worktree_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A shop makes and sells Fancy Gadgets, and relies on a Backroom Widget to
# keep things moving. The shop is one `@Cultivar`, Gadget Shop. Today it tidies
# up, and each test below reads what one move left behind.
#
# Fancy Gadget is what the shop sells. A `@Workflow`, Build a Fancy Gadget,
# holds the instructions, and files all over the shop name it. The shop
# renames it Assemble a Fancy Gadget.
#
# Backroom Widget keeps track of inventory, in a `@Py Module` that the Cash
# Register and the Sales Digest import.
#
# Customer Complaints sits at the shop's root, incorrectly, since nobody
# knew where else to put it. It moves into a `@Concept - Folder`.
#
# The shop holds more than these three, and each further file is told at
# the test that reads it. Staging, at the foot of this file, lists them all
# and writes the shop into a copy of the `@Grove`. A test that moves something
# takes a copy of its own, so each one starts from the shop as told here.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The shop is in the copy as Staging lists it, and a file of it moves.
def test_the_shop_is_staged_and_a_file_of_it_moves(shop: Path, complaints_move: tuple[Path, dict]) -> None:
	assert _tracked(shop) == sorted(_SHOP)
	_, payload = complaints_move
	assert payload["committed"]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# perform_move
#
# We move a file of the shop...


# ...Customer Complaints, out of the shop's root and into a folder made for it.
def test_a_moved_file_is_committed_at_its_new_path(complaints_move: tuple[Path, dict]) -> None:
	root, payload = complaints_move
	assert not (root / "Customer Complaints.mdai").exists()
	moved = root / "Subconcepts/Customer Complaints/Customer Complaints.mdai"
	assert _text(moved) == _SHOP["Customer Complaints.mdai"]
	assert _last_commit(root) == f"{payload['committed']} @Move Files: @Customer Complaints\n"
	assert _uncommitted(root) == ""


#     ...And its name did not change, so nothing that names it is rewritten, and the statistics say so.
def test_a_move_that_keeps_the_files_name_rewrites_nothing(complaints_move: tuple[Path, dict]) -> None:
	root, payload = complaints_move
	assert _text(root / "Gadget Shop.mdai") == _SHOP["Gadget Shop.mdai"]
	assert payload == {
		"old_path": _at("Customer Complaints.mdai"),
		"new_path": _at("Subconcepts/Customer Complaints/Customer Complaints.mdai"),
		"files_in_mapping": 1,
		"concept_rewrites": {},
		"total_concept_references_rewritten": 0,
		"programmatic_rewrites": {},
		"total_programmatic_names_rewritten": 0,
		"asset_rewrites": {},
		"total_asset_rows_rewritten": 0,
		"h1_rewritten": False,
		"committed": version_control_py_module.current_commit(root=_grove(root)),
	}


#     ...And a note made a moment ago, which git has never seen, moves as any
#        other file does. It is still for whoever wrote it to commit, so it
#        stays uncommitted at its new path.
def test_a_file_git_has_never_seen_moves_and_stays_uncommitted(fresh_shop: Path) -> None:
	_write(fresh_shop / "Subconcepts/Backroom Widget/Restock Ideas Scratch.mdai", text=_mdai("Restock Ideas Scratch"))
	move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Backroom Widget/Restock Ideas Scratch.mdai"),
		new_path=_at("Subconcepts/Cash Register/Restock Ideas Scratch.mdai"),
	)
	assert (fresh_shop / "Subconcepts/Cash Register/Restock Ideas Scratch.mdai").is_file()
	assert _uncommitted(fresh_shop) == f"?? {_at('Subconcepts/Cash Register/Restock Ideas Scratch.mdai')}"


# ...But nothing can be moved from the path we give.


#     ...Because we left the s off Complaints, and nothing sits there.
def test_a_path_nothing_sits_at_is_refused(shop: Path) -> None:
	with _refused(shop, reason="old_path not found"):
		move_files_py_module.perform_move(
			old_path=_at("Customer Complaint.mdai"),
			new_path=_at("Subconcepts/Customer Complaint.mdai"),
		)


#     ...Because it is outside the `@Grove`.
def test_a_path_from_outside_the_grove_is_refused(shop: Path) -> None:
	with _refused(shop, reason="old_path is outside the `@Grove`"):
		move_files_py_module.perform_move(
			old_path="../Customer Complaints.mdai",
			new_path=_at("Customer Complaints.mdai"),
		)


# ...But nothing can be moved to the path we give.


#     ...Because it is the path the file already has.
def test_the_path_a_file_already_has_is_refused(shop: Path) -> None:
	with _refused(shop, reason="old_path and new_path are the same"):
		move_files_py_module.perform_move(
			old_path=_at("Customer Complaints.mdai"),
			new_path=_at("Customer Complaints.mdai"),
		)


#     ...Because a file already sits there: the shop's Returns Policy.
def test_a_path_something_already_sits_at_is_refused(shop: Path) -> None:
	with _refused(shop, reason="new_path already exists"):
		move_files_py_module.perform_move(
			old_path=_at("Customer Complaints.mdai"),
			new_path=_at("Subconcepts/Returns Policy/Returns Policy.mdai"),
		)


#     ...Because we named the folder to move it into, and not the path it ends up at.
def test_a_folder_to_move_into_is_refused_as_a_new_path(shop: Path) -> None:
	with _refused(shop, reason="new_path already exists"):
		move_files_py_module.perform_move(
			old_path=_at("Customer Complaints.mdai"),
			new_path=_at("Subconcepts/Returns Policy"),
		)


#     ...Because the folder it moves into was never made.
def test_a_path_whose_parent_folder_is_missing_is_refused(shop: Path) -> None:
	with _refused(shop, reason="parent of new_path does not exist"):
		move_files_py_module.perform_move(
			old_path=_at("Customer Complaints.mdai"),
			new_path=_at("Subconcepts/Customer Complaints/Customer Complaints.mdai"),
		)


#     ...Because it is outside the `@Grove`.
def test_a_path_to_outside_the_grove_is_refused(shop: Path) -> None:
	with _refused(shop, reason="new_path is outside the `@Grove`"):
		move_files_py_module.perform_move(
			old_path=_at("Customer Complaints.mdai"),
			new_path="../Customer Complaints.mdai",
		)


#     ...Because it is inside the folder being moved: the Fancy Gadget, into its own Subconcepts.
def test_a_path_inside_the_folder_being_moved_is_refused(shop: Path) -> None:
	with _refused(shop, reason="new_path is inside old_path"):
		move_files_py_module.perform_move(
			old_path=_at("Subconcepts/Fancy Gadget"),
			new_path=_at("Subconcepts/Fancy Gadget/Subconcepts/Fancy Gadget"),
		)


# ...But a merge is open in the folder, and the commit a move ends on would be refused.
#
# An open merge holds up every move, so this case takes a copy of its own.
def test_a_move_during_a_merge_is_refused_before_anything_moves(fresh_shop: Path) -> None:
	(fresh_shop / "Subconcepts/Customer Complaints").mkdir()
	_open_a_merge(fresh_shop)
	with _refused(fresh_shop, reason="a merge is open"):
		move_files_py_module.perform_move(
			old_path=_at("Customer Complaints.mdai"),
			new_path=_at("Subconcepts/Customer Complaints/Customer Complaints.mdai"),
		)


# ...But the shopkeeper is halfway through an edit in a file the move would
# commit. The commit would carry their unfinished work into history, so
# nothing moves, and the refusal names the file for them to commit first.
# Each case takes a copy of its own.


#     ...The Fancy Gadget's `@Promise Facet` names the `@Workflow` we rename, and its edit is half made.
def test_an_uncommitted_edit_in_a_file_the_move_rewrites_is_refused(fresh_shop: Path) -> None:
	promise_facet = "Subconcepts/Fancy Gadget/Fancy Gadget.mdai"
	_write(fresh_shop / promise_facet, text=_SHOP[promise_facet] + "Now in blue")
	with _refused(fresh_shop, reason=f"uncommitted changes .+: {_at(promise_facet)}$"):
		move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))
	assert _text(fresh_shop / promise_facet) == _SHOP[promise_facet] + "Now in blue"


#     ...The file we move is the one being edited: Customer Complaints.
def test_an_uncommitted_edit_in_the_file_that_moves_is_refused(fresh_shop: Path) -> None:
	_write(fresh_shop / "Customer Complaints.mdai", text=_SHOP["Customer Complaints.mdai"] + "And kindly")
	(fresh_shop / "Subconcepts/Customer Complaints").mkdir()
	with _refused(fresh_shop, reason="uncommitted changes .+: .+/Customer Complaints.mdai$"):
		move_files_py_module.perform_move(
			old_path=_at("Customer Complaints.mdai"),
			new_path=_at("Subconcepts/Customer Complaints/Customer Complaints.mdai"),
		)


#     ...A file inside the folder we move is being edited: the Sales Digest's `@Skill`.
def test_an_uncommitted_edit_inside_the_folder_that_moves_is_refused(fresh_shop: Path) -> None:
	skill = "Subconcepts/Sales Digest/Sales Digest Skill.mdai"
	_write(fresh_shop / skill, text=_SHOP[skill] + "Weekly")
	(fresh_shop / "Subconcepts/Fancy Gadget/Subconcepts").mkdir()
	with _refused(fresh_shop, reason=f"uncommitted changes .+: {_at(skill)}$"):
		move_files_py_module.perform_move(
			old_path=_at("Subconcepts/Sales Digest"),
			new_path=_at("Subconcepts/Fancy Gadget/Subconcepts/Sales Digest"),
		)


#     ...The author has already prepared the edit for a commit in the Fancy Gadget's `@Ts Module`, which names the `@Workflow`.
def test_an_edit_held_by_add_in_a_file_the_move_rewrites_is_refused(fresh_shop: Path) -> None:
	module = "Subconcepts/Fancy Gadget/Fancy Gadget Ts Module.ts"
	_write(fresh_shop / module, text=_SHOP[module] + "// In blue.\n")
	# Simulate an edit already prepared outside the workflow.
	subprocess.run(["git", "-C", str(_grove(fresh_shop)), "add", "--", _at(module)], check=True)
	with _refused(fresh_shop, reason=f"uncommitted changes .+: {_at(module)}$"):
		move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))


# We rename a file of the shop...
#
# ...its `@Workflow`, from Build a Fancy Gadget to Assemble a Fancy Gadget. The
# rename is made once, in Staging, and each test that takes `renamed_shop`
# reads what it left.


# ...and the file sits at its new name.
def test_a_renamed_file_sits_at_its_new_name(renamed_shop: Path) -> None:
	assert not (renamed_shop / _BUILD).exists()
	assert (renamed_shop / _ASSEMBLE).is_file()


#     ...And its `@Mdai File Title`, the first line of an .mdai file, is its new name.
def test_a_renamed_mdai_file_takes_its_new_name_as_its_mdai_file_title(renamed_shop: Path, the_rename: dict) -> None:
	assert _text(renamed_shop / _ASSEMBLE).startswith("# Assemble a Fancy Gadget\n")
	assert the_rename["h1_rewritten"] is True


#     ...But a page of the storefront, How It Is Made, carries the old name of the `@Workflow` as its own `@Mdai File Title`, and keeps it.
def test_an_mdai_file_title_another_file_shares_with_the_old_name_is_left(renamed_shop: Path) -> None:
	page = "Subconcepts/Storefront/How It Is Made.mdai"
	assert _text(renamed_shop / page) == _SHOP[page]


# ...and each `@Concept Reference` to it follows: in an .mdai file, the `@Promise Facet`
# of the Fancy Gadget, and in a code file, its `@Ts Module`. `@Concept Reference`
# says which code file can hold one.
@pytest.mark.parametrize(
	"path",
	["Subconcepts/Fancy Gadget/Fancy Gadget.mdai", "Subconcepts/Fancy Gadget/Fancy Gadget Ts Module.ts"],
)
def test_a_concept_reference_follows_the_rename_in_an_mdai_file_and_in_a_code_file(renamed_shop: Path, path: str) -> None:
	assert _text(renamed_shop / path) == _followed(_SHOP[path])


#     ...And the `@Workflow` names itself, so the `@Concept Reference` in it follows too.
def test_a_concept_reference_a_file_makes_to_itself_follows_its_own_rename(renamed_shop: Path) -> None:
	assert "Each step of `@Assemble a Fancy Gadget`" in _text(renamed_shop / _ASSEMBLE)


#     ...But the storefront's stock list is JSON and its README is Markdown, and no `@Concept Reference` is read in either.
@pytest.mark.parametrize("path", ["Subconcepts/Storefront/stock.json", "Subconcepts/Storefront/README.md"])
def test_a_concept_reference_in_json_or_markdown_is_left(renamed_shop: Path, path: str) -> None:
	assert _text(renamed_shop / path) == _SHOP[path]


# ...and each file it rewrites keeps the line endings it arrived with: a receipt saved with CRLF, a banner with CR.
@pytest.mark.parametrize("path", ["Subconcepts/Storefront/receipt.ts", "Subconcepts/Storefront/banner.js"])
def test_a_rewritten_code_file_keeps_its_line_endings(renamed_shop: Path, path: str) -> None:
	assert _text(renamed_shop / path) == _followed(_SHOP[path])


#     ...But an .mdai file is written with LF alone: the Old Notice arrived with CRLF.
def test_a_rewritten_mdai_file_is_written_with_lf_endings(renamed_shop: Path) -> None:
	notice = "Subconcepts/Storefront/Old Notice.mdai"
	assert "\r\n" in _SHOP[notice]
	assert _text(renamed_shop / notice) == _followed(_SHOP[notice]).replace("\r\n", "\n")


#     ...And the Closing Notice names nothing that moved, so it keeps its CRLF.
def test_a_file_the_rename_does_not_rewrite_keeps_its_bytes(renamed_shop: Path) -> None:
	notice = "Subconcepts/Storefront/Closing Notice.mdai"
	assert "\r\n" in _SHOP[notice]
	assert _text(renamed_shop / notice) == _SHOP[notice]


#     ...But an old flyer was saved in Latin-1 and cannot be read as text, so it is passed over.
def test_a_file_that_is_not_utf8_is_passed_over(renamed_shop: Path) -> None:
	flyer = "Subconcepts/Storefront/flyer.js"
	assert (renamed_shop / flyer).read_bytes() == _SHOP[flyer]


# ...and one commit holds the rename and each file it rewrote.
def test_the_commit_holds_the_rename_and_each_file_it_rewrote(renamed_shop: Path, the_rename: dict) -> None:
	commit = the_rename["committed"]
	root = _grove(renamed_shop)
	history = version_control_py_module.commits(since=None, until=commit, root=root)
	assert history[0] == (commit, "@Move Files: @Assemble a Fancy Gadget")
	held = version_control_py_module.changed_paths(old=history[1][0], new=commit, root=root)
	assert _in_the_shop(held) == sorted([_BUILD, _ASSEMBLE, *_NAME_THE_WORKFLOW])


#     ...But the shopkeeper was halfway through rewording the Returns Policy, and that edit is still theirs to commit.
def test_an_edit_someone_else_left_uncommitted_stays_uncommitted(renamed_shop: Path) -> None:
	assert _uncommitted(renamed_shop) == f" M {_at(_HALF_MADE_EDIT)}"


#     ...And a note git has never seen names the `@Workflow`. It follows the
#        rename, and stays uncommitted for whoever wrote it.
def test_a_file_git_has_never_seen_follows_the_rename_and_stays_uncommitted(fresh_shop: Path) -> None:
	note = "Subconcepts/Storefront/Window Ideas Scratch.mdai"
	text = _mdai("Window Ideas Scratch", body="Show `@Build a Fancy Gadget` in the window.")
	_write(fresh_shop / note, text=text)
	move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))
	assert _text(fresh_shop / note) == _followed(text)
	assert _uncommitted(fresh_shop) == f"?? {_at(note)}"


# ...and the statistics count each `@Concept Reference` that followed, file by file.
def test_the_statistics_count_each_concept_reference_that_followed(the_rename: dict) -> None:
	by_file = the_rename["concept_rewrites"]
	in_the_shop = {path: by_file[_at(path)]["concept_reference"] for path in _in_the_shop(by_file)}
	assert in_the_shop == {
		**{path: _SHOP[path].count("`@Build a Fancy Gadget`") for path in _NAME_THE_WORKFLOW},
		_ASSEMBLE: 1,
		_LAUNCH_NOTES: 1,
	}
	assert in_the_shop["Subconcepts/Storefront/storefront.toml"] == 2
	assert the_rename["total_concept_references_rewritten"] == sum(
		counts["concept_reference"] for counts in by_file.values()
	)
	assert the_rename["files_in_mapping"] == 1


# ...But its `@Mdai File Title` was never its name: that of Opening Times is When We Open, and it is left.
def test_an_mdai_file_title_that_was_never_the_files_name_is_left(fresh_shop: Path) -> None:
	times = "Subconcepts/Opening Times/Opening Times.mdai"
	payload = move_files_py_module.perform_move(
		old_path=_at(times),
		new_path=_at("Subconcepts/Opening Times/Opening Hours.mdai"),
	)
	assert _text(fresh_shop / "Subconcepts/Opening Times/Opening Hours.mdai") == _SHOP[times]
	assert payload["h1_rewritten"] is False


# ...But it is a Markdown file, Holiday Hours, and only an `@Mdai File Title` is the name of its file.
def test_the_first_line_of_a_markdown_file_is_left(fresh_shop: Path) -> None:
	hours = "Subconcepts/Storefront/Holiday Hours.md"
	payload = move_files_py_module.perform_move(
		old_path=_at(hours),
		new_path=_at("Subconcepts/Storefront/Festive Hours.md"),
	)
	assert _text(fresh_shop / "Subconcepts/Storefront/Festive Hours.md") == _SHOP[hours]
	assert payload["h1_rewritten"] is False


# ...And the new name differs from the old by the case of its letters alone: Faq becomes FAQ.
def test_a_rename_that_changes_only_case_is_a_rename(fresh_shop: Path) -> None:
	move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Storefront/Faq.md"),
		new_path=_at("Subconcepts/Storefront/FAQ.md"),
	)
	names = {path.name for path in (fresh_shop / "Subconcepts/Storefront").iterdir()}
	assert "FAQ.md" in names
	assert "Faq.md" not in names
	# Git holds the file under its new name alone, and nothing is left to commit.
	tracked = _tracked(fresh_shop)
	assert "Subconcepts/Storefront/FAQ.md" in tracked
	assert "Subconcepts/Storefront/Faq.md" not in tracked
	assert _uncommitted(fresh_shop) == ""
	# The rename took two commits, by way of a name that differs by more than case.
	root = _grove(fresh_shop)
	head = version_control_py_module.current_commit(root=root)
	assert [title for _, title in version_control_py_module.commits(since=None, until=head, root=root)[:2]] == [
		"@Move Files: @FAQ",
		"@Move Files, first half: @Faq",
	]


# ...And it is a folder whose name changes by case alone: Storefront becomes StoreFront.
def test_a_folder_renamed_by_case_alone_takes_each_file_inside_it(fresh_shop: Path) -> None:
	before = sorted(path for path in _tracked(fresh_shop) if path.startswith("Subconcepts/Storefront/"))
	move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Storefront"),
		new_path=_at("Subconcepts/StoreFront"),
	)
	names = {path.name for path in (fresh_shop / "Subconcepts").iterdir()}
	assert "StoreFront" in names
	assert "Storefront" not in names
	after = sorted(path for path in _tracked(fresh_shop) if path.startswith("Subconcepts/StoreFront/"))
	assert after == [path.replace("/Storefront/", "/StoreFront/", 1) for path in before]
	assert not [path for path in _tracked(fresh_shop) if path.startswith("Subconcepts/Storefront/")]
	assert _uncommitted(fresh_shop) == ""


# ...its `@Py Module`: the Backroom Widget's, renamed for a Stockroom Widget.
# Code and prose name a `@Py Module` by its programmatic name. The Cash Register
# imports `count` from it, the Sales Digest imports it whole and calls it by
# that name, and the Cash Register's README tells the staff to run it. Each
# takes the new name, and the statistics count them file by file. Which files
# have a programmatic name is for `@Concept Py Module` to say.
def test_a_renamed_py_module_is_followed_wherever_its_programmatic_name_is_written(fresh_shop: Path) -> None:
	payload = move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Backroom Widget/Backroom Widget Py Module.py"),
		new_path=_at("Subconcepts/Backroom Widget/Stockroom Widget Py Module.py"),
	)
	register = "Subconcepts/Cash Register/Cash Register Py Module.py"
	readme = "Subconcepts/Cash Register/README.md"
	digest = "Subconcepts/Sales Digest/Sales Digest Py Module.py"
	for path in (register, readme, digest):
		assert _text(fresh_shop / path) == _SHOP[path].replace(
			"backroom_widget_py_module", "stockroom_widget_py_module"
		)
	by_file = payload["programmatic_rewrites"]
	assert {path: by_file[_at(path)] for path in _in_the_shop(by_file)} == {register: 1, readme: 1, digest: 2}
	assert payload["total_programmatic_names_rewritten"] == sum(by_file.values())
	assert _uncommitted(fresh_shop) == ""


# We move a folder of the shop...


# ...the Sales Digest, a whole `@Concept`, to sit under the Fancy Gadget. Each
# file inside goes with it, and the statistics count each one and the folder.
def test_a_moved_folder_takes_each_file_inside_it(fresh_shop: Path) -> None:
	(fresh_shop / "Subconcepts/Fancy Gadget/Subconcepts").mkdir()
	payload = move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Sales Digest"),
		new_path=_at("Subconcepts/Fancy Gadget/Subconcepts/Sales Digest"),
	)
	assert not (fresh_shop / "Subconcepts/Sales Digest").exists()
	assert [path for path in _tracked(fresh_shop) if "Sales Digest" in path] == [
		"Subconcepts/Fancy Gadget/Subconcepts/Sales Digest/Sales Digest Py Module.py",
		"Subconcepts/Fancy Gadget/Subconcepts/Sales Digest/Sales Digest Skill.mdai",
		"Subconcepts/Fancy Gadget/Subconcepts/Sales Digest/Sales Digest.mdai",
		"Subconcepts/Fancy Gadget/Subconcepts/Sales Digest/Workflows/Write a Sales Digest/Write a Sales Digest.mdai",
	]
	assert payload["files_in_mapping"] == 5
	assert _last_commit(fresh_shop) == (
		f"{payload['committed']} @Move Files: {_at('Subconcepts/Fancy Gadget/Subconcepts/Sales Digest')}/\n"
	)
	assert _uncommitted(fresh_shop) == ""


# ...But we rename the Loyalty Card's folder to Rewards Card and expect the
# `@Concept` to be renamed. A folder's move renames no file inside it, so the
# `@Promise Facet` keeps its name and its `@Mdai File Title`, and the Cash Register
# still names it.
def test_a_renamed_folder_renames_no_file_inside_it(fresh_shop: Path) -> None:
	payload = move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Loyalty Card"),
		new_path=_at("Subconcepts/Rewards Card"),
	)
	card = "Subconcepts/Loyalty Card/Loyalty Card.mdai"
	register = "Subconcepts/Cash Register/Cash Register.mdai"
	assert _text(fresh_shop / "Subconcepts/Rewards Card/Loyalty Card.mdai") == _SHOP[card]
	assert _text(fresh_shop / register) == _SHOP[register]
	assert payload["concept_rewrites"] == {}
	assert payload["h1_rewritten"] is False


#     ...And a file git has never seen sits in the folder: an idea for the
#        Sales Digest. It goes with the folder, and stays uncommitted.
def test_a_file_git_has_never_seen_goes_with_its_folder_and_stays_uncommitted(fresh_shop: Path) -> None:
	_write(fresh_shop / "Subconcepts/Sales Digest/Monthly Ideas Scratch.mdai", text=_mdai("Monthly Ideas Scratch"))
	(fresh_shop / "Subconcepts/Fancy Gadget/Subconcepts").mkdir()
	move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Sales Digest"),
		new_path=_at("Subconcepts/Fancy Gadget/Subconcepts/Sales Digest"),
	)
	moved = "Subconcepts/Fancy Gadget/Subconcepts/Sales Digest/Monthly Ideas Scratch.mdai"
	assert (fresh_shop / moved).is_file()
	assert _uncommitted(fresh_shop) == f"?? {_at(moved)}"


# We move a file the Storefront's `@Promise Facet` names in its `@Asset - Assets Table Section`...
#
# Each row names a path from the Storefront's folder, and moves only when
# the file it names stays inside that folder. The row of the shop sign names
# a path from the `@Grove` `@Folder - Root`, and follows the sign anywhere.


# ...the Holiday Hours, renamed Festive Hours, and the path of its row follows, under the name it had.
def test_a_row_of_an_assets_table_follows_a_file_renamed_beside_its_promise_facet(fresh_shop: Path) -> None:
	payload = move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Storefront/Holiday Hours.md"),
		new_path=_at("Subconcepts/Storefront/Festive Hours.md"),
	)
	assert _text(fresh_shop / _STOREFRONT) == _SHOP[_STOREFRONT].replace("`Holiday Hours.md`", "`Festive Hours.md`")
	assert payload["asset_rewrites"] == {_at(_STOREFRONT): 1}
	assert payload["total_asset_rows_rewritten"] == 1
	assert _uncommitted(fresh_shop) == ""


#     ...And the Faq, moved into a folder of signs inside the Storefront, and its row follows.
def test_a_row_of_an_assets_table_follows_a_file_moved_deeper_inside_its_folder(fresh_shop: Path) -> None:
	(fresh_shop / "Subconcepts/Storefront/Signs").mkdir()
	move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Storefront/Faq.md"),
		new_path=_at("Subconcepts/Storefront/Signs/Faq.md"),
	)
	assert _text(fresh_shop / _STOREFRONT) == _SHOP[_STOREFRONT].replace("`Faq.md`", "`Signs/Faq.md`")


#     ...But the whole Storefront moves under the Fancy Gadget, so each file keeps its path from the folder, and no row changes.
def test_no_row_of_an_assets_table_changes_when_its_folder_moves_whole(fresh_shop: Path) -> None:
	(fresh_shop / "Subconcepts/Fancy Gadget/Subconcepts").mkdir()
	payload = move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Storefront"),
		new_path=_at("Subconcepts/Fancy Gadget/Subconcepts/Storefront"),
	)
	assert _text(fresh_shop / "Subconcepts/Fancy Gadget/Subconcepts/Storefront/Storefront.mdai") == _SHOP[_STOREFRONT]
	assert payload["asset_rewrites"] == {}


#     ...And the shop sign at the `@Grove` `@Folder - Root`, renamed the Window Sign, and its root row follows.
def test_a_root_row_of_an_assets_table_follows_its_file(fresh_shop: Path) -> None:
	payload = move_files_py_module.perform_move(old_path=_SHOP_SIGN, new_path="Window Sign.md")
	assert _text(fresh_shop / _STOREFRONT) == _SHOP[_STOREFRONT].replace("`/Shop Sign.md`", "`/Window Sign.md`")
	assert payload["asset_rewrites"] == {_at(_STOREFRONT): 1}


def test_a_row_on_the_application_follows_a_file_beside_it(test_grove: Path) -> None:
	promise = concept_py_module.grove_promise_facet()
	text = f"# {promise.stem}\n\n---\n\n## Assets Table\n\n### Prices\n\n#### Path\n\n`prices.txt`\n"
	_write(promise, text=text)
	_write(test_grove / "prices.txt", text="One loaf 8\n")
	version_control_py_module.commit_paths([promise.name, "prices.txt"], message="Post the prices")
	result = move_files_py_module.perform_move(old_path="prices.txt", new_path="menu.txt")
	assert result["asset_rewrites"] == {promise.name: 1}
	assert _text(promise) == text.replace("`prices.txt`", "`menu.txt`")


#     ...But the Holiday Hours leave the Storefront for the Cash Register, so their row has nowhere to follow, and is left.
def test_a_row_of_an_assets_table_is_left_when_its_file_leaves_the_folder(fresh_shop: Path) -> None:
	payload = move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Storefront/Holiday Hours.md"),
		new_path=_at("Subconcepts/Cash Register/Holiday Hours.md"),
	)
	assert _text(fresh_shop / _STOREFRONT) == _SHOP[_STOREFRONT]
	assert payload["asset_rewrites"] == {}


# perform_move
#
# The Backroom Widget moves under the Fancy Gadget. The next interpreter
# can import it as soon as the move is committed.
def test_one_commit_moves_the_py_module_and_its_import(fresh_shop: Path) -> None:
	(fresh_shop / "Subconcepts/Fancy Gadget/Subconcepts").mkdir()
	old = _at("Subconcepts/Backroom Widget")
	new = _at("Subconcepts/Fancy Gadget/Subconcepts/Backroom Widget")
	payload = move_files_py_module.perform_move(old_path=old, new_path=new)
	assert payload["new_path"] == new
	root = _grove(fresh_shop)
	assert payload["committed"] == version_control_py_module.current_commit(root=root)
	source = subprocess.check_output(
		[sys.executable, "-E", "-B", "-c",
		 "import py_bootstrap, backroom_widget_py_module\nprint(backroom_widget_py_module.__file__)"],
		cwd=root, text=True,
	)
	assert Path(source.strip()) == root / new / "Backroom Widget Py Module.py"
	assert _uncommitted(fresh_shop) == ""


# The shop files the Fancy Gadget under the Backroom Widget. A check can
# find the moved TypeScript file from the author's commit alone.
def test_one_commit_supplies_the_new_typescript_path(fresh_shop: Path, tmp_path: Path) -> None:
	root = _grove(fresh_shop)
	old = _at("Subconcepts/Fancy Gadget")
	new = _at("Subconcepts/Backroom Widget/Subconcepts/Fancy Gadget")
	(root / new).parent.mkdir(exist_ok=True)
	before = version_control_py_module.current_commit(root=root)
	payload = move_files_py_module.perform_move(old_path=old, new_path=new)
	source = py_lib_py_module.CommittedFiles(root=root)
	assert payload["committed"] == source.commit
	assert version_control_py_module.commit_of("HEAD^", root=root) == before
	ts_module_py_module.write_tsconfig_paths(tmp_path, paths=source.paths)
	paths = json.loads((tmp_path / ".cache/tsconfig.paths.json").read_bytes())["compilerOptions"]["paths"]
	assert paths["fancy_gadget_ts_module"] == ["../" + new + "/Fancy Gadget Ts Module.ts"]
	assert _uncommitted(fresh_shop) == ""


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None. Each case of the validation, the walk and the byte writes is a move
# the shop makes, so each is told above through `perform_move`.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# We use Move Files on a `@Concept` that holds Artifacts...


#     ...The Backroom Widget keeps a Stock Take under its Artifacts. The
#        `@Concept - Folder` moves, and the Stock Take goes with it and stays out of git.
def test_an_artifact_travels_with_its_concepts_folder_and_stays_out_of_git(fresh_shop: Path) -> None:
	_write(fresh_shop / _STOCK_TAKE, text=_mdai("Stock Take"))
	artifact_history_py_module.commit_paths([_at(_STOCK_TAKE)], message="Stock take")
	_write(fresh_shop / _LAUNCH_NOTES, text=_LAUNCH_NOTES_TEXT)
	(fresh_shop / "Subconcepts/Fancy Gadget/Subconcepts").mkdir()
	result = move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Backroom Widget"),
		new_path=_at("Subconcepts/Fancy Gadget/Subconcepts/Backroom Widget"),
	)
	moved = fresh_shop / "Subconcepts/Fancy Gadget/Subconcepts/Backroom Widget"
	assert (moved / "Backroom Widget Py Module.py").is_file()
	assert (moved / "Artifacts/Stock Take/Stock Take.mdai").is_file()
	assert not [path for path in _tracked(fresh_shop) if "Stock Take" in path]
	assert _uncommitted(fresh_shop) == ""
	private = artifact_history_py_module.snapshot()
	at = _at(f"Subconcepts/Fancy Gadget/{_STOCK_TAKE}")
	assert private.paths() == [at]
	assert private.read_text(at) == _mdai("Stock Take")
	assert result["artifact_history"] == {"committed": private.commit, "paths": [_at(_STOCK_TAKE), at]}
	assert _text(fresh_shop / _LAUNCH_NOTES) == _LAUNCH_NOTES_TEXT


#     ...The Fancy Gadget's First Sale, an `@Instance` git tracks, is put away
#        under Artifacts. It leaves git, and the commit names the path it had.
def test_an_instance_moved_into_artifacts_leaves_git_under_the_path_it_had(fresh_shop: Path) -> None:
	(fresh_shop / "Subconcepts/Fancy Gadget/Artifacts").mkdir()
	payload = move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Fancy Gadget/Instances/First Sale"),
		new_path=_at("Subconcepts/Fancy Gadget/Artifacts/First Sale"),
	)
	assert (fresh_shop / "Subconcepts/Fancy Gadget/Artifacts/First Sale/First Sale.mdai").is_file()
	assert not [path for path in _tracked(fresh_shop) if "First Sale" in path]
	assert _last_commit(fresh_shop) == (
		f"{payload['committed']} @Move Files: {_at('Subconcepts/Fancy Gadget/Instances/First Sale')}/\n"
	)
	assert _uncommitted(fresh_shop) == ""
	private = artifact_history_py_module.snapshot()
	assert private.paths() == [_at("Subconcepts/Fancy Gadget/Artifacts/First Sale/First Sale.mdai")]


#     ...The Launch Notes name the renamed `@Workflow`. The new reference
#        reaches private history with the move.
def test_a_concept_reference_inside_an_artifact_follows_a_rename(renamed_shop: Path, the_rename: dict) -> None:
	assert _text(renamed_shop / _LAUNCH_NOTES) == _followed(_LAUNCH_NOTES_TEXT)
	assert _LAUNCH_NOTES not in _tracked(renamed_shop)
	private = artifact_history_py_module.snapshot(root=_grove(renamed_shop))
	assert private.read_text(_at(_LAUNCH_NOTES)) == _followed(_LAUNCH_NOTES_TEXT)
	assert the_rename["artifact_history"]["committed"] == private.commit


@pytest.mark.parametrize("draft", ["addition", "edit", "deletion"])
def test_a_move_checks_private_drafts_before_the_first_file_moves(fresh_shop: Path, draft: str) -> None:
	stock = fresh_shop / _STOCK_TAKE
	notes = fresh_shop / _LAUNCH_NOTES
	_write(stock, text=_mdai("Stock Take"))
	_write(notes, text=_LAUNCH_NOTES_TEXT)
	if draft != "addition":
		artifact_history_py_module.commit_paths([_at(_STOCK_TAKE), _at(_LAUNCH_NOTES)], message="Notes")
	if draft == "edit":
		_write(stock, text="Some work in progress")
		# The draft no longer names the workflow. Its committed text still does.
		_write(notes, text="A different draft")
	if draft == "deletion":
		stock.unlink()
		notes.unlink()
	before = artifact_history_py_module.snapshot()
	folder = (_at("Subconcepts/Backroom Widget"), _at("Subconcepts/Inventory"))
	rename = (_at(_BUILD), _at(_ASSEMBLE))
	assert move_files_py_module.uncommitted_in_the_way([folder, rename]) == sorted([
		_at(_STOCK_TAKE), _at(_LAUNCH_NOTES),
	])
	for move, conflict in ((folder, _STOCK_TAKE), (rename, _LAUNCH_NOTES)):
		with _refused(fresh_shop, reason=conflict):
			move_files_py_module.perform_move(old_path=move[0], new_path=move[1])
	assert before == artifact_history_py_module.snapshot()
	if draft == "deletion":
		assert not stock.exists() and not notes.exists()
	else:
		assert _text(stock) == (_mdai("Stock Take") if draft == "addition" else "Some work in progress")
		assert _text(notes) == (_LAUNCH_NOTES_TEXT if draft == "addition" else "A different draft")


def test_a_late_edit_stops_the_move_before_it_can_overwrite_a_note(fresh_shop: Path, monkeypatch) -> None:
	notes = fresh_shop / _LAUNCH_NOTES
	_write(notes, text=_LAUNCH_NOTES_TEXT)
	artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Notes")
	plan = move_files_py_module._plan_move

	def edit_after_planning(**kwargs):
		result = plan(**kwargs)
		_write(notes, text="A late edit")
		return result

	with monkeypatch.context() as patch:
		patch.setattr(move_files_py_module, "_plan_move", edit_after_planning)
		with _refused(fresh_shop, reason=_LAUNCH_NOTES):
			move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))
	assert _text(notes) == "A late edit"
	assert artifact_history_py_module.snapshot().read_text(_at(_LAUNCH_NOTES)) == _LAUNCH_NOTES_TEXT
	_write(notes, text=_LAUNCH_NOTES_TEXT + "A late edit\n")
	artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Finish the note")
	move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))
	assert artifact_history_py_module.snapshot().read_text(_at(_LAUNCH_NOTES)) == _followed(_LAUNCH_NOTES_TEXT) + "A late edit\n"


# ...But the Launch Notes change just after the files move on disk. The move
# stops there and leaves the change alone. Its report says where the move
# stopped, which files still name the old path and which files are left to
# commit, and committing those files once the notes are settled finishes it.
def test_a_late_edit_after_the_files_move_says_what_is_left(fresh_shop: Path, monkeypatch) -> None:
	notes = fresh_shop / _LAUNCH_NOTES
	_write(notes, text=_LAUNCH_NOTES_TEXT)
	artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Notes")
	head = _last_commit(fresh_shop)
	move = grove_version_control_py_module.move

	def move_then_edit(*, old_abs: Path, new_abs: Path) -> None:
		move(old_abs=old_abs, new_abs=new_abs)
		_write(notes, text=_LAUNCH_NOTES_TEXT + "A late edit\n")

	with monkeypatch.context() as patch:
		patch.setattr(grove_version_control_py_module, "move", move_then_edit)
		with pytest.raises(ValueError) as stopped:
			move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))
	report = str(stopped.value)
	assert report.startswith(f"The move stopped after {_at(_BUILD)} moved to {_at(_ASSEMBLE)} on disk, before the rest")
	assert f"left as their author wrote them: {_at(_LAUNCH_NOTES)}." in report
	named, _, left = report.partition("Left for the author: update the references to the old path in ")[2].partition(
		", then once each change is settled, commit these files with `@Commit a Writeset`: "
	)
	assert {_at(_LAUNCH_NOTES), _at(_ASSEMBLE), *map(_at, _NAME_THE_WORKFLOW)} <= set(named.split(", "))
	assert {_at(_BUILD), _at(_ASSEMBLE), _at(_LAUNCH_NOTES), *map(_at, _NAME_THE_WORKFLOW)} <= set(left.split(", "))
	assert _text(notes) == _LAUNCH_NOTES_TEXT + "A late edit\n"
	assert (_last_commit(fresh_shop), (fresh_shop / _ASSEMBLE).is_file(), (fresh_shop / _BUILD).exists()) == (head, True, False)
	assert artifact_history_py_module.snapshot().read_text(_at(_LAUNCH_NOTES)) == _LAUNCH_NOTES_TEXT
	for path in named.split(", "):
		_write(_grove(fresh_shop) / path, text=_followed(_text(_grove(fresh_shop) / path)))
	finished = grove_version_control_py_module.commit(paths=left.split(", "), message="Finish renaming the workflow")
	assert finished["artifact_history"]["committed"]
	assert artifact_history_py_module.snapshot().read_text(_at(_LAUNCH_NOTES)) == _followed(_LAUNCH_NOTES_TEXT) + "A late edit\n"
	assert _ASSEMBLE in _tracked(fresh_shop) and _BUILD not in _tracked(fresh_shop)
	assert _uncommitted(fresh_shop) == ""


# ...But the shop works in a `@Work Grove`, where each private copy is the work
# done there. The Launch Notes, edited there, move with their folder and then
# follow a rename. Both moves are made, each reports the copies as kept in the
# `@Work Grove`, and `@Artifact History` is left as it was.
def test_a_work_grove_carries_its_private_copies_along(fresh_shop: Path, monkeypatch) -> None:
	notes = fresh_shop / _LAUNCH_NOTES
	_write(notes, text=_LAUNCH_NOTES_TEXT)
	artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Notes")
	before = artifact_history_py_module.snapshot()
	archived = _at("Subconcepts/Archive/Artifacts/Launch Notes/Launch Notes.mdai")
	edited = _LAUNCH_NOTES_TEXT + "Edited in the work folder.\n"
	with monkeypatch.context() as patch:
		_as_work_grove(patch)
		_write(notes, text=edited)
		(fresh_shop / "Subconcepts/Archive").mkdir()
		moved = move_files_py_module.perform_move(
			old_path=_at("Subconcepts/Fancy Gadget/Artifacts"), new_path=_at("Subconcepts/Archive/Artifacts"),
		)
		assert moved["artifact_history"]["paths"] == [_at(_LAUNCH_NOTES), archived]
		assert moved["artifact_history"]["not_kept"]
		assert move_files_py_module.uncommitted_in_the_way([(_at(_BUILD), _at(_ASSEMBLE))]) == []
		renamed = move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))
		assert archived in renamed["artifact_history"]["paths"] and renamed["artifact_history"]["not_kept"]
		assert _text(_grove(fresh_shop) / archived) == _followed(edited)
		assert not notes.exists()
	assert artifact_history_py_module.snapshot() == before
	assert _ASSEMBLE in _tracked(fresh_shop) and _uncommitted(fresh_shop) == ""


def test_a_private_edit_waiting_in_the_index_survives_a_move_attempt(fresh_shop: Path) -> None:
	notes = fresh_shop / _LAUNCH_NOTES
	_write(notes, text=_LAUNCH_NOTES_TEXT)
	artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Notes")
	_write(notes, text="Staged but still a draft")
	git = [
		"git", f"--git-dir={artifact_history_py_module.history_folder()}",
		f"--work-tree={_grove(fresh_shop)}",
	]
	subprocess.run([*git, "add", "--force", "--", _at(_LAUNCH_NOTES)], check=True)
	_write(notes, text=_LAUNCH_NOTES_TEXT)
	assert move_files_py_module.uncommitted_in_the_way([(_at(_BUILD), _at(_ASSEMBLE))]) == [_at(_LAUNCH_NOTES)]
	with _refused(fresh_shop, reason=_LAUNCH_NOTES):
		move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))
	assert subprocess.check_output([*git, "show", f":{_at(_LAUNCH_NOTES)}"], text=True) == "Staged but still a draft"
	assert _text(notes) == _LAUNCH_NOTES_TEXT


def test_an_edit_before_the_private_save_stays_out_of_both_histories(fresh_shop: Path, monkeypatch) -> None:
	notes = fresh_shop / _LAUNCH_NOTES
	_write(notes, text=_LAUNCH_NOTES_TEXT)
	artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Notes")
	save = artifact_history_py_module.after_writeset

	def edit_after_shared_acceptance(paths, *, message):
		_write(notes, text="A later draft")
		return save(paths, message=message)

	monkeypatch.setattr(artifact_history_py_module, "after_writeset", edit_after_shared_acceptance)
	with pytest.raises(ValueError, match=_LAUNCH_NOTES):
		move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))
	assert _text(notes) == "A later draft"
	assert artifact_history_py_module.snapshot().read_text(_at(_LAUNCH_NOTES)) == _LAUNCH_NOTES_TEXT
	assert _ASSEMBLE in _tracked(fresh_shop) and _LAUNCH_NOTES not in _tracked(fresh_shop)


def test_an_artifact_rename_keeps_the_names_out_of_a_shared_message(fresh_shop: Path) -> None:
	notes = fresh_shop / _LAUNCH_NOTES
	_write(notes, text=_LAUNCH_NOTES_TEXT)
	artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Notes")
	reference = "Subconcepts/Returns Policy/Returns Policy.mdai"
	_write(fresh_shop / reference, text=_mdai("Returns Policy", body=f"Read the `@{notes.stem}`."))
	grove_version_control_py_module.commit(paths=[_at(reference)], message="Name the notes")
	target = _at(_LAUNCH_NOTES).replace("Launch Notes.mdai", "Launch Log.mdai")
	move_files_py_module.perform_move(old_path=_at(_LAUNCH_NOTES), new_path=target)
	saved = artifact_history_py_module.snapshot()
	assert saved.paths() == [target] and saved.read_text(target).startswith("# Launch Log\n")
	assert f"`@{Path(target).stem}`" in _text(fresh_shop / reference)
	assert "Launch" not in _last_commit(fresh_shop)


def test_a_case_only_private_move_commits_both_halves(fresh_shop: Path) -> None:
	_write(fresh_shop / _LAUNCH_NOTES, text=_LAUNCH_NOTES_TEXT)
	artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Notes")
	head = _last_commit(fresh_shop)
	target = _at(_LAUNCH_NOTES).replace("Launch Notes.mdai", "LAUNCH NOTES.mdai")
	move_files_py_module.perform_move(old_path=_at(_LAUNCH_NOTES), new_path=target)
	saved = artifact_history_py_module.snapshot()
	assert saved.paths() == [target] and saved.read_text(target).startswith("# LAUNCH NOTES\n")
	assert _last_commit(fresh_shop) == head


def test_a_move_cannot_put_an_artifact_in_shared_history(fresh_shop: Path) -> None:
	_write(fresh_shop / _LAUNCH_NOTES, text=_LAUNCH_NOTES_TEXT)
	artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Notes")
	with _refused(fresh_shop, reason=_LAUNCH_NOTES):
		move_files_py_module.perform_move(old_path=_at(_LAUNCH_NOTES), new_path=_at("Public.mdai"))
	assert _text(fresh_shop / _LAUNCH_NOTES) == _LAUNCH_NOTES_TEXT


# ...and the `@Cultivar - Ecosystem` it read before the move is forgotten. The Deluxe Gadget
# stops being a kind of Fancy Gadget and becomes a part of it, and its
# chain is gone from the next read.
def test_the_ecosystem_read_before_a_move_is_forgotten(fresh_shop: Path) -> None:
	assert concept_py_module.concept_chains()["Deluxe Gadget"] == ["fancy_gadget", "deluxe_gadget"]
	(fresh_shop / "Subconcepts/Fancy Gadget/Subconcepts").mkdir()
	move_files_py_module.perform_move(
		old_path=_at("Subconcepts/Fancy Gadget/Variants/Deluxe Gadget"),
		new_path=_at("Subconcepts/Fancy Gadget/Subconcepts/Deluxe Gadget"),
	)
	assert "Deluxe Gadget" not in concept_py_module.concept_chains()


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_SHOP_ROOT = "Subconcepts/Cultivar/Instances/Gadget Shop"

# The `@Workflow` the shop renames, before and after.
_BUILD = "Subconcepts/Fancy Gadget/Workflows/Build a Fancy Gadget/Build a Fancy Gadget.mdai"
_ASSEMBLE = "Subconcepts/Fancy Gadget/Workflows/Build a Fancy Gadget/Assemble a Fancy Gadget.mdai"


# An .mdai file: its `@Mdai File Title`, and a line under it when it has one.
def _mdai(mdai_file_title: str, *, body: str = "") -> str:
	return f"# {mdai_file_title}\n\n{body}\n" if body else f"# {mdai_file_title}\n"


# Each file the shop has committed, by its path under the shop's root, with
# what it says.
_SHOP: dict[str, str | bytes] = {
	"Gadget Shop.mdai": _mdai("Gadget Shop", body="The shop answers its `@Customer Complaints`."),
	"Customer Complaints.mdai": _mdai("Customer Complaints", body="Each is answered per `@Returns Policy`."),
	# The Fancy Gadget, and the `@Workflow` that is renamed.
	"Subconcepts/Fancy Gadget/Fancy Gadget.mdai": _mdai("Fancy Gadget", body="Made by following `@Build a Fancy Gadget`."),
	"Subconcepts/Fancy Gadget/Fancy Gadget Ts Module.ts": "// Shows what `@Build a Fancy Gadget` makes.\n",
	_BUILD: _mdai("Build a Fancy Gadget", body="Each step of `@Build a Fancy Gadget`, in order."),
	"Subconcepts/Fancy Gadget/Variants/Deluxe Gadget/Deluxe Gadget.mdai": _mdai("Deluxe Gadget"),
	"Subconcepts/Fancy Gadget/Instances/First Sale/First Sale.mdai": _mdai("First Sale"),
	# The Backroom Widget, and two more, each a `@Concept` that imports its `@Py Module`.
	"Subconcepts/Backroom Widget/Backroom Widget.mdai": _mdai("Backroom Widget"),
	"Subconcepts/Backroom Widget/Backroom Widget Py Module.py": (
		"# Counts the parts `@Build a Fancy Gadget` uses.\n"
		"def count() -> int:\n"
		"\treturn 3\n"
	),
	"Subconcepts/Backroom Widget/Backroom Widget Py Module Wrapper.mdai": _mdai("Backroom Widget Py Module Wrapper"),
	"Subconcepts/Cash Register/Cash Register.mdai": _mdai("Cash Register", body="Stamps each `@Loyalty Card`."),
	"Subconcepts/Cash Register/Cash Register Py Module.py": (
		"from backroom_widget_py_module import count\n"
		"\n"
		"\n"
		"def in_stock() -> int:\n"
		"\treturn count()\n"
	),
	"Subconcepts/Cash Register/README.md": "Run `backroom_widget_py_module` before the till opens.\n",
	# The shop's storefront, and what it holds that names the `@Workflow`.
	"Subconcepts/Storefront/Storefront.mdai": (
		"# Storefront\n"
		"\n"
		"---\n"
		"\n"
		"## Assets Table\n"
		"\n"
		"### Holiday Hours\n"
		"\n"
		"#### Path\n"
		"\n"
		"`Holiday Hours.md`\n"
		"\n"
		"#### Description\n"
		"\n"
		"The hours on the door over the holidays.\n"
		"\n"
		"### Faq\n"
		"\n"
		"#### Path\n"
		"\n"
		"`Faq.md`\n"
		"\n"
		"#### Description\n"
		"\n"
		"What customers ask most.\n"
		"\n"
		"### Shop Sign\n"
		"\n"
		"#### Path\n"
		"\n"
		"`/Shop Sign.md`\n"
		"\n"
		"#### Description\n"
		"\n"
		"Hung over the street, at the root of the `@Grove`.\n"
	),
	"Subconcepts/Storefront/storefront.toml": (
		"# Home page: `@Build a Fancy Gadget`.\n"
		"# About page: `@Build a Fancy Gadget`.\n"
	),
	"Subconcepts/Storefront/stock.json": '{"note": "Made by `@Build a Fancy Gadget`."}\n',
	"Subconcepts/Storefront/README.md": "The storefront shows `@Build a Fancy Gadget`.\n",
	"Subconcepts/Storefront/receipt.ts": "// Printed for `@Build a Fancy Gadget`.\r\n// Thank you.\r\n",
	"Subconcepts/Storefront/banner.js": "// Hung for `@Build a Fancy Gadget`.\r// Sale now on.\r",
	"Subconcepts/Storefront/Old Notice.mdai": "# Old Notice\r\n\r\nSee `@Build a Fancy Gadget`.\r\n",
	"Subconcepts/Storefront/Closing Notice.mdai": "# Closing Notice\r\n\r\nShut on Sundays.\r\n",
	"Subconcepts/Storefront/flyer.js": b"// Caf\xe9 flyer for `@Build a Fancy Gadget`.\n",
	"Subconcepts/Storefront/How It Is Made.mdai": _mdai("Build a Fancy Gadget", body="The steps, as the storefront shows them."),
	"Subconcepts/Storefront/Holiday Hours.md": "# Holiday Hours\n",
	"Subconcepts/Storefront/Faq.md": "# Faq\n",
	# What else the shop moves or renames.
	"Subconcepts/Sales Digest/Sales Digest.mdai": _mdai("Sales Digest"),
	"Subconcepts/Sales Digest/Sales Digest Skill.mdai": _mdai("Sales Digest Skill"),
	"Subconcepts/Sales Digest/Sales Digest Py Module.py": (
		"import backroom_widget_py_module\n"
		"\n"
		"\n"
		"def sold() -> int:\n"
		"\treturn 10 - backroom_widget_py_module.count()\n"
	),
	"Subconcepts/Sales Digest/Workflows/Write a Sales Digest/Write a Sales Digest.mdai": _mdai("Write a Sales Digest"),
	"Subconcepts/Loyalty Card/Loyalty Card.mdai": _mdai("Loyalty Card"),
	"Subconcepts/Returns Policy/Returns Policy.mdai": _mdai("Returns Policy", body="Thirty days, with a receipt."),
	"Subconcepts/Opening Times/Opening Times.mdai": _mdai("When We Open"),
}

# Each committed file, but the `@Workflow` itself, that names the `@Workflow` by a
# `@Concept Reference` its rename follows.
_NAME_THE_WORKFLOW = (
	"Subconcepts/Fancy Gadget/Fancy Gadget.mdai",
	"Subconcepts/Fancy Gadget/Fancy Gadget Ts Module.ts",
	"Subconcepts/Backroom Widget/Backroom Widget Py Module.py",
	"Subconcepts/Storefront/storefront.toml",
	"Subconcepts/Storefront/receipt.ts",
	"Subconcepts/Storefront/banner.js",
	"Subconcepts/Storefront/Old Notice.mdai",
)

# Two private notes and an unfinished edit.
_STOCK_TAKE = "Subconcepts/Backroom Widget/Artifacts/Stock Take/Stock Take.mdai"
_LAUNCH_NOTES = "Subconcepts/Fancy Gadget/Artifacts/Launch Notes/Launch Notes.mdai"
_LAUNCH_NOTES_TEXT = _mdai("Launch Notes", body="The first batch followed `@Build a Fancy Gadget`.")
_HALF_MADE_EDIT = "Subconcepts/Returns Policy/Returns Policy.mdai"

# The `@Promise Facet` whose `@Asset - Assets Table Section` names two files beside it,
# and the shop sign at the `@Grove` `@Folder - Root`.
_STOREFRONT = "Subconcepts/Storefront/Storefront.mdai"
_SHOP_SIGN = "Shop Sign.md"


# A path under the shop's root, as `perform_move` takes one: from the `@Grove` `@Folder - Root`.
def _at(path: str) -> str:
	return f"{_SHOP_ROOT}/{path}"


# Written as bytes, so each line ending lands as it is spelled here.
def _write(path: Path, *, text: str | bytes) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


# The shop as the Scenario tells it, written into one copy of the `@Grove` and
# committed there. No test changes this copy: a refusal reads it, and each
# test that moves something copies it.
@pytest.fixture(scope="module")
def shop(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("shop")) as grove:
		root = grove / _SHOP_ROOT
		for path, text in _SHOP.items():
			_write(root / path, text=text)
		_write(grove / _SHOP_SIGN, text="Fancy Gadgets\n")
		version_control_py_module.commit_paths(["."], message="The shop opens", root=grove)
		yield root


# The shop in a copy of its own, for the one test that moves something in
# it. `test_grove` copies what the `@Grove` tracks, and the `@Grove` is the shared
# copy while `shop` is open, so the shop is already committed in this one.
@pytest.fixture
def fresh_shop(shop: Path, test_grove: Path) -> Path:
	return test_grove / _SHOP_ROOT


# The tests that inspect the move of Customer Complaints read the same result.
@pytest.fixture(scope="module")
def complaints_move(shop: Path, open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
	with open_test_grove(tmp_path_factory.mktemp("complaints")) as grove:
		root = grove / _SHOP_ROOT
		(root / "Subconcepts/Customer Complaints").mkdir()
		payload = move_files_py_module.perform_move(
			old_path=_at("Customer Complaints.mdai"),
			new_path=_at("Subconcepts/Customer Complaints/Customer Complaints.mdai"),
		)
	return root, payload


# The `@Workflow` renamed once, in a copy of its own, for each test that reads
# what the rename left. The copy stops being the `@Grove` once the rename is
# made, and its files stay to be read.
@pytest.fixture(scope="module")
def _the_rename_made_once(
	shop: Path,
	open_test_grove,
	tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, dict]:
	with open_test_grove(tmp_path_factory.mktemp("rename")) as grove:
		root = grove / _SHOP_ROOT
		_write(root / _LAUNCH_NOTES, text=_LAUNCH_NOTES_TEXT)
		artifact_history_py_module.commit_paths([_at(_LAUNCH_NOTES)], message="Launch notes")
		_write(root / _HALF_MADE_EDIT, text=_SHOP[_HALF_MADE_EDIT] + "Forty, for a Deluxe")
		payload = move_files_py_module.perform_move(old_path=_at(_BUILD), new_path=_at(_ASSEMBLE))
	return root, payload


# The shop's root in the copy the `@Workflow` was renamed in.
@pytest.fixture(scope="module")
def renamed_shop(_the_rename_made_once: tuple[Path, dict]) -> Path:
	return _the_rename_made_once[0]


# What `perform_move` returned for that rename.
@pytest.fixture(scope="module")
def the_rename(_the_rename_made_once: tuple[Path, dict]) -> dict:
	return _the_rename_made_once[1]


# What a file says, byte for byte: no line ending is translated on the way in.
def _text(path: Path) -> str:
	return path.read_bytes().decode("utf-8")


# What a file says once each `@Concept Reference` to the `@Workflow` has followed its rename.
def _followed(text: str) -> str:
	return text.replace("`@Build a Fancy Gadget`", "`@Assemble a Fancy Gadget`")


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
	_, title = version_control_py_module.commits(since=None, until=head, root=root)[0]
	return f"{head} {title}\n"


# Nothing remains uncommitted once a move has committed all it did.
def _uncommitted(shop: Path) -> str:
	return version_control_py_module.describe_uncommitted(root=_grove(shop))


# A refusal: the call inside the block raises ValueError for this reason,
# and nothing was moved, added or committed on the way to it.
@contextmanager
def _refused(shop: Path, *, reason: str) -> Iterator[None]:
	before = (_last_commit(shop), _uncommitted(shop))
	with pytest.raises(ValueError, match=reason):
		yield
	assert (_last_commit(shop), _uncommitted(shop)) == before


# The folder as `@Plant a Work Grove` leaves a `@Work Grove`: a snapshot of the
# private files committed in the `@Grove - Primary`, and copies to edit.
def _as_work_grove(patch: pytest.MonkeyPatch) -> None:
	view = artifact_history_py_module.snapshot()
	copies = artifact_history_py_module.snapshot_folder()
	for rel in view.paths():
		(copies / rel).parent.mkdir(parents=True, exist_ok=True)
		(copies / rel).write_bytes(view.read_bytes(rel))
	(copies / ".commit").write_text(view.commit or "", encoding="utf-8")
	patch.setattr(py_lib_py_module, "is_work_grove", lambda **kwargs: True)


# A merge left open: a commit made beside the last one, merged and not concluded.
def _open_a_merge(shop: Path) -> None:
	root = _grove(shop)
	head = version_control_py_module.current_commit(root=root)
	side = root.parent / "beside"
	version_control_worktree_py_module.open_worktree(side, name="beside", commit=head, root=root)
	(side / "new").write_text("a new file", encoding="utf-8")
	commit = version_control_py_module.commit_paths(["new"], message="A commit beside the last", root=side)
	version_control_merge_py_module.begin_merge(commit, expected=head, root=root)
