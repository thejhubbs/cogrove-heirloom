import pytest

import concept_shell_py_module
import py_lib_py_module


_P_CODEX = "Subconcepts/Cultivar/Instances/P/Attributes/Codex/Instances/P Codex"
_Q_CODEX = "Subconcepts/Cultivar/Instances/Q/Attributes/Codex/Instances/Q Codex"

_INSTANCE_HEADS = (
	"Subconcepts/Cultivar/Instances/P/P.mdai",
	"Subconcepts/Cultivar/Instances/Q/Q.mdai",
	f"{_P_CODEX}/P Codex.mdai",
	f"{_Q_CODEX}/Q Codex.mdai",
)

_Q_FACET_HOME = f"{_Q_CODEX}/Subconcepts/Concept/Instances/Facet/Facet.mdai"


@pytest.fixture
def listing(monkeypatch):
	def install(*paths: str) -> None:
		monkeypatch.setattr(
			py_lib_py_module,
			"listed_paths",
			lambda name=None: [*_INSTANCE_HEADS, *paths],
		)

	return install


def test_a_shell_with_one_concept_folder_in_another_codex_is_quiet(listing) -> None:
	listing(
		_Q_FACET_HOME,
		f"{_P_CODEX}/Subconcepts/Concept Shell/Instances/Facet/Variants/Note/Note.mdai",
	)
	assert concept_shell_py_module.concept_shell_problems() == ()


def test_an_instance_without_a_promise_facet_outside_the_shell_collector_is_refused(listing) -> None:
	listing(
		_Q_FACET_HOME,
		f"{_P_CODEX}/Subconcepts/Concept/Instances/Facet/Variants/Note/Note.mdai",
	)
	(problem,) = concept_shell_py_module.concept_shell_problems()
	assert problem["sentence"].startswith(
		f"{_P_CODEX}/Subconcepts/Concept/Instances/Facet has no"
	)
	assert problem["paths"] == [f"{_P_CODEX}/P Codex.mdai"]


def test_a_shell_whose_concept_folder_is_in_its_own_codex_is_refused(listing) -> None:
	listing(
		f"{_P_CODEX}/Subconcepts/Concept/Instances/Facet/Facet.mdai",
		f"{_P_CODEX}/Subconcepts/Concept Shell/Instances/Facet/Variants/Note/Note.mdai",
	)
	(problem,) = concept_shell_py_module.concept_shell_problems()
	assert "exactly one" in problem["sentence"]
	assert problem["paths"] == [
		f"{_P_CODEX}/Subconcepts/Concept/Instances/Facet/Facet.mdai"
	]


def test_a_shell_with_no_concept_folder_is_refused(listing) -> None:
	listing(
		f"{_P_CODEX}/Subconcepts/Concept Shell/Instances/Facet/Variants/Note/Note.mdai",
	)
	(problem,) = concept_shell_py_module.concept_shell_problems()
	assert problem["sentence"].endswith("found: none")
	assert problem["paths"] == [f"{_P_CODEX}/P Codex.mdai"]


def test_a_shell_with_two_concept_folders_is_shown_on_each(listing) -> None:
	p_home = f"{_P_CODEX}/Subconcepts/Concept/Instances/Other/Subconcepts/Facet/Facet.mdai"
	listing(
		_Q_FACET_HOME,
		p_home,
		f"{_P_CODEX}/Subconcepts/Concept/Instances/Other/Other.mdai",
		f"{_P_CODEX}/Subconcepts/Concept Shell/Instances/Facet/Variants/Note/Note.mdai",
	)
	(problem,) = concept_shell_py_module.concept_shell_problems()
	assert "exactly one" in problem["sentence"]
	assert problem["paths"] == sorted([_Q_FACET_HOME, p_home])


def test_a_shell_carrying_a_promise_facet_is_refused(listing) -> None:
	listing(
		_Q_FACET_HOME,
		f"{_P_CODEX}/Subconcepts/Concept Shell/Instances/Facet/Facet.mdai",
	)
	(problem,) = concept_shell_py_module.concept_shell_problems()
	assert "has no `@Promise Facet`" in problem["sentence"]
	assert problem["paths"] == [
		f"{_P_CODEX}/Subconcepts/Concept Shell/Instances/Facet/Facet.mdai"
	]


def test_a_shell_outside_a_codex_instance_is_refused(listing) -> None:
	listing(
		_Q_FACET_HOME,
		"Subconcepts/Cultivar/Instances/P/Subconcepts/Concept Shell/Instances/Facet/Variants/Note/Note.mdai",
	)
	(problem,) = concept_shell_py_module.concept_shell_problems()
	assert "outside an `@Instance` of `@Codex`" in problem["sentence"]
	assert problem["paths"] == ["Subconcepts/Cultivar/Instances/P/P.mdai"]


def test_only_a_folder_directly_in_the_shell_collector_is_a_shell() -> None:
	shell = tuple(f"{_P_CODEX}/Subconcepts/Concept Shell/Instances/Facet".split("/"))
	assert concept_shell_py_module.is_concept_shell(shell)
	assert not concept_shell_py_module.is_concept_shell((*shell, "Variants", "Note"))
	assert not concept_shell_py_module.is_concept_shell(shell[:-1])
