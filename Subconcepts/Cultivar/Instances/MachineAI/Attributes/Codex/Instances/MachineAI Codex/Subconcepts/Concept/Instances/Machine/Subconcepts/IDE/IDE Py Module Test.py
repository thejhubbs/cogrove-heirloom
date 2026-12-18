from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401

import ide_py_module


_INSTANCE = """# Pad IDE

An editor.

---

## CLI

`pad`.

---

## URL Scheme

`padlink`.

---

## Extensions

`pad --add <path to .pkg> --quiet` installs from a packaged file, and `--quiet` keeps it from asking. `pad --show` lists each extension. `pad --drop <publisher.extension>` removes one.

---

## Recommended Extensions

`/.pad/wanted.json`, whose `wanted` lists each extension.
"""


@pytest.fixture
def instance(tmp_path: Path, monkeypatch) -> Path:
	path = tmp_path / "Pad IDE.mdai"
	path.write_text(_INSTANCE, encoding="utf-8")
	monkeypatch.setattr(ide_py_module, "instance_path", lambda: path)
	return path


def test_the_instance_is_the_one_ide() -> None:
	path = ide_py_module.instance_path()
	assert path.is_file()
	assert path.parent.parent.name == "Instances"
	assert path.parent.parent.parent.name == "IDE"


def test_the_filed_instance_gives_every_value() -> None:
	command = ide_py_module.cli()
	assert command and ide_py_module.url_scheme()
	assert ide_py_module.install_extension_line(Path("a.vsix"))[0] == command
	assert ide_py_module.list_extensions_line()[0] == command
	assert ide_py_module.uninstall_extension_line("local.one")[0] == command
	assert ide_py_module.recommended_extensions_path()
	assert ide_py_module.recommended_extensions_text([]).endswith("\n")


def test_the_cli_and_scheme_are_the_first_code_span_of_their_heading(instance) -> None:
	assert ide_py_module.cli() == "pad"
	assert ide_py_module.url_scheme() == "padlink"


def test_each_extension_line_is_read_in_the_order_of_the_template(instance) -> None:
	assert ide_py_module.install_extension_line(Path("/a b/x.pkg")) == ["pad", "--add", "/a b/x.pkg", "--quiet"]
	assert ide_py_module.list_extensions_line() == ["pad", "--show"]
	assert ide_py_module.uninstall_extension_line("local.one") == ["pad", "--drop", "local.one"]


def test_a_missing_value_names_the_heading(instance) -> None:
	instance.write_text(_INSTANCE.replace("`padlink`.", "None given."), encoding="utf-8")
	with pytest.raises(ide_py_module.IdeError, match="URL Scheme"):
		ide_py_module.url_scheme()
	instance.write_text(_INSTANCE.split("## CLI")[0], encoding="utf-8")
	with pytest.raises(ide_py_module.IdeError, match="has no CLI"):
		ide_py_module.cli()


def test_extension_lines_short_of_one_each_are_refused(instance) -> None:
	instance.write_text(_INSTANCE.replace(" `pad --show` lists each extension.", ""), encoding="utf-8")
	with pytest.raises(ide_py_module.IdeError, match="gives 2 `pad` line"):
		ide_py_module.list_extensions_line()


def test_a_line_whose_slots_do_not_fit_its_value_is_refused(instance) -> None:
	instance.write_text(_INSTANCE.replace("`pad --show`", "`pad --show <filter>`"), encoding="utf-8")
	with pytest.raises(ide_py_module.IdeError, match="does not take one value"):
		ide_py_module.list_extensions_line()


def test_more_than_one_instance_is_refused(tmp_path: Path, monkeypatch) -> None:
	for name in ("One IDE", "Two IDE"):
		(tmp_path / "Instances" / name).mkdir(parents=True)
		(tmp_path / "Instances" / name / f"{name}.mdai").write_text(f"# {name}\n", encoding="utf-8")

	class _Home:
		def collector(self, name: str) -> Path:
			return tmp_path / name

	monkeypatch.setattr(ide_py_module.Concept, "parse", lambda value: _Home())
	with pytest.raises(ide_py_module.IdeError, match="found One IDE, Two IDE"):
		ide_py_module.instance_path()


def test_an_extension_installs_by_id_through_the_same_line(instance) -> None:
	assert ide_py_module.install_extension_line("pub.tool") == ["pad", "--add", "pub.tool", "--quiet"]


def test_the_recommended_extensions_are_a_file_and_the_key_that_lists_them(instance) -> None:
	assert ide_py_module.recommended_extensions_path() == ".pad/wanted.json"
	assert ide_py_module.recommended_extensions_text(["a.one", "b.two"]) == '{\n\t"wanted": [\n\t\t"a.one",\n\t\t"b.two"\n\t]\n}\n'
	instance.write_text(_INSTANCE.replace(", whose `wanted` lists", ", which lists"), encoding="utf-8")
	with pytest.raises(ide_py_module.IdeError, match="no file and key under Recommended Extensions"):
		ide_py_module.recommended_extensions_path()
