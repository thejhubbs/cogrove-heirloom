from pathlib import Path

import pytest

import py_bootstrap
import concept_py_module
import cultivar_py_module
import py_lib_py_module
import version_control_py_module
import version_control_worktree_py_module


@pytest.fixture
def listing(monkeypatch):
	def install(*paths: str) -> None:
		monkeypatch.setattr(
			py_lib_py_module, "listed_paths", lambda name=None: list(paths)
		)
		concept_py_module.forget_ecosystem()

	yield install
	concept_py_module.forget_ecosystem()


def test_a_declaration_with_no_promise_facet_drops_out_instead_of_raising(listing) -> None:
	listing(
		"Subconcepts/Cultivar/Instances/P/Facet/Facet.mdai",
		"Subconcepts/Cultivar/Instances/P/Facet/Variants/Py Module/Py Module.mdai",
		"Subconcepts/Cultivar/Instances/P/Thing/Variants/Orphan/Orphan Note.mdai",
	)
	assert concept_py_module.facet_chains() == {
		" Facet": ["facet"],
		" Py Module": ["facet", "py_module"],
	}
	problems = concept_py_module.concept_graph_problems()
	assert len(problems) == 2
	assert all("no `" in p["sentence"] for p in problems)
	# No folder above either declaration holds a `@Promise Facet`.
	assert all(p["paths"] == [] for p in problems)
	with pytest.raises(RuntimeError, match="exists anywhere in the `@Cultivar - Ecosystem`"):
		concept_py_module.concept_chains()


def test_a_coherent_ecosystem_has_no_problems(listing) -> None:
	listing(
		"Subconcepts/Cultivar/Instances/P/Facet/Facet.mdai",
		"Subconcepts/Cultivar/Instances/P/Facet/Variants/Py Module/Py Module.mdai",
	)
	assert concept_py_module.concept_graph_problems() == ()
	assert concept_py_module.concept_chains()["Py Module"] == ["facet", "py_module"]


def test_a_declaration_with_no_promise_facet_is_shown_on_the_nearest_promise_facet(listing) -> None:
	listing(
		"Subconcepts/Cultivar/Instances/P/P.mdai",
		"Subconcepts/Cultivar/Instances/P/Facet/Facet.mdai",
		"Subconcepts/Cultivar/Instances/P/Facet/Variants/Orphan/Orphan Note.mdai",
	)
	(problem,) = concept_py_module.concept_graph_problems()
	assert problem["sentence"].startswith("@Orphan is declared in a Variants/ chain")
	assert problem["paths"] == ["Subconcepts/Cultivar/Instances/P/Facet/Facet.mdai"]


def test_a_concept_with_two_concept_folders_is_shown_on_both(listing) -> None:
	listing(
		"Subconcepts/Cultivar/Instances/P/Facet/Facet.mdai",
		"Subconcepts/Cultivar/Instances/P/Facet/Variants/Note/Note.mdai",
		"Subconcepts/Cultivar/Instances/P/Other/Other.mdai",
		"Subconcepts/Cultivar/Instances/P/Other/Variants/Note/Note.mdai",
	)
	(problem,) = concept_py_module.concept_graph_problems()
	assert problem["sentence"].startswith("@Note has a `@Concept - Folder` in two places")
	assert problem["paths"] == [
		"Subconcepts/Cultivar/Instances/P/Facet/Variants/Note/Note.mdai",
		"Subconcepts/Cultivar/Instances/P/Other/Variants/Note/Note.mdai",
	]


_P_CODEX = "Subconcepts/Cultivar/Instances/P/Attributes/Codex/Instances/P Codex"
_Q_SHELLS = "Subconcepts/Cultivar/Instances/Q/Attributes/Codex/Instances/Q Codex/Subconcepts/Concept Shell/Instances"
_R_SHELLS = "Subconcepts/Cultivar/Instances/R/Attributes/Codex/Instances/R Codex/Subconcepts/Concept Shell/Instances"


def test_a_variant_under_a_shell_reaches_its_root_through_each_concept_folder(listing) -> None:
	listing(
		f"{_P_CODEX}/Facet/Facet.mdai",
		f"{_Q_SHELLS}/Facet/Variants/Book/Book.mdai",
		f"{_R_SHELLS}/Book/Variants/Paper Book/Paper Book.mdai",
	)
	assert concept_py_module.concept_graph_problems() == ()
	assert concept_py_module.facet_chains()[" Paper Book"] == [
		"facet", "book", "paper_book"
	]
	assert concept_py_module.folder_ancestry(
		("R", "Subconcepts", "Concept Shell", "Instances", "Book", "Variants", "Paper Book")
	) == ("Facet", "Book", "Paper Book")


