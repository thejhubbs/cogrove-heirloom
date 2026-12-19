from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

import py_bootstrap

import rename_a_cultivar_py_module
import sync_probe_caches_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A shop makes and sells Fancy Gadgets, and relies on a Backroom Widget to
# keep things moving. The shop is one `@Cultivar`, Gadget Shop. Today it takes
# a new name, Gizmo Emporium, and each test below reads what that rename left
# behind, or a rename that was refused.
#
# The shop carries a `@Charter` beside its `@Spec` and a `@Codex` named for it.
#
# The Fancy Gadget and the Backroom Widget are not named for the shop. Nor
# is Customer Complaints, which sits at the shop's root, incorrectly, since
# nobody knew where else to put it.
#
# A Repair Stall next door mends what the shop sells. It is a `@Cultivar` of
# its own, and its Dependency names the shop.
#
# Staging, at the foot of this file, lists each file of the two and writes
# them into a copy of the `@Grove`. The shop is renamed once, in a copy of its
# own, and each test that reads the rename reads that copy.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The shop and the Repair Stall are in the copy as Staging lists them, and
# the shop's rename ran to its end.
def test_the_shop_is_staged_and_its_rename_runs(shop: Path, the_rename: dict) -> None:
	assert _tracked(shop) == sorted(_SHOP)
	assert _tracked(_stall(shop)) == sorted(_STALL)
	assert the_rename["operations_executed"]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# rename
#
# We rename the shop to Gizmo Emporium...


# ...and its folder, its `@Spec` and the `@Mdai File Title` of the `@Spec` take the new name.
def test_a_renamed_cultivar_takes_the_name_on_its_folder_its_spec_and_its_mdai_file_title(emporium: Path) -> None:
	assert not (emporium.parent / "Gadget Shop").exists()
	assert _text(emporium / "Gizmo Emporium.mdai").startswith("# Gizmo Emporium\n")


#     ...And so do the `@Charter` beside the shop's `@Spec` and the `@Codex`
#        named for it. Each file keeps its contents under its new name.
def test_the_charter_and_codex_take_the_new_name(emporium: Path) -> None:
	for path in (_CHARTER, f"{_CODEX}/Gadget Shop Codex.mdai"):
		assert _text(emporium / _renamed(path)) == _renamed(_SHOP[path])
	assert _tracked(emporium) == sorted(_renamed(path) for path in _SHOP)


#     ...And what is not named for the shop keeps its name and each word it
#        says. The Backroom Widget sits under the Codex, so its path changes
#        and its own name does not. Customer Complaints stays at the root.
def test_a_concept_not_named_for_the_cultivar_is_left_as_it_was(emporium: Path) -> None:
	widget = f"{_CONCEPTS}/Backroom Widget/Backroom Widget.mdai"
	assert _text(emporium / _renamed(widget)) == _SHOP[widget]
	assert _text(emporium / "Customer Complaints.mdai") == _SHOP["Customer Complaints.mdai"]


#     ...And each `@Concept Reference` to what was renamed follows it: the
#        one in the Fancy Gadget to the shop, the one in the shop to its
#        `@Charter`, and the one in the Repair Stall to the shop,
#        from another `@Cultivar`.
def test_each_concept_reference_to_what_was_renamed_follows_it(emporium: Path) -> None:
	gadget = f"{_CONCEPTS}/Fancy Gadget/Fancy Gadget.mdai"
	assert _text(emporium / _renamed(gadget)) == _mdai("Fancy Gadget", body="What `@Gizmo Emporium` sells.")
	assert _text(emporium / "Gizmo Emporium.mdai") == _mdai(
		"Gizmo Emporium",
		body="Sells each `@Fancy Gadget`, as `@Gizmo Emporium Charter - Dream` sets out.",
	)
	assert _text(_stall(emporium) / _STALL_DEPENDENCY) == _renamed(_STALL[_STALL_DEPENDENCY])


#     ...And each file and each folder that takes the name is moved by a
#        commit of its own, and nothing is left for us to commit. That is
#        five moves for the shop's folder, `@Spec` and `@Charter`, and the
#        folder and `@Spec` of its `@Codex`. One commit more
#        follows the last move, and holds each Probe Cache output.
def test_each_move_of_a_rename_is_a_commit_of_its_own(emporium: Path, the_rename: dict) -> None:
	assert the_rename["operations_planned"] == 5
	assert the_rename["operations_executed"] == 5
	commits = _commits_after_the_first(emporium)
	assert len(commits) == 6
	assert commits[0] == "Generate probe cache files"
	assert _uncommitted(emporium) == ""


#     ...And each Probe Cache output is regenerated once the last move is
#        made. The cache of each `@Cultivar` names the shop as it is named
#        now.
def test_the_cultivar_cache_names_the_cultivar_as_it_is_named_now(emporium: Path) -> None:
	cache = _text(_cultivar_cache(emporium))
	assert "### `@Gizmo Emporium`\n" in cache
	assert "### `@Gadget Shop`\n" not in cache


