import importlib
import json
import os
import sys
import traceback
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Literal

import py_bootstrap

import system_probe_py_module
import py_lib_py_module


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
class Check:
	name: str
	tier: _Tier
	run: Callable[[], list[Finding]]


@dataclass(frozen=True)
class GateInstance:
	cultivar: str
	concept: str
	py_module: str
	path: str


def emit_progress(message: str = "") -> None:
	print(message, file=sys.stderr)


def discover_instances() -> list[GateInstance]:
	payload = system_probe_py_module.probe_system(
		facet=["spec"],
		concept_kind=["instance"],
		parent_concept="Quality Gate",
	)
	instances: list[GateInstance] = []
	for system_probe_record in payload["system_probe_records"]:
		concept = system_probe_record["concept"]
		spec = PurePosixPath(system_probe_record["path"])
		instances.append(
			GateInstance(
				cultivar=system_probe_record["cultivar"],
				concept=concept,
				py_module=py_lib_py_module.identifier_from_concept(concept) + "_py_module",
				path=str(spec.with_name(f"{concept} Py Module.py")),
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
	instances = discover_instances()
	if gate is not None:
		instances = [instance for instance in instances if instance.concept == gate]
		if not instances:
			raise ValueError(f"no `@Instance` of `@Quality Gate` is named {gate!r}")

	started = datetime.now(timezone.utc).isoformat(timespec="seconds")
	planned = [(instance, check) for instance in instances for check in _checks(instance, tier=tier)]
	results: list[dict] = []
	findings: list[dict] = []
	for i, (instance, check) in enumerate(planned, start=1):
		emit_progress(f"[{i}/{len(planned)}] {instance.concept} · {check.name}")
		found = [
			{"gate": instance.concept, "check": check.name, **asdict(finding)}
			for finding in _run_check(check, instance=instance)
		]
		ok = not any(finding["severity"] == "error" for finding in found)
		results.append({"gate": instance.concept, "check": check.name, "tier": check.tier, "ok": ok})
		findings.extend(found)
		_render_check(check.name, ok=ok, findings=found)

	ok = all(result["ok"] for result in results)
	_render_verdict(tier=tier, gate=gate, ok=ok, results=results, findings=findings)
	payload = {"ok": ok, "tier": tier, "started": started, "checks": results, "findings": findings}
	# A run of one gate alone is no verdict on the `@Grove`, so only a whole run is kept.
	if gate is None:
		_write_result(payload)
	return payload


def _results_folder() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT / ".cache" / "quality-gate"


def _write_result(payload: dict) -> None:
	# Written beside its place and renamed over it, so a reader never sees half of it.
	folder = _results_folder()
	folder.mkdir(parents=True, exist_ok=True)
	written = folder / f".{payload['tier']}.{os.getpid()}.json"
	written.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
	os.replace(written, folder / f"{payload['tier']}.json")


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
		return [Check(name=instance.concept, tier="fast", run=lambda: [finding])]
	return [check for check in checks if tier == "full" or check.tier == "fast"]


def _load(instance: GateInstance) -> ModuleType:
	return importlib.import_module(instance.py_module)


def _run_check(check: Check, *, instance: GateInstance) -> list[Finding]:
	try:
		return list(check.run())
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


def _render_verdict(*, tier: str, gate: str | None, ok: bool, results: list[dict], findings: list[dict]) -> None:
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
		f"{failed} of {len(results)} check(s) failed"
	)
