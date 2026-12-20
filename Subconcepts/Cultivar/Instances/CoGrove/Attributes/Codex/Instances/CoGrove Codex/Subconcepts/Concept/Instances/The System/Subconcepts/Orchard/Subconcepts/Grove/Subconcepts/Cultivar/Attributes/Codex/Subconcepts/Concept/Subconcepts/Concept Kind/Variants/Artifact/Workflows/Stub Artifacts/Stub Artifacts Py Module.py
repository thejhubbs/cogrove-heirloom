from pathlib import Path

import py_bootstrap

import mdai_file_py_module
import py_lib_py_module
import version_control_py_module


_TEMPLATE_SUFFIX = " File Template"
_ARTIFACT_SUFFIX = " Artifact"


def _format_mdai_file_title(template: Path) -> str | None:
	mdai_body_section = mdai_file_py_module.MdaiFile.from_path(template).get_mdai_heading("Format", required=True)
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
	root = root or py_bootstrap.GROVE_FOLDER_ROOT
	suffix = _TEMPLATE_SUFFIX + mdai_file_py_module.MDAI_SUFFIX
	named: list[str] = []
	for rel in version_control_py_module.tracked_paths(root=root):
		if not rel.endswith(suffix):
			continue
		template = root / rel
		name = template.stem.removesuffix(_TEMPLATE_SUFFIX) + _ARTIFACT_SUFFIX
		# A template in which the `@Mdai File Title` is a placeholder shapes an
		# `@Artifact` that `@The User` names, which `@The System` cannot name
		# ahead of them.
		if _format_mdai_file_title(template) != name:
			continue
		artifact = (
			template.parent
			/ py_lib_py_module.ARTIFACTS_COLLECTOR
			/ name
			/ f"{name}{mdai_file_py_module.MDAI_SUFFIX}"
		)
		named.append(artifact.relative_to(root).as_posix())
	return named


def stub_artifacts(*, root: Path | None = None) -> dict:
	root = root or py_bootstrap.GROVE_FOLDER_ROOT
	written: list[str] = []
	kept: list[str] = []
	for rel in named_artifacts(root=root):
		artifact = root / rel
		if artifact.exists():
			kept.append(rel)
			continue
		artifact.parent.mkdir(parents=True, exist_ok=True)
		mdai_file_py_module.MdaiFile.create(mdai_file_title=artifact.stem).write(path=artifact)
		written.append(rel)
	return {"written": written, "kept": kept}
