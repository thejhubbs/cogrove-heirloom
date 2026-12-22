import re
from dataclasses import dataclass

from coding_agent_harness_py_module import CodingAgentHarnessError, instance_document
from mdai_file_py_module import MdaiError


_SPAN = re.compile(r"`([^`\n]+)`")


@dataclass(frozen=True)
class TierFill:
	harness: str
	tier: str
	model: str
	effort: str


def model_for(tier: str, *, preference: str | None = None) -> TierFill:
	name = " ".join(tier.split()).casefold()
	if not name:
		raise ValueError("tier must name a `@Coding Agent Harness Model Tier`")
	if not name.endswith(" tier"):
		name += " tier"
	document = instance_document(preference=preference)
	harness = document.mdai_file_title
	try:
		choices = document.get_mdai_heading("Model").mdai_headings
	except (OSError, MdaiError) as error:
		raise CodingAgentHarnessError(f"Cannot read `@{harness} - Model`") from error
	for choice in choices:
		if choice.mdai_heading.casefold() != name:
			continue
		values = _SPAN.findall(choice.mdai_heading_body_text)
		if len(values) != 2 or not all(value.strip() for value in values):
			raise CodingAgentHarnessError(f"{harness} needs a model and effort for {choice.mdai_heading}")
		return TierFill(harness=harness, tier=choice.mdai_heading, model=values[0], effort=values[1])
	known = ", ".join(choice.mdai_heading for choice in choices)
	raise CodingAgentHarnessError(f"unknown tier {tier!r} for {harness}. Choose from {known}")