def test_a_concept_declared_again_inside_a_chain_is_refused(listing) -> None:
	listing(
		f"{_P_CODEX}/Facet/Facet.mdai",
		f"{_Q_SHELLS}/Facet/Variants/Book/Book.mdai",
		f"{_R_SHELLS}/Facet/Variants/Book/Variants/Paper Book/Paper Book.mdai",
	)
	(problem,) = concept_py_module.concept_graph_problems()
	assert problem["sentence"].startswith("@Book is declared again without its `@Promise Facet`")
	assert problem["paths"] == [f"{_Q_SHELLS}/Facet/Variants/Book/Book.mdai"]
	assert " Book" not in concept_py_module.facet_chains()


def test_two_shells_that_lead_to_each_other_end(listing) -> None:
	listing(
		f"{_Q_SHELLS}/Left/Variants/Right/Right.mdai",
		f"{_R_SHELLS}/Right/Variants/Left/Left.mdai",
	)
	assert concept_py_module.folder_ancestry(
		tuple(f"{_Q_SHELLS}/Left/Variants/Right".split("/"))
	) == ("Left", "Right", "Left", "Right")


def test_a_moved_ecosystem_is_read_again_only_once_forgotten(listing, monkeypatch) -> None:
	listing(
		"Subconcepts/Cultivar/Instances/P/Facet/Facet.mdai",
		"Subconcepts/Cultivar/Instances/P/Facet/Variants/Old Kind/Old Kind.mdai",
	)
	assert " Old Kind" in concept_py_module.facet_chains()

	monkeypatch.setattr(
		py_lib_py_module,
		"listed_paths",
		lambda name=None: [
			"Subconcepts/Cultivar/Instances/P/Facet/Facet.mdai",
			"Subconcepts/Cultivar/Instances/P/Facet/Variants/New Kind/New Kind.mdai",
		],
	)
	assert " Old Kind" in concept_py_module.facet_chains()

	concept_py_module.forget_ecosystem()
	assert list(concept_py_module.facet_chains()) == [" Facet", " New Kind"]
	assert concept_py_module._promise_facet_stems() == {"Facet", "New Kind"}


def test_body_renames_follow_the_cultivar_walk_suffixes() -> None:
	assert (
		concept_py_module._CONCEPT_RENAME_SUFFIXES
		is cultivar_py_module.WALK_SCOPE_SUFFIXES
	)
	assert concept_py_module.compute_body_renames(
		{
			"dir/Alpha.ts": "dir/Beta.ts",
			"dir/Gamma.tsx": "dir/Delta.tsx",
			"dir/Epsilon.js": "dir/Zeta.js",
			"dir/Eta.json": "dir/Theta.json",
			"dir/Iota.mdai": "dir/Kappa.mdai",
			"dir/Lambda.py": "dir/Mu.py",
			"dir/Nu.md": "dir/Xi.md",
			"dir/_Omicron.py": "dir/_Pi.py",
			"dir/Rho.mdai": "dir/Rho.mdai",
		}
	) == {
		"Alpha": "Beta",
		"Gamma": "Delta",
		"Epsilon": "Zeta",
		"Eta": "Theta",
		"Iota": "Kappa",
		"Lambda": "Mu",
	}


# A `@Py Module` and a `@Ts Module` are each named in code by `@Concept - Programmatic Name`,
# so a rename of either gives the name old and new.
@pytest.mark.parametrize(
	("old_path", "new_path", "renames"),
	[
		(
			"dir/Backroom Widget Py Module.py",
			"dir/Stockroom Widget Py Module.py",
			{"backroom_widget_py_module": "stockroom_widget_py_module"},
		),
		(
			"dir/Gift Wrap Ts Module.ts",
			"dir/Gift Box Ts Module.ts",
			{"gift_wrap_ts_module": "gift_box_ts_module"},
		),
	],
)
def test_a_renamed_facet_file_of_code_is_followed_by_its_programmatic_name(
	old_path: str, new_path: str, renames: dict[str, str]
) -> None:
	assert concept_py_module.compute_programmatic_renames({old_path: new_path}) == renames


