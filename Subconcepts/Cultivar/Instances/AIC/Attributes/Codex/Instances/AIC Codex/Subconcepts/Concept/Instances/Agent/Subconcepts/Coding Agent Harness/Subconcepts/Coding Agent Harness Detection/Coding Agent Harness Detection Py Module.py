from collections.abc import Mapping
from pathlib import Path

from coding_agent_harness_py_module import CodingAgentHarnessError, supported_instances
from mdai_file_py_module import MdaiError, MdaiFile
from py_lib_py_module import one_commit


def _signals() -> dict[str, Path]:
	signals = {}
	with one_commit() as source:
		instances = supported_instances()
	for path in instances.values():
		try:
			body = MdaiFile.from_text(source.read_text(path)).get_mdai_heading("Detection").mdai_heading_body_text
		except (OSError, MdaiError, UnicodeError) as error:
			raise CodingAgentHarnessError(f"Cannot read `@{path.stem} - Detection`") from error
		signal = body.split("`", 2)
		if len(signal) != 3 or not signal[1].isidentifier() or signal[1] in signals:
			raise CodingAgentHarnessError(f"`@{path.stem} - Detection` needs a distinct environment variable")
		signals[signal[1]] = path
	return signals


def detected_instance(environ: Mapping[str, str]) -> Path | None:
	matches = [path for key, path in _signals().items() if environ.get(key, "").strip()]
	return matches[0] if len(matches) == 1 else None


def not_detected_warning() -> str:
	return "Could not identify one `@Coding Agent Harness` for this `@Agent`"


def child_environment(environ: Mapping[str, str]) -> dict[str, str]:
	child = dict(environ)
	for key in _signals():
		child.pop(key, None)
	return child


def check_grove(*, root: Path, environ: Mapping[str, str]) -> tuple[str, str]:
	harness = detected_instance(environ)
	if harness is None:
		return "warn", not_detected_warning()
	return "ok", harness.stem
