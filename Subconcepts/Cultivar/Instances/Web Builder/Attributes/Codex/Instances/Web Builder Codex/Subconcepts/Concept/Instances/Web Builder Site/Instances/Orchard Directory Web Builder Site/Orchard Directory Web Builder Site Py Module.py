from pathlib import Path

import grovehost_site_py_module


def get_groves(request: dict, *, root: Path | None = None) -> dict:
	# The `@GroveHost Program` that answers this route sees its own `@Grove` alone,
	# so it reads each `@Grove` from the list the sync wrote in the `@Heirloom`.
	return {
		"groves": [
			{"name": grove["grove"], "address": grove["address"]}
			for grove in grovehost_site_py_module.listed_grovehost_sites(root=root)
		]
	}
