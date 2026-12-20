import re
from dataclasses import dataclass

from coding_agent_harness_py_module import CodingAgentHarnessError, instance_path
from mdai_file_py_module import MdaiError, MdaiFile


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
	path = instance_path(preference=preference)
	try:
		choices = MdaiFile.from_path(path).get_mdai_heading("Model").mdai_headings
	except (OSError, MdaiError) as error:
		raise CodingAgentHarnessError(f"Cannot read `@{path.stem} - Model`") from error
	for choice in choices:
		if choice.mdai_heading.casefold() != name:
			continue
		values = _SPAN.findall(choice.mdai_heading_body_text)
		if len(values) != 2 or not all(value.strip() for value in values):
			raise CodingAgentHarnessError(f"{path.stem} needs a model and effort for {choice.mdai_heading}")
		return TierFill(harness=path.stem, tier=choice.mdai_heading, model=values[0], effort=values[1])
	known = ", ".join(choice.mdai_heading for choice in choices)
	raise CodingAgentHarnessError(f"unknown tier {tier!r} for {path.stem}. Choose from {known}")