#     ...And the result says what was renamed, to what, and the step that
#        comes next: the Quality Gate.
def test_the_result_names_the_rename_and_the_next_step(the_rename: dict) -> None:
	assert {key: the_rename[key] for key in ("old_name", "old_path", "new_name", "recursive")} == {
		"old_name": "Gadget Shop",
		"old_path": _SHOP_ROOT,
		"new_name": "Gizmo Emporium",
		"recursive": True,
	}
	assert the_rename["next_step"] == "run `@Quality Gate`"


# ...But a `@Cultivar` already has the new name: the shop itself, or the Repair
# Stall. The shop's folder is the last thing to move, so the name is checked
# before the first, and nothing is moved.
@pytest.mark.parametrize("taken", ["Gadget Shop", "Repair Stall"])
def test_a_new_name_a_cultivar_already_has_is_refused(shop: Path, taken: str) -> None:
	with _refused(shop, reason=f"a `@Cultivar` is already named '{taken}'"):
		rename_a_cultivar_py_module.rename(old_name="Gadget Shop", new_name=taken)


#     ...And no output is regenerated after a rename that is refused.
def test_a_refused_rename_regenerates_nothing(shop: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	def regenerate() -> dict:
		raise AssertionError("the outputs were regenerated after a refused rename")

	monkeypatch.setattr(sync_probe_caches_py_module, "generate_all", regenerate)
	with _refused(shop, reason="a `@Cultivar` is already named 'Repair Stall'"):
		rename_a_cultivar_py_module.rename(old_name="Gadget Shop", new_name="Repair Stall")


# ...But the new name is no `@Concept - Name`: we wrote it with the at sign
# in front. The rename makes the check `@Rename a Concept` makes of any new
# name, and `@Rename a Concept Py Module Test` holds each name the check
# refuses.
def test_a_new_name_is_checked_before_anything_moves(shop: Path) -> None:
	with _refused(shop, reason="new_name must be letters"):
		rename_a_cultivar_py_module.rename(old_name="Gadget Shop", new_name="@Gizmo Emporium")


# ...But no `@Cultivar` has the old name: we left the h off Shop. What else
# is the name of no `@Cultivar` is for `@Cultivar Py Module` to hold.
def test_an_old_name_no_cultivar_has_is_refused(shop: Path) -> None:
	with _refused(shop, reason="unknown `@Cultivar` 'Gadget Sop'"):
		rename_a_cultivar_py_module.rename(old_name="Gadget Sop", new_name="Gizmo Emporium")


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None. `@Rename a Cultivar Py Module` holds no internal: `rename` is all of it.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None. `rename` makes room for no other `@Concept`: each one its code names,
# it is built from.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_SHOP_ROOT = "Subconcepts/Cultivar/Instances/Gadget Shop"
_STALL_ROOT = "Subconcepts/Cultivar/Instances/Repair Stall"

# Where the shop files each `@Concept` named for it, and each that is
# not.
_CHARTER = "Gadget Shop Charter.mdai"
_CODEX = "Attributes/Codex/Instances/Gadget Shop Codex"
_CONCEPTS = f"{_CODEX}/Subconcepts/Concept/Instances"

# Where the Repair Stall says that it depends on the shop.
_STALL_DEPENDENCY = "Attributes/Dependency/Instances/Repair Stall Dependency/Repair Stall Dependency.mdai"


# An .mdai file: its `@Mdai File Title`, and a line under it when it has one.
def _mdai(mdai_file_title: str, *, body: str = "") -> str:
	return f"# {mdai_file_title}\n\n{body}\n" if body else f"# {mdai_file_title}\n"


# Each file the shop has committed, by its path under the shop's root, with
# what it says.
_SHOP: dict[str, str] = {
	"Gadget Shop.mdai": _mdai(
		"Gadget Shop",
		body="Sells each `@Fancy Gadget`, as `@Gadget Shop Charter - Dream` sets out.",
	),
	"Customer Complaints.mdai": _mdai("Customer Complaints", body="Each is answered within the week."),
	# The files named for the shop.
	_CHARTER: _mdai("Gadget Shop Charter", body="---\n\n## Dream\n\nEveryone can mend their own gadgets."),
	f"{_CODEX}/Gadget Shop Codex.mdai": _mdai("Gadget Shop Codex"),
	# What the shop sells, and what it relies on.
	f"{_CONCEPTS}/Fancy Gadget/Fancy Gadget.mdai": _mdai("Fancy Gadget", body="What `@Gadget Shop` sells."),
	f"{_CONCEPTS}/Backroom Widget/Backroom Widget.mdai": _mdai("Backroom Widget", body="Counts what is left to sell."),
}

# Each file the Repair Stall has committed, by its path under the stall's root.
_STALL: dict[str, str] = {
	"Repair Stall.mdai": _mdai("Repair Stall", body="Mends what the shop next door sells."),
	_STALL_DEPENDENCY: (
		"# Repair Stall Dependency\n"
		"\n"
		"---\n"
		"\n"
		"## Dependencies\n"
		"\n"
		"### `@Gadget Shop`\n"
	),
}


# A path of the shop, or what one of its files says, once the shop's name
# has changed in it.
def _renamed(text: str) -> str:
	return text.replace("Gadget Shop", "Gizmo Emporium")


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_bytes(text.encode("utf-8"))


# What a file says, byte for byte.
def _text(path: Path) -> str:
	return path.read_bytes().decode("utf-8")


# The shop and the Repair Stall as the Scenario tells them, written into one
# copy of the `@Grove` and committed there. No test changes this copy: each
# refusal reads it, and the rename is made in a copy of it.
@pytest.fixture(scope="module")
def shop(open_test_grove, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
	with open_test_grove(tmp_path_factory.mktemp("shop")) as grove:
		for root, files in ((_SHOP_ROOT, _SHOP), (_STALL_ROOT, _STALL)):
			for path, text in files.items():
				_write(grove / root / path, text=text)
		version_control_py_module.commit_paths(["."], message="The shop opens", root=grove)
		yield grove / _SHOP_ROOT


# The shop renamed once, in a copy of its own, for each test that reads what
# the rename left. The copy stops being the `@Grove` once the rename is made,
# and its files stay to be read.
@pytest.fixture(scope="module")
def _the_rename_made_once(
	shop: Path,
	open_test_grove,
	tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, dict]:
	with open_test_grove(tmp_path_factory.mktemp("rename")) as grove:
		result = rename_a_cultivar_py_module.rename(old_name="Gadget Shop", new_name="Gizmo Emporium")
	return grove / "Subconcepts/Cultivar/Instances/Gizmo Emporium", result


# The shop's root under its new name, in the copy it was renamed in.
@pytest.fixture(scope="module")
def emporium(_the_rename_made_once: tuple[Path, dict]) -> Path:
	return _the_rename_made_once[0]


# What `rename` returned for that rename.
@pytest.fixture(scope="module")
def the_rename(_the_rename_made_once: tuple[Path, dict]) -> dict:
	return _the_rename_made_once[1]


# The Repair Stall's root, in the copy a shop is in.
def _stall(shop: Path) -> Path:
	return shop.parent / "Repair Stall"


# The copy of the `@Grove` a `@Cultivar` was written into.
def _grove(cultivar: Path) -> Path:
	return cultivar.parents[len(Path(py_bootstrap.CULTIVAR_INSTANCES).parts)]


# The Probe Cache output that lists each `@Cultivar`, in the copy a `@Cultivar`
# is in.
def _cultivar_cache(cultivar: Path) -> Path:
	[cache] = (_grove(cultivar) / "Subconcepts/Cultivar/Instances").rglob("Cultivar Probe Cache Output.mdai")
	return cache


# Each file of a `@Cultivar` under version control, by its path under the root of the
# `@Cultivar`. The copy holds each file the `@Grove` tracks, this one among
# them, and a test reads what it wrote, so the list is cut down to the one
# `@Cultivar`.
def _tracked(cultivar: Path) -> list[str]:
	root = cultivar.relative_to(_grove(cultivar)).as_posix()
	listed = version_control_py_module.tracked_paths(root=_grove(cultivar))
	return sorted(path.removeprefix(f"{root}/") for path in listed if path.startswith(f"{root}/"))


# The last commit, by id and title.
def _last_commit(cultivar: Path) -> str:
	root = _grove(cultivar)
	head = version_control_py_module.current_commit(root=root)
	_, title = version_control_py_module.commits(since=None, until=head, root=root)[0]
	return f"{head} {title}\n"


# The message of each commit made in a copy after its first, which holds
# the `@Grove` as it was copied.
def _commits_after_the_first(cultivar: Path) -> list[str]:
	root = _grove(cultivar)
	head = version_control_py_module.current_commit(root=root)
	return [title for _, title in version_control_py_module.commits(since=None, until=head, root=root)][:-1]


# Nothing remains uncommitted once a rename has committed all it did.
def _uncommitted(cultivar: Path) -> str:
	return version_control_py_module.describe_uncommitted(root=_grove(cultivar))


# A refusal: the call inside the block raises ValueError for this reason,
# and nothing was moved, added or committed on the way to it.
@contextmanager
def _refused(cultivar: Path, *, reason: str) -> Iterator[None]:
	before = (_last_commit(cultivar), _uncommitted(cultivar))
	with pytest.raises(ValueError, match=reason):
		yield
	assert (_last_commit(cultivar), _uncommitted(cultivar)) == before
