from pathlib import Path

import pytest

import py_bootstrap
import assemble_files_py_module


def _tree(root: Path, *, files: dict[str, bytes]) -> set[Path]:
	for relative, data in files.items():
		path = root / relative
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_bytes(data)
	return {(root / relative).resolve() for relative in files}


def _assemble(
	inputs: list[str],
	*,
	allowed_files: set[Path],
	strategy: str = "stem",
	default_deep: bool = False,
) -> dict:
	return assemble_files_py_module.assemble(
		inputs=inputs,
		allowed_files=allowed_files,
		strategy=strategy,
		ext_filter=None,
		default_deep=default_deep,
	)


@pytest.fixture
def root(tmp_path: Path, monkeypatch) -> Path:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path.resolve())
	return tmp_path.resolve()


def test_unknown_strategy_raises_before_any_input_is_read(root: Path) -> None:
	with pytest.raises(ValueError, match="unknown key strategy"):
		_assemble(["missing"], allowed_files=set(), strategy="bogus")


def test_missing_input_raises(root: Path) -> None:
	with pytest.raises(ValueError, match="input not found: missing"):
		_assemble(["missing"], allowed_files=set())


def test_key_collision_raises(root: Path) -> None:
	allowed_files = _tree(root, files={"a/Same.mdai": b"one", "b/Same.mdai": b"two"})
	with pytest.raises(ValueError, match="key collision: 'Same'"):
		_assemble(["a", "b"], allowed_files=allowed_files)


def test_non_utf8_files_are_skipped_and_listed(root: Path) -> None:
	allowed_files = _tree(
		root, files={"Top/Logo.png": b"\x89PNG\xff\xfe", "Top/Logo.mdai": b"text"}
	)
	assert _assemble(["Top"], allowed_files=allowed_files) == {
		"input_count": 1,
		"file_count": 1,
		"files": {"Logo": "text"},
		"skipped": ["Top/Logo.png"],
	}


def test_depth_suffix_overrides_the_global_flag(root: Path) -> None:
	allowed_files = _tree(root, files={"Top/Direct.mdai": b"d", "Top/Sub/Nested.mdai": b"n"})
	assert set(_assemble(["Top#deep"], allowed_files=allowed_files)["files"]) == {"Direct", "Nested"}
	assert set(_assemble(["Top#shallow"], allowed_files=allowed_files, default_deep=True)["files"]) == {
		"Direct"
	}


def test_untracked_files_are_skipped(root: Path) -> None:
	allowed_files = _tree(root, files={"Top/Tracked.mdai": b"t"})
	_tree(root, files={"Top/Untracked.mdai": b"u"})
	assert _assemble(["Top"], allowed_files=allowed_files) == {
		"input_count": 1,
		"file_count": 1,
		"files": {"Tracked": "t"},
	}
