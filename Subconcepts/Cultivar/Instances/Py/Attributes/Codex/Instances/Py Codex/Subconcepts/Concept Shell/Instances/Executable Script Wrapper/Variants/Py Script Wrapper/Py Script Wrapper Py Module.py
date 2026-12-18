import argparse
import ast
import json
import sys
from pathlib import Path
from typing import Any, NoReturn

from mdai_file_py_module import MdaiFile
import py_lib_py_module


_EXECUTABLE_WRAPPER_ARGUMENT_TYPES: dict[str, Any] = {
	"str": str,
	"int": int,
	"float": float,
	"bool": bool,
	"Path": Path,
	"json.loads": json.loads,
}


class _RefusingArgumentParser(argparse.ArgumentParser):
	# argparse ends each argv it refuses here, as prose on stderr with exit 2.
	# A refusal leaves as `{"error": ...}` on stdout with exit 1, and the
	# usage line keeps to stderr, which the contract leaves free.
	def error(self, message: str) -> NoReturn:
		self.print_usage(sys.stderr)
		py_lib_py_module.emit_error(message)
		raise SystemExit(1)


def pycli_parser(*, file: str, argv: list[str] | None = None) -> argparse.Namespace:
	py_lib_py_module.configure_utf8_stdout()

	# Beside the file on disk, not through the git index: `@Py CLI`
	# discovers each `@Py Script` and each `@Py Service` by walking the
	# filesystem, so an untracked one must still find its
	# `@Executable Wrapper`.
	source_path = Path(file)
	executable_wrapper_path = source_path.with_name(f"{source_path.stem} Wrapper.mdai")
	executable_wrapper_concept_reference = f"`@{executable_wrapper_path.stem}`"
	if not executable_wrapper_path.is_file():
		raise RuntimeError(f"{executable_wrapper_concept_reference} not found beside {source_path.name}")

	executable_wrapper = MdaiFile.from_path(executable_wrapper_path)

	parser = _RefusingArgumentParser(
		prog=f"pycli {py_lib_py_module.identifier_from_concept(source_path.stem)}",
		description=executable_wrapper.definition,
	)

	# A `@Py Script Wrapper` or `@Py Service Wrapper` without `## Arguments Table`
	# is legal — the file simply takes none.
	arguments_table = executable_wrapper.mdai_table("Arguments Table", required=False)
	if arguments_table is None:
		return parser.parse_args(argv)

	def flag_text(row, *, name: str) -> str | None:
		# argparse (and literal_eval) want a plain str, and a boolean column
		# is present rather than a value.
		column = row.column(name)
		if column is None:
			return None
		return column.value or None

	positional_seen: str | None = None
	for argument in arguments_table.rows:
		mdai_heading = argument.id
		required = argument.column("Required") is not None
		repeatable = argument.column("Repeatable") is not None
		positional = argument.column("Positional") is not None

		type_text = flag_text(argument, name="Type") or "str"
		arg_type = _EXECUTABLE_WRAPPER_ARGUMENT_TYPES.get(type_text)
		if arg_type is None:
			raise RuntimeError(
				f"{executable_wrapper_concept_reference} argument {mdai_heading!r} declares "
				f"Type {type_text!r}; allowed: "
				f"{', '.join(sorted(_EXECUTABLE_WRAPPER_ARGUMENT_TYPES))}"
			)

		default_text = flag_text(argument, name="Default")
		try:
			default = (
				ast.literal_eval(default_text) if default_text is not None else None
			)
		except (ValueError, SyntaxError) as exc:
			raise RuntimeError(
				f"{executable_wrapper_concept_reference} argument {mdai_heading!r} declares "
				f"Default {default_text!r}, which is not a Python literal"
			) from exc

		help_text = flag_text(argument, name="Description")

		if positional:
			if positional_seen is not None:
				raise RuntimeError(
					f"{executable_wrapper_concept_reference} declares two positional "
					f"arguments ({positional_seen!r}, {mdai_heading!r}); one is allowed"
				)
			positional_seen = mdai_heading
			# argparse refuses `required=` on a positional; nargs carries it.
			if repeatable:
				nargs = "+" if required else "*"
			else:
				nargs = None if required else "?"
			parser.add_argument(
				mdai_heading,
				nargs=nargs,
				type=arg_type,
				default=default,
				help=help_text,
			)
			continue

		# bool → store_true flag (`--force`); argparse's type=bool is unusable.
		if arg_type is bool:
			parser.add_argument(
				f"--{mdai_heading}",
				action="store_true",
				help=help_text,
			)
			continue

		# Repeatable → append (pass the flag once per value).
		if repeatable:
			parser.add_argument(
				f"--{mdai_heading}",
				action="append",
				type=arg_type,
				default=default,
				required=required,
				help=help_text,
			)
			continue

		parser.add_argument(
			f"--{mdai_heading}",
			required=required,
			type=arg_type,
			default=default,
			help=help_text,
		)

	return parser.parse_args(argv)
