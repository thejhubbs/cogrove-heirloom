import json
from pathlib import Path

import pytest

import py_lib_py_module
import py_script_wrapper_py_module


def _scratch_py_script(tmp_path: Path, *, arguments: str) -> str:
	folder = tmp_path / "Scratch Tool"
	folder.mkdir()
	py_script = folder / "Scratch Tool Py Script.py"
	py_script.write_text("", encoding="utf-8")
	py_script_wrapper = folder / "Scratch Tool Py Script Wrapper.mdai"
	py_script_wrapper.write_text(
		"# Scratch Tool Py Script Wrapper\n\nDoes a scratch thing.\n\n---\n\n"
		"## Arguments Table\n\n" + arguments,
		encoding="utf-8",
	)
	return str(py_script)


def test_repeatable_required_positional_takes_one_or_more(tmp_path: Path) -> None:
	py_script = _scratch_py_script(
		tmp_path,
		arguments="### input\n\n#### Positional\n\n#### Repeatable\n\n#### Required\n\n"
		"### deep\n\n#### Type\n\nbool\n",
	)
	args = py_script_wrapper_py_module.pycli_parser(file=py_script, argv=["a", "b", "--deep"])
	assert args.input == ["a", "b"]
	assert args.deep is True
	with pytest.raises(SystemExit):
		py_script_wrapper_py_module.pycli_parser(file=py_script, argv=["--deep"])


def test_repeatable_positional_without_required_takes_zero(tmp_path: Path) -> None:
	py_script = _scratch_py_script(
		tmp_path, arguments="### input\n\n#### Positional\n\n#### Repeatable\n"
	)
	assert py_script_wrapper_py_module.pycli_parser(file=py_script, argv=[]).input == []


def test_single_positional_is_optional_unless_required(tmp_path: Path) -> None:
	py_script = _scratch_py_script(
		tmp_path,
		arguments='### target\n\n#### Positional\n\n#### Default\n\n"here"\n',
	)
	assert py_script_wrapper_py_module.pycli_parser(file=py_script, argv=[]).target == "here"
	assert py_script_wrapper_py_module.pycli_parser(file=py_script, argv=["x"]).target == "x"


def test_single_required_positional_refuses_absence(tmp_path: Path) -> None:
	py_script = _scratch_py_script(
		tmp_path, arguments="### target\n\n#### Positional\n\n#### Required\n"
	)
	assert py_script_wrapper_py_module.pycli_parser(file=py_script, argv=["x"]).target == "x"
	with pytest.raises(SystemExit):
		py_script_wrapper_py_module.pycli_parser(file=py_script, argv=[])


def test_two_positionals_are_refused(tmp_path: Path) -> None:
	py_script = _scratch_py_script(
		tmp_path,
		arguments="### first\n\n#### Positional\n\n### second\n\n#### Positional\n",
	)
	with pytest.raises(RuntimeError, match="one is allowed"):
		py_script_wrapper_py_module.pycli_parser(file=py_script, argv=["a", "b"])


def test_flag_tags(tmp_path: Path) -> None:
	py_script = _scratch_py_script(
		tmp_path,
		arguments="### depth\n\n#### Type\n\nint\n\n#### Default\n\n3\n\n"
		"### force\n\n#### Type\n\nbool\n\n"
		"### tag\n\n#### Repeatable\n\n"
		"### name\n\n#### Required\n",
	)
	args = py_script_wrapper_py_module.pycli_parser(
		file=py_script, argv=["--tag", "a", "--tag", "b", "--name", "n"]
	)
	assert args.depth == 3
	assert args.force is False
	assert args.tag == ["a", "b"]
	assert args.name == "n"
	with pytest.raises(SystemExit):
		py_script_wrapper_py_module.pycli_parser(file=py_script, argv=[])


def test_untracked_py_script_finds_its_py_script_wrapper_on_disk(tmp_path: Path) -> None:
	py_script = _scratch_py_script(tmp_path, arguments="### name\n")
	assert py_script_wrapper_py_module.pycli_parser(file=py_script, argv=["--name", "n"]).name == "n"


