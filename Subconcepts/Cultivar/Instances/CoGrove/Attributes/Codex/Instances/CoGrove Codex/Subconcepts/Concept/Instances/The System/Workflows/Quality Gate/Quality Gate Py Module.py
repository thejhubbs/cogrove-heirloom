import hashlib
import importlib
import json
import os
import re
import sys
import traceback
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from functools import cached_property
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile, TemporaryDirectory
from types import ModuleType
from typing import Literal

import py_bootstrap

import artifact_history_py_module
import heading_hook_py_module
import install_dependencies_py_module
import py_py_module
import ts_py_module
import py_lib_py_module
import system_probe_py_module
import version_control_py_module


_TIERS = ("fast", "full")

_Severity = Literal["error", "warning"]
_Tier = Literal["fast", "full"]

# stderr is read by people, and the tail of a log is often all they see, so
# each list of findings there is cut short. stdout holds every one.
_SHOWN_PER_CHECK = 10
_SHOWN_AT_THE_END = 40


@dataclass(frozen=True)
class Finding:
	path: str
	message: str
	code: str
	severity: _Severity = "error"
	start_line: int | None = None
	end_line: int | None = None
	marked_by_extension: bool = False


@dataclass(frozen=True)
class CheckedFiles:
	root: Path
	commit: str
	artifact_commit: str | None
	shared: dict[str, bytes] = field(repr=False)
	private: dict[str, bytes] = field(repr=False)

	@cached_property
	def paths(self) -> tuple[str, ...]:
		return tuple(sorted(self.shared.keys() | self.private.keys()))

	@cached_property
	def records(self) -> list[dict]:
		return system_probe_py_module.scan_system_probe_records(
			files=self.shared, artifacts=self.private, include_text=True,
		)


@contextmanager
def checked_files() -> Iterator[CheckedFiles]:
	with py_lib_py_module.one_commit() as source, artifact_history_py_module.one_snapshot():
		snapshot = artifact_history_py_module.snapshot()
		for version in (source.commit, snapshot.commit):
			if version is not None and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", version):
				raise ValueError(f"Invalid commit id for the check: {version!r}")
		private = {}
		for path in snapshot.paths():
			data = snapshot.read_bytes(path)
			if data is None:
				raise RuntimeError(f"Cannot read committed {path}")
			private[path] = data
		if py_bootstrap.CALL_COMMIT == source.commit and py_bootstrap.CODE_FOLDER != source.root:
			shared = {path: (py_bootstrap.CODE_FOLDER / path).read_bytes() for path in source.paths}
		else:
			shared = version_control_py_module.files_at(commit=source.commit, root=source.root)
		shared = {path: data for path, data in shared.items() if not py_lib_py_module.is_artifact_path(path)}
		# A tool may write a map or a cache. Keep that and the private files
		# out of the folder Python is still importing from.
		with TemporaryDirectory(prefix="quality-gate-") as folder:
			root = Path(folder).resolve()
			for rel, data in (shared | private).items():
				if Path(rel).anchor or ".." in Path(rel).parts:
					raise ValueError(f"Path outside the checked files: {rel}")
				path = root / rel
				path.parent.mkdir(parents=True, exist_ok=True)
				if rel in private:
					py_lib_py_module.write_closed(path, content=data)
				else:
					path.write_bytes(data)
			packages = source.root / "node_modules"
			if packages.is_dir():
				(root / "node_modules").symlink_to(packages, target_is_directory=True)
			yield CheckedFiles(root=root, commit=source.commit, artifact_commit=snapshot.commit, shared=shared, private=private)


@dataclass(frozen=True)
class Check:
	name: str
	tier: _Tier
	run: Callable[[CheckedFiles], list[Finding]]
	packages: tuple[Literal["python", "npm"], ...] = ()


@dataclass(frozen=True)
class GateInstance:
	cultivar: str
	concept: str
	py_module: str
	path: str


def emit_progress(message: str = "") -> None:
	print(message, file=sys.stderr)


