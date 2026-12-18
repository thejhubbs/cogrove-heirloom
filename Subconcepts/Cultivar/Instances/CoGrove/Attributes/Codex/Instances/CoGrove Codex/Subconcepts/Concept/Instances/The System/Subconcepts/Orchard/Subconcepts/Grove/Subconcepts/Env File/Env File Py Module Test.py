from pathlib import Path

import env_file_py_module


def test_read_env_gives_each_key_of_a_file_in_another_folder(tmp_path: Path) -> None:
	path = tmp_path / "elsewhere/.env"
	path.parent.mkdir()
	path.write_text(
		"# a note\n"
		"PLAIN=one\n"
		'QUOTED="two \\"words\\""\n'
		"export SINGLE='three $x'\n"
		"EMPTY=\n",
		encoding="utf-8",
	)
	assert env_file_py_module.read_env(path) == {
		"PLAIN": "one",
		"QUOTED": 'two "words"',
		"SINGLE": "three $x",
		"EMPTY": "",
	}


def test_read_env_gives_none_for_an_absent_file(tmp_path: Path) -> None:
	assert env_file_py_module.read_env(tmp_path / "absent/.env") == {}