# Someone runs a `@Py Script` with an argv its `@Py Script Wrapper` does not allow,
# and reads the refusal as they read any other: JSON on stdout, exit 1.
@pytest.mark.parametrize(
	("argv", "names"),
	[
		# ...Because a flag is not one it lists.
		(["--name", "n", "--colour", "red"], "--colour"),
		# ...Because a Required flag is left out.
		(["--depth", "3"], "--name"),
		# ...Because a value is not of its Type.
		(["--name", "n", "--depth", "deep"], "--depth"),
		# ...Because a flag has no value after it.
		(["--name"], "--name"),
	],
)
def test_a_refused_argv_leaves_as_json_on_stdout_with_exit_1(
	tmp_path: Path, capsys, argv: list[str], names: str
) -> None:
	py_script = _scratch_py_script(
		tmp_path,
		arguments="### name\n\n#### Required\n\n### depth\n\n#### Type\n\nint\n",
	)
	with pytest.raises(SystemExit) as exit_info:
		py_script_wrapper_py_module.pycli_parser(file=py_script, argv=argv)
	assert exit_info.value.code == 1
	printed = capsys.readouterr()
	refusal = json.loads(printed.out)
	assert list(refusal) == ["error"]
	assert names in refusal["error"]
	assert printed.err.startswith("usage: pycli scratch_tool_py_script")


def test_help_names_the_py_script_and_describes_it_with_the_definition(
	tmp_path: Path, capsys
) -> None:
	folder = tmp_path / "Scratch Tool"
	folder.mkdir()
	py_script = folder / "Scratch Tool Py Script.py"
	py_script.write_text("", encoding="utf-8")
	(folder / "Scratch Tool Py Script Wrapper.mdai").write_text(
		"# Scratch Tool Py Script Wrapper\n\nDoes a scratch thing.\n",
		encoding="utf-8",
	)
	with pytest.raises(SystemExit) as exit_info:
		py_script_wrapper_py_module.pycli_parser(file=str(py_script), argv=["--help"])
	assert exit_info.value.code == 0
	out = capsys.readouterr().out
	assert out.startswith("usage: pycli scratch_tool_py_script")
	assert "Does a scratch thing." in out


def test_missing_py_script_wrapper_is_refused(tmp_path: Path) -> None:
	py_script = tmp_path / "Lone Py Script.py"
	py_script.write_text("", encoding="utf-8")
	with pytest.raises(RuntimeError, match="not found beside"):
		py_script_wrapper_py_module.pycli_parser(file=str(py_script), argv=[])


def test_unknown_type_is_refused(tmp_path: Path) -> None:
	py_script = _scratch_py_script(
		tmp_path, arguments="### name\n\n#### Type\n\n__import__('os').getcwd\n"
	)
	with pytest.raises(RuntimeError, match="allowed:"):
		py_script_wrapper_py_module.pycli_parser(file=py_script, argv=[])


def test_non_literal_default_is_refused(tmp_path: Path) -> None:
	py_script = _scratch_py_script(
		tmp_path, arguments="### name\n\n#### Default\n\nopen('x')\n"
	)
	with pytest.raises(RuntimeError, match="not a Python literal"):
		py_script_wrapper_py_module.pycli_parser(file=py_script, argv=[])


def test_every_dispatchable_executable_wrapper_builds_a_parser(capsys) -> None:
	# `--help` builds the whole parser, evaluating every Type and Default,
	# then exits 0 before any required argument is checked.
	executables = [
		path for path in py_lib_py_module.listed_files() if path.name.endswith((" Py Script.py", " Py Service.py"))
	]
	assert executables
	for path in executables:
		with pytest.raises(SystemExit) as exit_info:
			py_script_wrapper_py_module.pycli_parser(file=str(path), argv=["--help"])
		assert exit_info.value.code == 0, path.stem
	capsys.readouterr()