def discover_instances(files: CheckedFiles | None = None) -> list[GateInstance]:
	payload = system_probe_py_module.probe_system(
		facet=["promise_facet"],
		concept_kind=["instance"],
		parent_concept="Quality Gate",
		system_probe_records=files.records if files is not None else None,
	)
	instances: list[GateInstance] = []
	for system_probe_record in payload["system_probe_records"]:
		concept = system_probe_record["concept"]
		promise_facet = PurePosixPath(system_probe_record["path"])
		instances.append(
			GateInstance(
				cultivar=system_probe_record["cultivar"],
				concept=concept,
				py_module=py_lib_py_module.identifier_from_concept(concept) + "_py_module",
				path=str(promise_facet.with_name(f"{concept} Py Module.py")),
			),
		)
	return instances


def tool_findings(findings: list[Finding], *, returncode: int, path: str, tool: str) -> list[Finding]:
	# A tool that failed and gave nothing that could be read would otherwise pass.
	if returncode == 0 or any(finding.severity == "error" for finding in findings):
		return findings
	return [
		*findings,
		Finding(
			path=path,
			code="tool-unread",
			message=f"`{tool}` exited {returncode} and gave no finding that could be read; its own output is on stderr",
		),
	]


def run(*, tier: str = "full", gate: str | None = None) -> dict:
	if tier not in _TIERS:
		raise ValueError(f"tier {tier!r} is not one of {', '.join(_TIERS)}")
	py_lib_py_module.configure_line_buffered_stderr()
	with checked_files() as files, ExitStack() as using:
		return _run(files, tier=tier, gate=gate, using=using)


def _run(files: CheckedFiles, *, tier: str, gate: str | None, using: ExitStack) -> dict:
	instances = discover_instances(files)
	if gate is not None:
		instances = [instance for instance in instances if instance.concept == gate]
		if not instances:
			raise ValueError(f"no `@Instance` of `@Quality Gate` is named {gate!r}")

	started = datetime.now(timezone.utc).isoformat(timespec="seconds")
	planned = [(instance, check) for instance in instances for check in _checks(instance, tier=tier)]
	# Check each installation once and keep it through the last check.
	# A problem with one tool leaves independent checks free to run.
	deps = install_dependencies_py_module
	unavailable: dict[str, Finding] = {}
	with heading_hook_py_module.one_scan(shared_files=files.shared):
		for packages in sorted({name for _, check in planned for name in check.packages}):
			try:
				using.enter_context(deps.using_packages(packages=packages))
			except (OSError, RuntimeError, ValueError) as exc:
				path = py_py_module.LOCKFILE_NAME if packages == "python" else ts_py_module.NODE_LOCKFILE_NAME
				unavailable[packages] = Finding(path=path, code="packages-unavailable", message=str(exc))

	results: list[dict] = []
	findings: list[dict] = []
	for i, (instance, check) in enumerate(planned, start=1):
		emit_progress(f"[{i}/{len(planned)}] {instance.concept} · {check.name}")
		problem = next((unavailable[name] for name in check.packages if name in unavailable), None)
		report = [problem] if problem else _run_check(check, instance=instance, files=files)
		found = [
			{"gate": instance.concept, "check": check.name, **asdict(finding), "content_sha256": _digest(finding, files=files)}
			for finding in report
		]
		ok = not any(finding["severity"] == "error" for finding in found)
		results.append({"gate": instance.concept, "check": check.name, "tier": check.tier, "ok": ok})
		findings.extend(found)
		_render_check(check.name, ok=ok, findings=found)

	ok = all(result["ok"] for result in results)
	_render_verdict(tier=tier, gate=gate, ok=ok, results=results, findings=findings, files=files)
	payload = {
		"ok": ok, "tier": tier, "started": started,
		"commit": files.commit, "artifact_commit": files.artifact_commit,
		"checks": results, "findings": findings,
	}
	# A run of one gate alone is no verdict on the `@Grove`, so only a whole run is kept.
	if gate is None:
		_write_result(payload)
	return payload


