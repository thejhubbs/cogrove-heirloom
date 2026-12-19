from pathlib import Path

import py_bootstrap
import dependency_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Two `@Cultivar`s and the `@Grove` itself name the connectors they need.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_the_grove_declaration_follows_the_root(tmp_path: Path) -> None:
	here = py_bootstrap.GROVE_FOLDER_ROOT
	relative = dependency_py_module.grove_dependency_file(here).relative_to(here)
	assert dependency_py_module.grove_dependency_file(tmp_path) == tmp_path / relative


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_each_name_keeps_its_first_spelling_and_all_its_declarers(tmp_path: Path) -> None:
	_write(_file(tmp_path, cultivar="Beta"), names=["Gmail", "Google Docs"])
	_write(_file(tmp_path, cultivar="Alpha"), names=["gmail"])
	_write(dependency_py_module.grove_dependency_file(tmp_path), names=["GMAIL", "Calendar"])
	assert dependency_py_module.declared_names(tmp_path, section="Connectors") == {
		"Calendar": ["Grove Dependency Instance"],
		"gmail": ["Alpha", "Beta", "Grove Dependency Instance"],
		"Google Docs": ["Beta"],
	}
	assert dependency_py_module.declared_names(tmp_path, section="IDE Extensions") == {}


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The file lookup is covered through the public walk.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_only_instance_files_count_and_the_grove_comes_last(tmp_path: Path) -> None:
	alpha = _file(tmp_path, cultivar="Alpha")
	beta = _file(tmp_path, cultivar="Beta")
	grove = dependency_py_module.grove_dependency_file(tmp_path)
	for path in (beta, alpha, grove, alpha.with_name("Unrelated.mdai")):
		_write(path, names=[])
	assert dependency_py_module.dependency_files(tmp_path) == [
		("Alpha", alpha), ("Beta", beta), ("Grove Dependency Instance", grove),
	]


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _file(root: Path, *, cultivar: str) -> Path:
	folder = root / f"Subconcepts/Cultivar/Instances/{cultivar}/Attributes/Dependency/Instances/{cultivar} Dependency"
	return folder / f"{cultivar} Dependency.mdai"


def _write(path: Path, *, names: list[str]) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	lines = [f"# {path.stem}", "---", "## Connectors", *(f"### {name}" for name in names)]
	path.write_text("\n\n".join(lines) + "\n", encoding="utf-8")
