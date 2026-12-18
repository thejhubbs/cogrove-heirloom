from pathlib import Path

import pytest

import py_bootstrap
import system_probe_py_module
import sync_probe_caches_py_module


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


def test_stale_outputs_compares_rendered_text_with_disk(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	rendered = {
		"current.mdai": "# current\n",
		"crlf.json": "{\n}\n",
		"changed.mdai": "# changed\nnew\n",
		"missing.mdai": "# missing\n",
	}
	(tmp_path / "current.mdai").write_bytes(b"# current\n")
	(tmp_path / "crlf.json").write_bytes(b"{\r\n}\r\n")
	(tmp_path / "changed.mdai").write_bytes(b"# changed\nold\n")

	monkeypatch.setattr(sync_probe_caches_py_module, "scan_system_probe_records", lambda: [])
	monkeypatch.setattr(
		sync_probe_caches_py_module,
		"discover_declarations",
		lambda *, system_probe_records: [tmp_path / name for name in rendered],
	)
	monkeypatch.setattr(
		sync_probe_caches_py_module,
		"_render_probe_cache_file",
		lambda *, declaration_path, system_probe_records: (
			declaration_path,
			rendered[declaration_path.name],
		),
	)
	monkeypatch.setattr(
		sync_probe_caches_py_module.py_lib_py_module,
		"grove_path",
		lambda path: path.name,
	)

	assert sync_probe_caches_py_module.stale_outputs() == [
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

	def scan() -> list[dict]:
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

	rendered = sync_probe_caches_py_module._render_all()

	assert [path.stem for path, _text in rendered] == [
		"First Probe Cache",
		"Second Probe Cache",
	]
	assert len(scans) == 1
	assert all(system_probe_records is scanned for system_probe_records in given_system_probe_records)


def test_outputs_are_written_and_left_uncommitted_while_a_merge_is_open(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	output = tmp_path / "Book Output.mdai"
	commits: list[list[Path]] = []

	def commit_writeset(writeset: list[Path], *, message: str) -> str:
		commits.append(writeset)
		return "sha"

	monkeypatch.setattr(
		sync_probe_caches_py_module, "_render_all", lambda: [(output, "# Book Output\n")]
	)
	monkeypatch.setattr(
		sync_probe_caches_py_module.grove_version_control_py_module,
		"commit_writeset",
		commit_writeset,
	)
	monkeypatch.setattr(
		sync_probe_caches_py_module.version_control_py_module,
		"merge_in_progress",
		lambda: True,
	)

	during = sync_probe_caches_py_module.generate_all()

	assert output.read_text(encoding="utf-8") == "# Book Output\n"
	assert during["committed"] is False
	assert commits == []

	monkeypatch.setattr(
		sync_probe_caches_py_module.version_control_py_module,
		"merge_in_progress",
		lambda: False,
	)

	after = sync_probe_caches_py_module.generate_all()

	assert after["committed"] is True
	assert commits == [[output]]


def _declaration(tmp_path: Path, *, extra_fields: tuple[str, ...] = ()) -> Path:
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
				"--facet spec",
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


def test_output_paths_reads_declarations_without_rendering(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	declaration = _declaration(
		tmp_path, extra_fields=("", "### root_output_name", "", "book.json")
	)
	monkeypatch.setattr(
		sync_probe_caches_py_module, "discover_declarations", lambda: [declaration]
	)

	def refuse_render(**kwargs: object) -> None:
		raise AssertionError("output_paths rendered an output")

	monkeypatch.setattr(
		sync_probe_caches_py_module, "_render_probe_cache_file", refuse_render
	)

	assert sync_probe_caches_py_module.output_paths() == [
		py_bootstrap.GROVE_FOLDER_ROOT / "book.json"
	]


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