# A renamed folder is listed file by file. Each `@Code File` in it is
# followed wherever it lands, a `@Py Module Test` as its `@Py Module` is, and no
# `@Concept - Programmatic Name` is written for an `@Mdai File`.
def test_each_code_file_of_a_renamed_folder_is_followed_wherever_it_lands() -> None:
	assert concept_py_module.compute_programmatic_renames(
		{
			"old/Backroom Widget/Backroom Widget.mdai": "new/Stockroom Widget/Stockroom Widget.mdai",
			"old/Backroom Widget/Backroom Widget Py Module.py": "new/Stockroom Widget/Stockroom Widget Py Module.py",
			"old/Backroom Widget/Backroom Widget Py Module Test.py": "new/Stockroom Widget/Stockroom Widget Py Module Test.py",
			"old/Backroom Widget/Backroom Widget Py Module Wrapper.mdai": "new/Stockroom Widget/Stockroom Widget Py Module Wrapper.mdai",
		}
	) == {
		"backroom_widget_py_module": "stockroom_widget_py_module",
		"backroom_widget_py_module_test": "stockroom_widget_py_module_test",
	}


# No `@Concept - Programmatic Name` changes: the file moved and kept its name, the rename
# changed a capital alone, the file is plain at one end or both, or it is not
# code in one language before the rename and after it.
@pytest.mark.parametrize(
	("old_path", "new_path"),
	[
		("old/Backroom Widget Py Module.py", "new/Backroom Widget Py Module.py"),
		("dir/Backroom Widget Py Module.py", "dir/Backroom widget Py Module.py"),
		("dir/price_list.py", "dir/price_board.py"),
		("dir/till_receipt.ts", "dir/sales_slip.ts"),
		("dir/ledger.py", "dir/Ledger Py Module.py"),
		("dir/Ledger Py Module.py", "dir/ledger.py"),
		("dir/Backroom Widget.mdai", "dir/Stockroom Widget.mdai"),
		("dir/Price List Py Module.py", "dir/Price List Notes.txt"),
		("dir/Gift Wrap Ts Module.ts", "dir/Gift Wrap Py Module.py"),
	],
)
def test_a_move_that_changes_no_programmatic_name_gives_none(old_path: str, new_path: str) -> None:
	assert concept_py_module.compute_programmatic_renames({old_path: new_path}) == {}


# A `@Concept - Programmatic Name` takes the new one wherever it is written: a Python
# import and the code that calls it by that name, a TypeScript import, a
# `pycli` call and a line of prose. Two renames given at once each apply.
def test_a_programmatic_name_takes_the_new_name_wherever_it_is_written() -> None:
	renames = {
		"backroom_widget_py_module": "stockroom_widget_py_module",
		"gift_wrap_ts_module": "gift_box_ts_module",
	}
	text = (
		"import backroom_widget_py_module\n"
		"from backroom_widget_py_module import count\n"
		"total = backroom_widget_py_module.count()\n"
		"import { wrap } from \"gift_wrap_ts_module\";\n"
		"Run `pycli backroom_widget_py_module` before the till opens.\n"
	)
	assert concept_py_module.programmatic_rename(text, renames=renames) == (
		text.replace("backroom_widget_py_module", "stockroom_widget_py_module").replace(
			"gift_wrap_ts_module", "gift_box_ts_module"
		),
		5,
	)


# A name is matched whole: a longer name that holds the old one is another
# file's, and is left.
def test_a_longer_name_that_holds_the_old_one_is_left() -> None:
	text = "Run `spare_backroom_widget_py_module`, then `backroom_widget_py_module_test`.\n"
	assert concept_py_module.programmatic_rename(
		text, renames={"backroom_widget_py_module": "stockroom_widget_py_module"}
	) == (text, 0)


def test_text_comes_back_as_it_was_when_no_name_changed() -> None:
	text = "import backroom_widget_py_module\n"
	assert concept_py_module.programmatic_rename(text, renames={}) == (text, 0)


