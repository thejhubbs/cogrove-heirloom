import dataclasses
import json
import logging
import os
from collections.abc import Mapping
from typing import Any

import coding_agent_harness_detection_py_module as harness_detection
import coding_agent_harness_headless_run_py_module as headless_run
from concept_py_module import Concept

logging.basicConfig(level=logging.INFO)

_MAX_DEPTH = 5
_DEPTH_ENV_VAR = "_DISPATCH_AN_AGENT_DEPTH"

DEFAULT_TIMEOUT = 600.0
DEFAULT_TIER = "Assistant"


def _prompt(skill: str, *, arguments: dict) -> str:
	prompt = f"You were dispatched to work without the user present. Invoke `@{skill}`"
	if arguments:
		args_clause = json.dumps(
			arguments,
			ensure_ascii=False,
			separators=(",", ":"),
		)
		prompt += f" with the following arguments: {args_clause}"
	return prompt + "."


def _resolve_skill(concept: str) -> str:
	return Concept.parse(concept, facet="Skill").to_string()


def dispatch_an_agent(
	*,
	concept: str,
	arguments: dict | None = None,
	tier: str = DEFAULT_TIER,
	preference: str | None = None,
	timeout: float | None = DEFAULT_TIMEOUT,
	environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
	if arguments is None:
		arguments = {}
	if not isinstance(arguments, dict):
		raise ValueError("arguments must be a JSON object.")

	env: Mapping[str, str] = os.environ if environ is None else environ
	logging.info("`@Dispatch an Agent` dispatches the `@Skill` of `@%s`", concept)

	current_depth = int(env.get(_DEPTH_ENV_VAR, "0"))
	if current_depth >= _MAX_DEPTH:
		raise RuntimeError(
			f"Recursion depth limit ({_MAX_DEPTH}) exceeded; "
			f"current depth: {current_depth}"
		)

	skill_name = _resolve_skill(concept)
	child = dict(env)
	child[_DEPTH_ENV_VAR] = str(current_depth + 1)
	if timeout == 0:
		timeout = None
	# A nested dispatch stays with its parent unless the caller names another
	# harness. A scheduled job has no parent and uses the Grove's preference.
	if preference is None:
		parent = harness_detection.detected_instance(env)
		if parent is not None:
			preference = parent.stem
	reply = headless_run.run_headless(
		preference=preference,
		prompt=_prompt(skill_name, arguments=arguments),
		tier=tier,
		environ=child,
		timeout=timeout,
	)
	return dataclasses.asdict(reply)
