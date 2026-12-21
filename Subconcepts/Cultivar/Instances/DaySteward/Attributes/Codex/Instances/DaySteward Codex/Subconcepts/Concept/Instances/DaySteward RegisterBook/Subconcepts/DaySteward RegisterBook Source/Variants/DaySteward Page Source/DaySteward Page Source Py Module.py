import re
from pathlib import Path

import py_bootstrap

import artifact_history_py_module
import daysteward_registerbook_source_py_module

_CACHE_RELATIVE = ".cache/daysteward-page-source"
_PAGES = "Pages"
# What a file's name may not hold on some `@Operating System` a `@Grove` runs on.
_UNNAMEABLE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def _root() -> Path:
	return py_bootstrap.GROVE_FOLDER_ROOT


@artifact_history_py_module.one_snapshot()
def fetch_pages(source: str, *, commit: str | None = None) -> dict:
	artifact_history_py_module.snapshot(commit=commit)
	record = daysteward_registerbook_source_py_module.record(source)
	name = record["name"]
	pages = daysteward_registerbook_source_py_module.mdai_heading_texts(record, mdai_body_section_title=_PAGES)
	if not pages:
		raise ValueError(
			f"{name} holds no page under `## Pages`. "
			"The `@Artifact` of a website names each page that lists events, with its address."
		)
	relative = f"{_CACHE_RELATIVE}/{name}"
	folder = _root() / relative
	folder.mkdir(parents=True, exist_ok=True)
	# A page the `@Artifact` no longer names leaves no file behind to be read as one it does.
	for stale in folder.iterdir():
		if stale.is_file():
			stale.unlink()
	fetched: list[dict] = []
	failed: list[dict] = []
	for page, text in pages.items():
		try:
			address = daysteward_registerbook_source_py_module.written_address(text)
			if address is None:
				raise ValueError(f"The page {page} of {name} holds no address.")
			body = daysteward_registerbook_source_py_module.fetch(address, what=f"The page {page} of {name}")
		except ValueError as exc:
			failed.append({"page": page, "why": str(exc)})
			continue
		file = f"{_UNNAMEABLE.sub('-', page).strip() or 'page'}.html"
		if (folder / file).exists():
			file = f"{len(fetched) + 1} {file}"
		(folder / file).write_bytes(body)
		fetched.append({"page": page, "file": f"{relative}/{file}", "bytes": len(body)})
	if not fetched:
		raise ValueError(" ".join(page["why"] for page in failed))
	return {"source": name, "pages": fetched, "failed": failed}
