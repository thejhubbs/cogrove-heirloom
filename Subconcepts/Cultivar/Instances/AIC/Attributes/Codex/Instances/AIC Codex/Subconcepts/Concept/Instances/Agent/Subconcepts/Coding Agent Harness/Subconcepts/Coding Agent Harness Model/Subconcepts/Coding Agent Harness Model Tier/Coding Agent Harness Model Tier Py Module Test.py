import pytest

import coding_agent_harness_model_tier_py_module as tiers
import coding_agent_harness_py_module as harness


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A caller keeps the same description of the work while choosing either harness.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("tier", "effort"), [
	("Assistant", "medium"), ("Coding", "high"), ("Review", "xhigh"),
])
def test_every_harness_can_fill_each_tier(tier: str, effort: str) -> None:
	for name in harness.supported_instances():
		model = tiers.model_for(tier, preference=name)
		assert model.tier == tier + " Tier"
		assert model.harness == name
		assert model.model and model.effort == effort


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A caller can spell the tier as a heading or use its short name.
@pytest.mark.parametrize("written", ["review", "Review Tier", "  REVIEW  tier "])
def test_a_tier_is_named_in_any_case(written: str) -> None:
	assert tiers.model_for(written, preference="Claude Code").tier == "Review Tier"


# An unrecognized level of work has no silent substitute.
def test_an_unknown_or_blank_tier_is_refused() -> None:
	with pytest.raises(harness.CodingAgentHarnessError, match="unknown tier"):
		tiers.model_for("Debugging", preference="Codex")
	with pytest.raises(ValueError):
		tiers.model_for("  ")
