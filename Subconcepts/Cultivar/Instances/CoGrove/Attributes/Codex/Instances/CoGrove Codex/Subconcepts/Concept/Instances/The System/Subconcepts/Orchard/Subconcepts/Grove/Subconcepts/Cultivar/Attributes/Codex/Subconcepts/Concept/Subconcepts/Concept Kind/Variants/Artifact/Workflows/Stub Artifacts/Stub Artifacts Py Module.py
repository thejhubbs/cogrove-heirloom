from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import mdai_file_py_module
import py_lib_py_module


_TEMPLATE_SUFFIX = " File Template"
_ARTIFACT_SUFFIX = " Artifact"


def _format_mdai_file_title(text: str) -> str | None:
	mdai_body_section = mdai_file_py_module.MdaiFile.from_text(text).get_mdai_heading("Format", required=True)
	inner: list[str] = []
	fenced = False
	for line in mdai_body_section.mdai_heading_body_text_lines:
		if line.lstrip().startswith("```"):
			fenced = not fenced
			continue
		if fenced:
			inner.append(line)
	return mdai_file_py_module.MdaiFile.from_text("\n".join(inner) + "\n").mdai_file_title


def named_artifacts(*, root: Path | None = None) -> list[str]:
	source = py_lib_py_module.CommittedFiles(root=root)
	suffix = _TEMPLATE_SUFFIX + mdai_file_py_module.MDAI_SUFFIX
	named: list[str] = []
	for rel in source.paths:
		if not rel.endswith(suffix):
			continue
		template = source.root / rel
		name = template.stem.removesuffix(_TEMPLATE_SUFFIX) + _ARTIFACT_SUFFIX
		# A template in which the `@Mdai File Title` is a placeholder shapes an
		# `@Artifact` that `@The User` names, which `@The System` cannot name
		# ahead of them.
		if _format_mdai_file_title(source.read_text(template)) != name:
			continue
		artifact = (
			template.parent
			/ py_lib_py_module.ARTIFACTS_COLLECTOR
			/ name
			/ f"{name}{mdai_file_py_module.MDAI_SUFFIX}"
		)
		named.append(artifact.relative_to(source.root).as_posix())
	return named


def stub_artifacts(*, root: Path | None = None) -> dict:
	root = root or py_bootstrap.GROVE_FOLDER_ROOT
	stubs: dict[str, bytes] = {}
	kept: list[str] = []
	for rel in named_artifacts(root=root):
		artifact = root / rel
		if artifact.exists():
			kept.append(rel)
			continue
		document = mdai_file_py_module.MdaiFile.create(mdai_file_title=artifact.stem)
		stubs[rel] = document.render().encode("utf-8")
	if stubs:
		artifact_history_py_module.save_changes(stubs, message="Stub missing Artifacts for the Quality Gate", root=root)
	return {"written": list(stubs), "kept": kept}
