from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401

from concept_py_module import Concept
import ide_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A team tries a move to Pad. Both editors have files in the test `@Grove`.
# The team changes which editor it supports by changing `@IDE - Support`.

# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# A reader can find the editor the team picked.
def test_the_declaration_selects_one_of_the_filed_editors(instance: Path) -> None:
	assert ide_py_module.instance_path() == instance


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# But the team has left the choice unsettled.
@pytest.mark.parametrize(
	("support", "message"),
	[
		("", "Cannot read"),
		("## Support", "must name one"),
		("## Support\n\nChoose an editor.", "must name one"),
		("## Support\n\n`@Pad IDE` and `@VS Code IDE`", "must name one"),
		("## Support\n\n`@Lost IDE`", "Lost IDE"),
	],
)
def test_an_invalid_choice_never_falls_back_to_the_only_file(test_grove: Path, support: str, message: str) -> None:
	_declare(test_grove, support=support)
	with pytest.raises(ide_py_module.IdeError, match=message):
		ide_py_module.cli()


# Pad opens files and answers links under different names.
def test_the_cli_and_scheme_are_the_first_code_span_of_their_heading(instance) -> None:
	assert ide_py_module.cli() == "pad"
	assert ide_py_module.url_scheme() == "padlink"


# Pad takes the path of a package as one argument, even with a space in it.
def test_each_extension_line_is_read_in_the_order_of_the_template(instance) -> None:
	assert ide_py_module.install_extension_line(Path("/a b/x.pkg")) == ["pad", "--add", "/a b/x.pkg", "--quiet"]
	assert ide_py_module.list_extensions_line() == ["pad", "--show"]
	assert ide_py_module.uninstall_extension_line("local.one") == ["pad", "--drop", "local.one"]


# But the team has yet to write down how to link to Pad or open it.
def test_a_missing_value_names_the_heading(instance) -> None:
	instance.write_text(_INSTANCE.replace("`padlink`.", "None given."), encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="Change the editor declaration")
	with pytest.raises(ide_py_module.IdeError, match="URL Scheme"):
		ide_py_module.url_scheme()
	instance.write_text(_INSTANCE.split("## CLI")[0], encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="Change the editor declaration")
	with pytest.raises(ide_py_module.IdeError, match="has no CLI"):
		ide_py_module.cli()


# But the team left out how to list extensions.
def test_extension_lines_short_of_one_each_are_refused(instance) -> None:
	instance.write_text(_INSTANCE.replace(" `pad --show` lists each extension.", ""), encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="Change the editor declaration")
	with pytest.raises(ide_py_module.IdeError, match="gives 2 `pad` line"):
		ide_py_module.list_extensions_line()


# But the line to list extensions asks for a value.
def test_a_line_whose_slots_do_not_fit_its_value_is_refused(instance) -> None:
	instance.write_text(_INSTANCE.replace("`pad --show`", "`pad --show <filter>`"), encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="Change the editor declaration")
	with pytest.raises(ide_py_module.IdeError, match="does not take one value"):
		ide_py_module.list_extensions_line()


def test_extension_installation_follows_the_commit(instance: Path) -> None:
	instance.write_text(_INSTANCE.replace("--quiet", "--verbose"))
	assert ide_py_module.install_extension_line("pub.tool") == ["pad", "--add", "pub.tool", "--quiet"]
	version_control_py_module.commit_paths(["."], message="Show extension installation details")
	assert ide_py_module.install_extension_line("pub.tool") == ["pad", "--add", "pub.tool", "--verbose"]
	instance.unlink()
	assert ide_py_module.cli() == "pad"


# An extension from the catalog takes the same place as a package.
def test_an_extension_installs_by_id_through_the_same_line(instance) -> None:
	assert ide_py_module.install_extension_line("pub.tool") == ["pad", "--add", "pub.tool", "--quiet"]


# Pad reads the recommendations from its own file under its own key.
def test_the_recommended_extensions_are_a_file_and_the_key_that_lists_them(instance) -> None:
	assert ide_py_module.recommended_extensions_path() == ".pad/wanted.json"
	assert ide_py_module.recommended_extensions_text(["a.one", "b.two"]) == '{\n\t"wanted": [\n\t\t"a.one",\n\t\t"b.two"\n\t]\n}\n'
	instance.write_text(_INSTANCE.replace(", whose `wanted` lists", ", which lists"), encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="Change the editor declaration")
	with pytest.raises(ide_py_module.IdeError, match="no file and key under Recommended Extensions"):
		ide_py_module.recommended_extensions_path()


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# Each reader is covered through a public call.

# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The team keeps its old choice while it writes up Pad, then tries the switch.
def test_only_a_change_to_support_switches_the_editor(test_grove: Path) -> None:
	_file_pad()
	_declare(test_grove, support=_SUPPORT + "`@VS Code IDE`")
	assert ide_py_module.cli() == "code"
	assert ide_py_module.url_scheme() == "vscode"
	assert ide_py_module.install_extension_line("a.vsix") == ["code", "--install-extension", "a.vsix", "--force"]
	assert ide_py_module.list_extensions_line() == ["code", "--list-extensions"]
	assert ide_py_module.uninstall_extension_line("local.one") == ["code", "--uninstall-extension", "local.one"]
	assert ide_py_module.recommended_extensions_path() == ".vscode/extensions.json"
	assert ide_py_module.recommended_extensions_text([]) == '{\n\t"recommendations": []\n}\n'
	declaration = Concept.parse(value="IDE").to_file_path()
	declaration.write_text(declaration.read_text().replace("VS Code IDE", "Pad IDE"))
	assert ide_py_module.cli() == "code"
	_declare(test_grove, support=_SUPPORT + "`@Pad IDE`")
	assert ide_py_module.cli() == "pad"


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_SUPPORT = "## Support\n\n"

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


def _file_pad() -> Path:
	path = Concept.parse(value="IDE").collector("Instances") / "Pad IDE" / "Pad IDE.mdai"
	path.parent.mkdir()
	path.write_text(_INSTANCE, encoding="utf-8")
	return path


def _declare(root: Path, *, support: str) -> None:
	path = Concept.parse(value="IDE").to_file_path()
	path.write_text(f"# IDE\n\n---\n\n{support}\n", encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="Choose an editor", root=root)


@pytest.fixture
def instance(test_grove: Path) -> Path:
	path = _file_pad()
	_declare(test_grove, support=_SUPPORT + "The team uses `@Pad IDE`.")
	return path
