import json
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

import py_bootstrap
import artifact_history_py_module
import bring_staging_in_py_module
import grove_version_control_py_module
import install_what_arrived_py_module
import rename_a_concept_py_module
import sync_a_grove_py_module
import version_control_py_module
import system_probe_py_module
import sync_probe_caches_py_module


def test_the_local_typescript_map_keeps_each_readers_names(tmp_path: Path) -> None:
	old = "Subconcepts/Cultivar/Instances/Shelf/Memo Ts Module.ts"
	new = old.replace("/Shelf/", "/Shop/")
	editor, gate = tmp_path / "editor", tmp_path / "gate"
	cache = ".cache/tsconfig.paths.json"
	for folder in (editor, gate):
		sync_probe_caches_py_module.write_tsconfig_paths(folder, paths=[old, "root.ts"])
	before = (gate / cache).stat().st_mtime_ns
	sync_probe_caches_py_module.write_tsconfig_paths(gate, paths=[old])
	assert (gate / cache).stat().st_mtime_ns == before
	sync_probe_caches_py_module.write_tsconfig_paths(editor, paths=[new])
	with pytest.raises(RuntimeError, match="duplicate"):
		sync_probe_caches_py_module.write_tsconfig_paths(editor, paths=[new, old])
	for root, expected in ((editor, new), (gate, old)):
		assert json.loads((root / cache).read_bytes())["compilerOptions"]["paths"] == {"memo_ts_module": ["../" + expected]}
		assert not (root / "tsconfig.paths.json").exists()


def test_tsconfig_paths_orders_by_programmatic_name() -> None:
	# "A 2" sorts before "A1" as a `@Concept - Name` (space before "1"), and after
	# it as a programmatic name ("a_2" after "a1", because "_" sorts after "1").
	system_probe_records = [
		{"concept": "A 2", "path": "second.ts"},
		{"concept": "A1", "path": "first.ts"},
	]

	text = sync_probe_caches_py_module._render_tsconfig_paths(system_probe_records)

	assert text == (
		"{\n"
		'  "compilerOptions": {\n'
		'    "paths": {\n'
		'      "a1_ts_module": [\n'
		'        "./first.ts"\n'
		"      ],\n"
		'      "a_2_ts_module": [\n'
		'        "./second.ts"\n'
		"      ]\n"
		"    }\n"
		"  }\n"
		"}\n"
	)


def test_tsconfig_paths_rejects_a_duplicate_name() -> None:
	# Spaces become underscores, so one `@Concept - Name` collides with the other.
	system_probe_records = [
		{"concept": "Foo Bar", "path": "one.ts"},
		{"concept": "Foo_Bar", "path": "two.ts"},
	]

	with pytest.raises(RuntimeError) as raised:
		sync_probe_caches_py_module._render_tsconfig_paths(system_probe_records)

	message = str(raised.value)
	assert "foo_bar_ts_module" in message
	assert "one.ts" in message
	assert "two.ts" in message