@pytest.mark.parametrize("under", ["Subconcepts/Cultivar/Instances/P/Subconcepts", "Artifacts"])
def test_a_rename_target_is_a_concept_folder_and_never_a_file(tmp_path, monkeypatch, under: str) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	collector = tmp_path / under
	folder = collector / "Thing"
	folder.mkdir(parents=True)
	promise_facet = folder / "Thing.mdai"
	facet = folder / "Thing Skill.mdai"
	flat = collector / "Flat.mdai"
	code = collector / "Flat.py"
	for path in (promise_facet, facet, flat, code):
		path.write_text("x", encoding="utf-8")

	assert concept_py_module.validate_concept_target(folder) is None
	assert "not found" in concept_py_module.validate_concept_target(collector / "Missing")
	for bare in (flat, code):
		assert "sits bare in a `@Collector`" in concept_py_module.validate_concept_target(bare)
	for inside in (promise_facet, facet):
		assert "rename that folder" in concept_py_module.validate_concept_target(inside)


def test_the_application_and_the_package_have_their_own_renames(tmp_path, monkeypatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	package = tmp_path / py_bootstrap.CULTIVAR_INSTANCES / "Shop"
	package.mkdir(parents=True)
	assert "`@Rename a Grove`" in concept_py_module.validate_concept_target(tmp_path)
	assert "`@Rename a Cultivar`" in concept_py_module.validate_concept_target(package)


def test_the_collector_and_a_cached_copy_are_out_of_reach(tmp_path, monkeypatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	for folder in (tmp_path / "Artifacts", tmp_path / ".cache/artifact-snapshot/Artifacts/Thing"):
		folder.mkdir(parents=True, exist_ok=True)
		(folder / f"{folder.name}.mdai").write_text("x", encoding="utf-8")
		assert concept_py_module.validate_concept_target(folder) is not None


def test_a_work_grove_uses_its_primary_name_and_its_own_files(test_grove: Path, monkeypatch) -> None:
	original = concept_py_module.grove_promise_facet()
	original.with_name(f"{original.stem} Charter.mdai").unlink(missing_ok=True)
	name = "Recipe Book Narrative"
	primary = test_grove.with_name(name)
	original.unlink()
	(test_grove / f"{name}.mdai").write_text(f"# {name}\n\nA book of recipes.\n", encoding="utf-8")
	# Without the folder name this could be the last surviving `@Narrative` of Recipe Book.
	with pytest.raises(ValueError, match="at the root"):
		concept_py_module.grove_promise_facet()
	charter = test_grove / f"{name} Charter.mdai"
	charter.write_text(f"# {name} Charter\n", encoding="utf-8")
	assert concept_py_module.grove_promise_facet().stem == name
	ingredients = concept_py_module.path_to_concept("Facet") / "Variants/Ingredients/Ingredients.mdai"
	ingredients.parent.mkdir(parents=True)
	ingredients.write_text("# Ingredients\n", encoding="utf-8")
	(test_grove / f"{name} Ingredients.json").write_text("[]\n", encoding="utf-8")
	commit = version_control_py_module.commit_paths(["."], message="Name the recipe book")
	without_charter = frozenset(version_control_py_module.tracked_paths(commit=commit)) - {charter.name}
	assert concept_py_module.grove_promise_facet(paths=without_charter).stem == name
	test_grove.rename(primary)
	work = primary / ".worktrees/pocket"
	version_control_worktree_py_module.open_worktree(work, name="work/pocket", commit=commit, root=primary)
	for root in (primary, work):
		monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
		concept_py_module.forget_ecosystem()
		promise = root / f"{name}.mdai"
		charter = root / f"{name} Charter.mdai"
		# In either real copy the folder alone settles even a single-file snapshot.
		assert concept_py_module.grove_promise_facet(paths=frozenset({promise.name})) == promise
		assert concept_py_module.path_to_concept(name) == root
		for token in (name, "recipe_book_narrative", promise, root, ".", f"`@{name} - Promises`"):
			found = concept_py_module.Concept.parse(token)
			assert (found.name, found.facet, found.path) == (name, "Promise Facet", promise)
			assert found.sibling("Charter").path == charter
		for token in (charter, "recipe_book_narrative_charter"):
			found = concept_py_module.Concept.parse(token)
			assert (found.name, found.facet, found.path) == (name, "Charter", charter)
			assert found.sibling("Promise Facet").path == promise
		for token in (f"{name} Ingredients", "recipe_book_narrative_ingredients"):
			found = concept_py_module.Concept.parse(token)
			assert (found.name, found.facet, found.path) == (name, "Ingredients", root / f"{name} Ingredients.json")


@pytest.mark.parametrize("name", ["Book", "book", "Book Charter"])
def test_a_duplicate_stem_names_both_files_instead_of_trying_another_spelling(listing, name: str) -> None:
	other = f"{_P_CODEX}/{name}/{name}.mdai"
	listing(
		f"{_P_CODEX}/Facet/Facet.mdai",
		f"{_P_CODEX}/Facet/Variants/Charter/Charter.mdai",
		f"{name}.mdai", other,
	)
	with pytest.raises(RuntimeError, match="multiple file paths") as error:
		concept_py_module.Concept.parse(name)
	assert f"'{name}.mdai'" in str(error.value)
	assert other in str(error.value)


def test_a_facet_argument_replaces_the_facet_the_value_names() -> None:
	concept_py_module.forget_ecosystem()
	promise_facet = concept_py_module.path_to_file("System Probe")
	py_module = concept_py_module.path_to_file("System Probe Py Module")
	py_module_wrapper = concept_py_module.path_to_file("System Probe Py Module Wrapper")
	for value in ("System Probe", "System Probe Py Module", promise_facet, py_module, py_module_wrapper):
		parsed = concept_py_module.Concept.parse(value, facet="Py Module Wrapper")
		assert (parsed.name, parsed.facet, parsed.path) == (
			"System Probe", "Py Module Wrapper", py_module_wrapper,
		)
	for value in ("System Probe Py Module", py_module):
		parsed = concept_py_module.Concept.parse(value, facet="Promise Facet")
		assert (parsed.name, parsed.facet, parsed.path) == ("System Probe", "Promise Facet", promise_facet)
	with pytest.raises(RuntimeError):
		concept_py_module.Concept.parse("System Probe", facet="Ts Script")
	concept_py_module.forget_ecosystem()


def test_promise_and_promise_facet_each_have_a_plainly_named_file(listing) -> None:
	listing(
		f"{_P_CODEX}/Facet/Facet.mdai",
		f"{_P_CODEX}/Facet/Variants/Promise Facet/Promise Facet.mdai",
		f"{_P_CODEX}/Facet/Variants/Standard/Standard.mdai",
		f"{_P_CODEX}/Facet/Variants/Promise Facet/Promise Facet Standard.mdai",
		f"{_P_CODEX}/Promise/Promise.mdai",
	)
	assert " Promise Facet" not in concept_py_module.facet_chains()
	for name in ("Promise", "Promise Facet"):
		plain = concept_py_module.Concept.parse(name)
		assert plain.name == plain.to_string() == name
		assert plain.facet == "Promise Facet"
		assert plain.path.name == f"{name}.mdai"
		assert plain.path.parent.name == name
		assert plain.sibling("promise_facet").path == plain.path
		assert concept_py_module.Concept.parse(plain.to_programmatic()).path == plain.path
	standard = concept_py_module.Concept.parse("Promise Facet Standard")
	assert standard.sibling("Promise Facet").path == concept_py_module.Concept.parse("Promise Facet").path


@pytest.mark.parametrize(("name", "facet"), [("Promise", "Facet"), ("Grove", "Charter")])
def test_a_file_in_another_concepts_folder_cannot_be_a_sibling(listing, name: str, facet: str) -> None:
	listing(
		f"{_P_CODEX}/Facet/Facet.mdai",
		f"{_P_CODEX}/Facet/Variants/Charter/Charter.mdai",
		f"{_P_CODEX}/Facet/Variants/Standard/Standard.mdai",
		f"{_P_CODEX}/{name}/{name}.mdai",
		f"{_P_CODEX}/{name}/{name} Standard.mdai",
		f"{_P_CODEX}/{name} {facet}/{name} {facet}.mdai",
	)
	owner = concept_py_module.Concept.parse(f"{name} {facet}")
	assert owner.name == f"{name} {facet}"
	with pytest.raises(RuntimeError, match="belongs to"):
		concept_py_module.Concept.parse(name).sibling(facet)
	with pytest.raises(RuntimeError, match="belongs to"):
		concept_py_module.Concept.parse(f"{name} Standard", facet=facet)


def test_a_requested_file_is_named_even_when_its_concept_is_missing(listing) -> None:
	listing(
		f"{_P_CODEX}/Facet/Facet.mdai",
		f"{_P_CODEX}/Facet/Variants/Standard/Standard.mdai",
	)
	with pytest.raises(RuntimeError, match="Missing Book Standard"):
		concept_py_module.Concept.parse("Missing Book", facet="Standard")