def _digest(finding: Finding, *, files: CheckedFiles) -> str | None:
	data = files.shared.get(finding.path, files.private.get(finding.path))
	return hashlib.sha256(data).hexdigest() if data is not None else None


def _results_folder() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT / ".cache/quality-gate"


def _write_result(payload: dict) -> None:
	# Written beside its place and renamed over it, so a reader never sees half of it.
	folder = _results_folder() / payload["commit"] / (payload["artifact_commit"] or "none")
	folder.mkdir(parents=True, exist_ok=True)
	written = NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8", delete=False)
	try:
		with written:
			json.dump(payload, written, indent=2, ensure_ascii=False)
			written.write("\n")
		os.replace(written.name, folder / f"{payload['tier']}.json")
	finally:
		Path(written.name).unlink(missing_ok=True)


def _checks(instance: GateInstance, *, tier: str) -> list[Check]:
	try:
		checks = _load(instance).checks()
	except Exception as exc:
		traceback.print_exc(file=sys.stderr)
		finding = Finding(
			path=instance.path,
			code="gate-unreadable",
			message=f"the checks of {instance.concept} could not be read: {type(exc).__name__}: {exc}",
		)
		return [Check(name=instance.concept, tier="fast", run=lambda files: [finding])]
	return [check for check in checks if tier == "full" or check.tier == "fast"]


def _load(instance: GateInstance) -> ModuleType:
	return importlib.import_module(instance.py_module)


def _run_check(check: Check, *, instance: GateInstance, files: CheckedFiles) -> list[Finding]:
	try:
		return list(check.run(files))
	except Exception as exc:
		traceback.print_exc(file=sys.stderr)
		return [
			Finding(
				path=instance.path,
				code="check-raised",
				message=f"{check.name} raised {type(exc).__name__}: {exc}",
			)
		]


def _place(finding: dict) -> str:
	return finding["path"] if finding["start_line"] is None else f"{finding['path']}:{finding['start_line']}"


def _line(finding: dict) -> str:
	# One line each on stderr; stdout keeps the whole message.
	message = (finding["message"].strip().splitlines() or [""])[0]
	return f"{_place(finding)}: {finding['severity']} [{finding['code']}] {message}"


def _render_check(name: str, *, ok: bool, findings: list[dict]) -> None:
	errors = sum(1 for finding in findings if finding["severity"] == "error")
	warnings = len(findings) - errors
	counts = ", ".join(
		f"{count} {label}" for count, label in ((errors, "error(s)"), (warnings, "warning(s)")) if count
	)
	emit_progress(f"{'PASS' if ok else 'FAIL'} {name}" + (f": {counts}" if counts else ""))
	for finding in findings[:_SHOWN_PER_CHECK]:
		emit_progress(f"  {_line(finding)}")
	if len(findings) > _SHOWN_PER_CHECK:
		emit_progress(f"  … {len(findings) - _SHOWN_PER_CHECK} more on stdout")
	emit_progress()


def _render_verdict(
	*, tier: str, gate: str | None, ok: bool, results: list[dict], findings: list[dict], files: CheckedFiles,
) -> None:
	errors = [finding for finding in findings if finding["severity"] == "error"]
	if errors:
		emit_progress("Errors:")
		for finding in errors[:_SHOWN_AT_THE_END]:
			emit_progress(f"  {finding['gate']} · {finding['check']}: {_line(finding)}")
		if len(errors) > _SHOWN_AT_THE_END:
			emit_progress(f"  … {len(errors) - _SHOWN_AT_THE_END} more on stdout")
	failed = sum(1 for result in results if not result["ok"])
	emit_progress(
		f"{gate or 'Quality Gate'} ({tier}): {'PASS' if ok else 'FAIL'}, "
		f"{failed} of {len(results)} check(s) failed "
		f"[commit {files.commit[:12]}, artifacts {(files.artifact_commit or 'none')[:12]}]"
	)
