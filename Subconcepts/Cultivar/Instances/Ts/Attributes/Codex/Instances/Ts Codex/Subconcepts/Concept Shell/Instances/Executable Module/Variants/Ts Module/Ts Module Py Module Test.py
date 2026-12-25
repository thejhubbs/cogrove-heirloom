import json
import os
from pathlib import Path

import pytest

import ts_module_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The library moves a book from one shelf to another. The editor can see
# the move while the compiler checks a copy made before it.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# Even an empty library has a compiler configuration.
def test_the_first_refresh_can_start_without_a_map(tmp_path: Path) -> None:
	ts_module_py_module.write_tsconfig_paths(tmp_path, paths=[])
	assert _aliases(tmp_path) == {}


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# The catalog lists its books in order by the names used in imports.
def test_only_modules_in_cultivars_appear_in_programmatic_name_order(tmp_path: Path) -> None:
	first = _SHELF + "A1 Ts Module.ts"
	second = _SHELF + "A 2 Ts Module.ts"
	ts_module_py_module.write_tsconfig_paths(
		tmp_path, paths=iter([second, "A1 Ts Module.ts", first, _SHELF + "A1 Ts Module Test.ts"]),
	)
	entries = _aliases(tmp_path)
	assert list(entries) == ["a1_ts_module", "a_2_ts_module"]
	assert entries == {"a1_ts_module": ["../" + first], "a_2_ts_module": ["../" + second]}


# A second save changes the story but leaves it on the same shelf.
def test_a_refresh_with_the_same_names_leaves_the_map_alone(tmp_path: Path) -> None:
	ts_module_py_module.write_tsconfig_paths(tmp_path, paths=[_BOOK])
	path = tmp_path / _MAP
	os.utime(path, (1, 1))
	before = path.stat()
	ts_module_py_module.write_tsconfig_paths(tmp_path, paths=[_BOOK])
	assert path.stat().st_mtime_ns == before.st_mtime_ns
	assert path.stat().st_ino == before.st_ino


# Both shelves briefly carry the book, with a space and an underscore.
def test_a_collision_reports_both_paths_and_preserves_the_map(tmp_path: Path) -> None:
	ts_module_py_module.write_tsconfig_paths(tmp_path, paths=[_BOOK])
	other = _MOVED.replace("First Book", "First_Book")
	with pytest.raises(RuntimeError) as error:
		ts_module_py_module.write_tsconfig_paths(tmp_path, paths=[other, _BOOK])
	assert all(word in str(error.value) for word in ("first_book_ts_module", _BOOK, other))
	assert _aliases(tmp_path) == {"first_book_ts_module": ["../" + _BOOK]}


# The editor still needs its previous map if the replacement fails.
def test_a_failed_replacement_leaves_no_partial_map(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	ts_module_py_module.write_tsconfig_paths(tmp_path, paths=[_BOOK])

	def refuse(source: Path, target: Path) -> None:
		assert source.is_file() and target == tmp_path / _MAP
		raise PermissionError("busy")

	monkeypatch.setattr(Path, "replace", refuse)
	with pytest.raises(PermissionError, match="busy"):
		ts_module_py_module.write_tsconfig_paths(tmp_path, paths=[_MOVED])
	assert _aliases(tmp_path) == {"first_book_ts_module": ["../" + _BOOK]}
	assert list((tmp_path / ".cache").iterdir()) == [tmp_path / _MAP]


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The writer has no private functions.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# Once the book has moved, the editor and the check each see one path.
def test_each_reader_keeps_the_names_of_its_own_copy(tmp_path: Path) -> None:
	editor, gate = tmp_path / "editor", tmp_path / "gate"
	for root in (editor, gate):
		ts_module_py_module.write_tsconfig_paths(root, paths=[_BOOK])
	ts_module_py_module.write_tsconfig_paths(editor, paths=[_MOVED])
	for root, expected in ((editor, _MOVED), (gate, _BOOK)):
		assert _aliases(root) == {"first_book_ts_module": ["../" + expected]}
		assert not (root / "tsconfig.paths.json").exists()


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_MAP = ".cache/tsconfig.paths.json"
_SHELF = "Subconcepts/Cultivar/Instances/Library/Shelf/"
_BOOK = _SHELF + "First Book Ts Module.ts"
_MOVED = _BOOK.replace("/Shelf/", "/Desk/")


def _aliases(folder: Path) -> dict[str, list[str]]:
	return json.loads((folder / _MAP).read_bytes())["compilerOptions"]["paths"]
