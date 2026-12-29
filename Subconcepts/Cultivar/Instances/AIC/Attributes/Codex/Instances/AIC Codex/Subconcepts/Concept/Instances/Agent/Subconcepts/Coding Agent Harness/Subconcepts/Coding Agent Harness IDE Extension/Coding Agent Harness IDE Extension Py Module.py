from urllib.parse import quote

from coding_agent_harness_py_module import CodingAgentHarnessError, instance_document
import ide_extension_management_py_module as extensions
import ide_launch_py_module
from ide_py_module import IdeError
from mdai_file_py_module import MdaiError, MdaiFile


def _extension_id(document: MdaiFile) -> str:
	try:
		body = document.get_mdai_heading("IDE Extension").mdai_heading_body_text
		identity = body.split("`", 2)
		if len(identity) != 3:
			raise ValueError("Missing extension ID")
		return extensions.extension_key(identity[1])
	except (OSError, MdaiError, ValueError) as error:
		raise CodingAgentHarnessError(f"Cannot read `@{document.mdai_file_title} - IDE Extension`") from error


def extension_id(*, preference: str | None = None) -> str:
	return _extension_id(instance_document(preference=preference))


def ide_chat_link(prompt: str, *, preference: str | None = None) -> str | None:
	document = instance_document(preference=preference)
	if document.mdai_file_title != "Claude Code Harness" or len(prompt) > 5000:
		return None
	destination = "open?prompt=" + quote(prompt, safe="")
	try:
		return ide_launch_py_module.extension_link(_extension_id(document), destination=destination)
	except IdeError as error:
		raise CodingAgentHarnessError(str(error)) from error