def test_an_artifact_never_reaches_an_output(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	system_probe_records = [
		{"concept": "Kept", "path": "Subconcepts/Cultivar/Instances/P/Kept/Kept Ts Module.ts"},
		{
			"concept": "Note",
			"path": "Subconcepts/Cultivar/Instances/P/Kept/Artifacts/Note/Note Ts Module.ts",
		},
	]
	monkeypatch.setattr(
		sync_probe_caches_py_module,
		"probe_system",
		lambda **kwargs: {"system_probe_records": list(system_probe_records)},
	)
	monkeypatch.setattr(
		sync_probe_caches_py_module,
		"_parse_and_validate_declaration_file",
		lambda path: sync_probe_caches_py_module._DeclarationArguments(
			probe_filter="--facet ts_module",
			template_config=sync_probe_caches_py_module._TEMPLATES["tsconfig_paths"],
			output_path=tmp_path / "paths.json",
		),
	)

	_, text = sync_probe_caches_py_module._render_probe_cache_file(
		declaration_path=tmp_path / "declaration.mdai", system_probe_records=[]
	)

	assert "kept_ts_module" in text
	assert "note_ts_module" not in text


def test_stale_outputs_compares_the_same_files_it_renders(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	rendered = {
		"current.mdai": "# current\n",
		"crlf.json": "{\n}\n",
		"changed.mdai": "# changed\nnew\n",
		"missing.mdai": "# missing\n",
	}
	files = {
		"current.mdai": b"# current\n",
		"crlf.json": b"{\r\n}\r\n",
		"changed.mdai": b"# changed\nold\n",
	}
	(tmp_path / "changed.mdai").write_text(rendered["changed.mdai"])
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(sync_probe_caches_py_module, "_committed_render", lambda files: rendered)

	assert sync_probe_caches_py_module.stale_outputs(files) == [
		"changed.mdai",
		"missing.mdai",
	]
	assert not (tmp_path / "missing.mdai").exists()


def test_one_scan_serves_every_declaration(monkeypatch: pytest.MonkeyPatch) -> None:
	scanned = [
		{
			"cultivar": "P",
			"path": f"Subconcepts/Cultivar/Instances/P/{name}/{name} Probe Cache.mdai",
			"facet": "probe_cache",
			"facet_chain": ["facet", "probe_cache"],
			"concept": name,
			"concept_kind": "instance",
			"parent_concept": "Concept",
		}
		for name in ("First", "Second")
	]
	scans: list[int] = []
	given_system_probe_records: list[list[dict]] = []

	def scan(**kwargs) -> list[dict]:
		scans.append(1)
		return scanned

	def refuse_scan() -> list[dict]:
		raise AssertionError("a probe scanned again though it was given each `@System Probe - Record`")

	def render(*, declaration_path: Path, system_probe_records: list[dict]) -> tuple[Path, str]:
		given_system_probe_records.append(system_probe_records)
		return declaration_path, ""

	monkeypatch.setattr(sync_probe_caches_py_module, "scan_system_probe_records", scan)
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", refuse_scan)
	monkeypatch.setattr(sync_probe_caches_py_module, "_render_probe_cache_file", render)

	rendered = sync_probe_caches_py_module.render_files({})

	assert [Path(path).stem for path in rendered] == [
		"First Probe Cache",
		"Second Probe Cache",
	]
	assert len(scans) == 1
	assert all(system_probe_records is scanned for system_probe_records in given_system_probe_records)


def test_an_open_merge_leaves_each_output_alone(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(version_control_py_module, "merge_in_progress", lambda **kwargs: True)
	monkeypatch.setattr(sync_probe_caches_py_module, "_committed_render", lambda files: pytest.fail("ran early"))
	with pytest.raises(RuntimeError, match="open merge"):
		sync_probe_caches_py_module.generate_all()


def _declaration(tmp_path: Path, *, probe_filter: str = "--facet spec", extra_fields: tuple[str, ...] = ()) -> Path:
	name = "Book Probe Cache"
	path = tmp_path / f"{name}.mdai"
	path.write_text(
		"\n".join(
			[
				f"# {name}",
				"",
				"---",
				"",
				"## Cache Declaration",
				"",
				"### probe_filter",
				"",
				probe_filter,
				"",
				"### entry_template",
				"",
				"definition_entry",
				*extra_fields,
				"",
			]
		),
		encoding="utf-8",
	)
	return path


def test_the_template_chooses_what_to_read(tmp_path: Path) -> None:
	declaration = _declaration(tmp_path, probe_filter="--facet spec --read text")
	with pytest.raises(ValueError, match="Omit --read"):
		sync_probe_caches_py_module._render_probe_cache_file(declaration_path=declaration, system_probe_records=[])


def test_an_output_without_a_root_name_sits_beside_its_declaration(tmp_path: Path) -> None:
	declaration = _declaration(tmp_path)

	arguments = sync_probe_caches_py_module._parse_and_validate_declaration_file(declaration)

	assert arguments.output_path == declaration.parent / "Book Probe Cache Output.mdai"


def test_a_root_name_lands_at_the_grove_root(tmp_path: Path) -> None:
	arguments = sync_probe_caches_py_module._parse_and_validate_declaration_file(
		_declaration(
			tmp_path, extra_fields=("", "### root_output_name", "", "book.json")
		)
	)

	assert arguments.output_path == py_bootstrap.GROVE_FOLDER_ROOT / "book.json"


def test_output_paths_reads_committed_declarations_without_rendering(test_grove: Path) -> None:
	declaration = _find(test_grove, name="Ts Module Probe Cache.mdai")
	declaration.unlink()
	assert test_grove / "tsconfig.paths.json" in sync_probe_caches_py_module.output_paths()


def test_a_root_name_with_a_folder_is_refused(tmp_path: Path) -> None:
	declaration = _declaration(
		tmp_path, extra_fields=("", "### root_output_name", "", "sub/example.json")
	)

	with pytest.raises(ValueError, match="bare file name"):
		sync_probe_caches_py_module._parse_and_validate_declaration_file(declaration)


def _file_with_headings(tmp_path: Path, *, second_body: str) -> dict:
	(tmp_path / "Sample.mdai").write_text(
		"# Sample\n\n"
		"A definition line.\n\n"
		"---\n\n"
		"## First Heading\n\n"
		"First body.\n\n"
		"---\n\n"
		f"## Second Heading\n\n{second_body}\n",
		encoding="utf-8",
	)
	return {
		"mdai_file_title": "Sample",
		"definition": "A definition line.",
		"path": "Sample.mdai",
	}


def test_a_body_entry_carries_each_mdai_heading_two_levels_down(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	system_probe_record = _file_with_headings(
		tmp_path, second_body="Second body.\n\n### Nested Heading\n\nNested body."
	)

	lines = sync_probe_caches_py_module._render_body_entry(system_probe_record)

	assert lines == [
		"### `@Sample`",
		"A definition line.",
		"",
		"#### First Heading",
		"First body.",
		"",
		"#### Second Heading",
		"Second body.",
		"",
		"##### Nested Heading",
		"Nested body.",
		"",
	]


def test_a_body_entry_refuses_an_mdai_heading_it_cannot_shift(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	system_probe_record = _file_with_headings(
		tmp_path,
		second_body="### Three\n\n#### Four\n\n##### Five\n\nToo deep to carry.",
	)

	with pytest.raises(ValueError, match="too deep"):
		sync_probe_caches_py_module._render_body_entry(system_probe_record)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# A sync writes an index, and whoever can read the folder reads it next.
def test_a_written_output_takes_the_mode_of_any_new_file(tmp_path: Path) -> None:
	output = tmp_path / "Book Probe Cache Output.mdai"
	output.write_bytes(b"old\n")
	plain = tmp_path / "plain.mdai"
	plain.write_bytes(b"")

	sync_probe_caches_py_module._write_output(output, data=b"new\n")

	assert output.read_bytes() == b"new\n"
	assert output.stat().st_mode == plain.stat().st_mode
	assert {path.name for path in tmp_path.iterdir()} == {output.name, plain.name}


# A sync changed two outputs, removed one and added one, and its commit was
# refused once each was prepared. Before the sync put them back, someone
# saved a line of their own in one of them.
def test_putting_back_leaves_a_later_edit_with_whoever_made_it(tmp_path: Path) -> None:
	found = {
		"changed.mdai": b"committed\n",
		"theirs.mdai": b"committed\n",
		"removed.mdai": b"committed\n",
		"added.mdai": None,
	}
	outputs = {
		"changed.mdai": b"rendered\n",
		"theirs.mdai": b"rendered\n",
		"removed.mdai": None,
		"added.mdai": b"rendered\n",
	}
	_git("init", "-q", root=tmp_path)
	_hold(tmp_path, files=found)
	_git("commit", "-q", "-m", "root", root=tmp_path)
	_hold(tmp_path, files=outputs)
	(tmp_path / "theirs.mdai").write_bytes(b"their line\n")

	left, others = sync_probe_caches_py_module._put_back(outputs, found=found, folder=tmp_path)

	assert (left, others) == ([], ["theirs.mdai"])
	assert _git("status", "--porcelain", root=tmp_path) == "M theirs.mdai"
	assert (tmp_path / "theirs.mdai").read_bytes() == b"their line\n"
	assert (tmp_path / "changed.mdai").read_bytes() == b"committed\n"
	assert (tmp_path / "removed.mdai").read_bytes() == b"committed\n"


# ...And the commit of another author still holds the index when the sync
# asks for its prepared path back. The sync asks again. A path it never gets
# back is named for whoever settles it.
@pytest.mark.parametrize(("refusals", "left"), [(1, []), (2, ["changed.mdai"])])
def test_putting_back_asks_again_while_another_commit_holds_the_index(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refusals: int, left: list[str]
) -> None:
	found = {"changed.mdai": b"committed\n"}
	outputs = {"changed.mdai": b"rendered\n"}
	_git("init", "-q", root=tmp_path)
	_hold(tmp_path, files=found)
	_git("commit", "-q", "-m", "root", root=tmp_path)
	_hold(tmp_path, files=outputs)
	unstage_paths = version_control_py_module.unstage_paths
	asked: list[list[str]] = []

	def held_at_first(paths: list[str], *, root: Path | None = None) -> None:
		asked.append(paths)
		if len(asked) <= refusals:
			raise RuntimeError("Unable to create index.lock")
		unstage_paths(paths, root=root)

	monkeypatch.setattr(version_control_py_module, "unstage_paths", held_at_first)
	monkeypatch.setattr(sync_probe_caches_py_module, "_UNSTAGE_PAUSES", (0.0, 0.0))

	assert sync_probe_caches_py_module._put_back(outputs, found=found, folder=tmp_path) == (left, [])
	assert len(asked) == 2
	assert (tmp_path / "changed.mdai").read_bytes() == b"committed\n"
	assert sorted(version_control_py_module.uncommitted_paths(root=tmp_path)) == left


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def _find(folder: Path, *, name: str) -> Path:
	path, = folder.rglob(name)
	return path


def _git(*args: str, root: Path) -> str:
	return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def _wording(root: Path, *, word: str, name: str = "First Book.mdai") -> Path:
	file = _find(root, name=name)
	lines = file.read_text().splitlines()
	lines[2] = word
	file.write_text("\n".join(lines) + "\n")
	return file


def _verify(root: Path, *, word: str, change: str) -> None:
	cache = _find(root, name="Book Probe Cache Output.mdai")
	assert word in cache.read_text()
	assert _git("rev-parse", "HEAD^", root=root) == change
	assert _git("diff", "--name-only", change, "HEAD", root=root) == cache.relative_to(root).as_posix()
	assert sync_probe_caches_py_module.stale_outputs() == []
	assert not sync_probe_caches_py_module.generate_all()["committed"]


def test_only_the_committed_wording_reaches_an_output(library: Path) -> None:
	file = _wording(library, word="A new edition.")
	report = grove_version_control_py_module.commit_writeset_result([file], message="Update the book")
	assert report["cache_commit"] == version_control_py_module.current_commit()
	_verify(library, word="A new edition.", change=report["committed"])
	assert grove_version_control_py_module.commit_writeset_result([file], message="Same again") == {
		"committed": report["cache_commit"]
	}


def test_private_rename_and_shared_commit_both_leave_the_drafts_alone(library: Path, monkeypatch) -> None:
	servers = _find(library, name="Remote Machine.mdai").parent / "Artifacts"
	server = servers / "Bakery Server/Bakery Server.mdai"
	server.parent.mkdir(parents=True)
	server.write_text("# Bakery Server\n")
	artifact_history_py_module.commit_paths([server.relative_to(library).as_posix()], message="Add a server")
	_wording(library, word="Uncommitted book.")
	_find(library, name="Ts Module Probe Cache.mdai").unlink()
	generator = _find(library, name="Sync Probe Caches Py Module.py")
	generator.write_text("raise RuntimeError('Uncommitted generator')\n")
	before = version_control_py_module.current_commit()
	with monkeypatch.context() as patch:
		patch.setattr(sync_probe_caches_py_module, "generate_all", lambda **kwargs: pytest.fail("private sync"))
		rename_a_concept_py_module.rename(old_path=server.parent.relative_to(library).as_posix(), new_name="Shop Server")
	assert version_control_py_module.current_commit() == before
	assert (servers / "Shop Server/Shop Server.mdai").is_file()
	readme = library / "README.md"
	readme.write_text("One unrelated change\n")
	result = grove_version_control_py_module.commit_writeset_result([readme], message="Change the README")
	assert result == {"committed": version_control_py_module.current_commit(), "regenerated": True}
	assert not sync_probe_caches_py_module.generate_all()["committed"]
	assert "Uncommitted book." not in _find(library, name="Book Probe Cache Output.mdai").read_text()
	assert (library / "tsconfig.paths.json").is_file()


def test_a_staged_output_survives_and_a_retry_removes_it_after_its_declaration(test_grove: Path) -> None:
	output = test_grove / "tsconfig.paths.json"
	original = output.read_bytes()
	output.write_text("draft")
	_git("add", output.name, root=test_grove)
	output.write_bytes(original)
	declaration = _find(test_grove, name="Ts Module Probe Cache.mdai")
	declaration.unlink()
	report = grove_version_control_py_module.commit_writeset_result([declaration], message="Remove the declaration")
	assert output.name in report["regenerate_error"]
	assert "sync_probe_caches_py_script" in report["regenerate_error"]
	assert report["committed"] == version_control_py_module.current_commit()
	assert _git("show", ":" + output.name, root=test_grove) == "draft"
	assert output.read_bytes() == original
	_git("restore", "--staged", "--", output.name, root=test_grove)
	assert sync_probe_caches_py_module.generate_all()["committed"]
	assert not output.exists()
	assert not version_control_py_module.holds_path(output.name, commit=version_control_py_module.current_commit())


def test_a_failed_render_keeps_the_author_commit_and_no_partial_outputs(library: Path, monkeypatch) -> None:
	generator = _find(library, name="Sync Probe Caches Py Module.py")
	generator.write_text(generator.read_text().replace(
		"outputs[rel] = text",
		'outputs[rel] = text\n\t\tif os.environ.get("STOP_AFTER_ONE"):\n\t\t\traise RuntimeError("interrupted")',
	))
	before = version_control_py_module.commit_paths([generator.relative_to(library).as_posix()], message="Trial generator")
	file = _wording(library, word="After a retry.")
	with monkeypatch.context() as patch:
		patch.setenv("STOP_AFTER_ONE", "1")
		report = grove_version_control_py_module.commit_writeset_result([file], message="Change a book")
	assert "interrupted" in report["regenerate_error"]
	assert version_control_py_module.current_commit() == report["committed"]
	assert version_control_py_module.changed_paths(old=before, new=report["committed"]) == [file.relative_to(library).as_posix()]
	assert not version_control_py_module.uncommitted_paths()
	assert sync_probe_caches_py_module.generate_all()["committed"]
	_verify(library, word="After a retry.", change=report["committed"])


# Someone commits new wording for a book...
# ...But the commit of the outputs is refused...
#     ...Because a hook turns its message away once the output is prepared.
#     ...Because the commit stops before anything is prepared.
# ...And the retry the report names completes the update once the cause is gone.
@pytest.mark.parametrize("prepared", [True, False])
def test_a_refused_cache_commit_leaves_the_folder_ready_for_its_retry(library: Path, monkeypatch, prepared: bool) -> None:
	cache = _find(library, name="Book Probe Cache Output.mdai")
	found = cache.read_bytes()
	file = _wording(library, word="After a refusal.")
	with _refused_cache_commit(library, monkeypatch=monkeypatch, prepared=prepared):
		report = grove_version_control_py_module.commit_writeset_result([file], message="Change a book")
	assert "refused for this test" in report["regenerate_error"]
	assert "Each output is as it was before the sync." in report["regenerate_error"]
	assert "sync_probe_caches_py_script" in report["regenerate_error"]
	assert version_control_py_module.current_commit() == report["committed"]
	assert cache.read_bytes() == found
	assert not version_control_py_module.uncommitted_paths()
	assert sync_probe_caches_py_module.generate_all()["committed"]
	_verify(library, word="After a refusal.", change=report["committed"])


# ...And when another author changes a second book before anyone retries,
# that author's commit brings both wordings into the index.
def test_a_later_commit_to_the_same_sources_completes_a_refused_cache_update(library: Path, monkeypatch) -> None:
	first = _wording(library, word="First wording.")
	with _refused_cache_commit(library, monkeypatch=monkeypatch, prepared=True):
		refused = grove_version_control_py_module.commit_writeset_result([first], message="Change a book")
	assert "regenerate_error" in refused
	second = _wording(library, word="Second wording.", name="Second Book.mdai")
	report = grove_version_control_py_module.commit_writeset_result([second], message="Change another book")
	assert report["cache_commit"] == version_control_py_module.current_commit()
	assert "First wording." in _find(library, name="Book Probe Cache Output.mdai").read_text()
	_verify(library, word="Second wording.", change=report["committed"])


@pytest.mark.parametrize("workflow", ["staging", "source"])
def test_the_merge_runs_the_incoming_generator_on_the_chosen_resolution(library: Path, monkeypatch, workflow: str) -> None:
	monkeypatch.setattr(install_what_arrived_py_module, "install_after_merge", lambda result, **kwargs: result)
	source = library.parent / "source"
	_git("clone", "-q", str(library), str(source), root=library)
	generator = _find(source, name="Sync Probe Caches Py Module.py")
	generator.write_text(generator.read_text().replace('definition or ""', '(definition or "").replace("Chosen wording.", "New generator.")'))
	_wording(source, word="Incoming wording.")
	version_control_py_module.commit_paths(["."], message="Change the generator and book", root=source)
	_wording(library, word="Local wording.")
	version_control_py_module.commit_paths(["."], message="Local book")
	if workflow == "staging":
		_git("fetch", str(source), "HEAD:refs/heads/staging", root=library)
		opened = bring_staging_in_py_module.bring_staging_in(open_merge=True)
		conclude = bring_staging_in_py_module.conclude_merge
	else:
		opened = sync_a_grove_py_module.sync_a_grove(source=str(source), open_merge=True)
		conclude = sync_a_grove_py_module.conclude_sync
	assert opened["status"] == "opened"
	book = _find(library, name="First Book.mdai")
	book.write_text("# First Book\n\nChosen wording.\n")
	result = conclude()
	assert result["regenerated"], result
	assert result["cache_commit"] == result["head"] == version_control_py_module.current_commit()
	merge = _git("rev-parse", "HEAD^", root=library)
	assert len(_git("show", "-s", "--format=%P", merge, root=library).split()) == 2
	_verify(library, word="New generator.", change=merge)


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# A library keeps an index of the books it lends.
@pytest.fixture
def library(test_grove: Path) -> Path:
	home = test_grove / "Subconcepts/Cultivar/Instances/Library"
	books = home / "Subconcepts/Book"
	books.mkdir(parents=True)
	(home / "Library.mdai").write_text("# Library\n\nLends books.\n")
	(books / "Book.mdai").write_text("# Book\n")
	_declaration(books, probe_filter="--facet spec --concept-kind instance --parent-concept Book")
	for name in ("First Book", "Second Book"):
		folder = books / "Instances" / name
		folder.mkdir(parents=True)
		(folder / f"{name}.mdai").write_text(f"# {name}\n\nFirst edition.\n")
	version_control_py_module.commit_paths(["."], message="Open the library")
	sync_probe_caches_py_module.generate_all()
	return test_grove


# The folder holds exactly these files, each prepared for a commit.
def _hold(folder: Path, *, files: dict[str, bytes | None]) -> None:
	for rel, data in files.items():
		if data is None:
			(folder / rel).unlink(missing_ok=True)
		else:
			(folder / rel).write_bytes(data)
	_git("add", "-A", root=folder)


# Git runs the hook once the paths are prepared, so a refusal there leaves
# them prepared. The other refusal comes before anything is prepared, as when
# another process holds the index.
@contextmanager
def _refused_cache_commit(root: Path, *, monkeypatch: pytest.MonkeyPatch, prepared: bool) -> Iterator[None]:
	if prepared:
		hook = root / ".git/hooks/commit-msg"
		hook.parent.mkdir(exist_ok=True)
		hook.write_text(
			'#!/bin/sh\ngrep -q "Generate probe cache" "$1" && { echo "refused for this test" >&2; exit 1; }\nexit 0\n'
		)
		hook.chmod(0o755)
		try:
			yield
		finally:
			hook.unlink()
		return
	commit_paths = version_control_py_module.commit_paths

	def refuse(paths: list[str], *, message: str, root: Path | None = None) -> str:
		if message.startswith("Generate probe cache"):
			raise RuntimeError("refused for this test")
		return commit_paths(paths, message=message, root=root)

	with monkeypatch.context() as patch:
		patch.setattr(version_control_py_module, "commit_paths", refuse)
		yield
