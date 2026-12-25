import { execFileSync } from "child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import { join } from "path";
import { expect, it } from "vitest";
import { readWorktreeVersion } from "version_control_ts_module";

const stage = `
import json, sys
from pathlib import Path
import py_bootstrap, version_control_repository_py_module as repository
import version_control_py_module as control, version_control_worktree_py_module as worktrees
folder = Path(sys.argv[1])
repository.start_repository("dev", root=folder)
(folder / "shared").write_text("shared")
commit = control.commit_paths(["shared"], message="Start a shelf", root=folder)
worktrees.open_worktree(folder / "side", name="side", commit=commit, root=folder)
private = repository.private_history("notes", root=folder)
(folder / "note").write_text("private")
saved = private.commit_paths(["note"], message="Keep a note")
repository.private_history("empty", root=folder)
print(json.dumps([commit, saved]))
`;

it("keeps each worktree at its own boundary and distinguishes an empty history from a broken one", async () => {
	const folder = mkdtempSync(join(tmpdir(), "reading a worktree "));
	try {
		const [commit, saved] = JSON.parse(execFileSync(process.platform === "win32" ? "python" : "python3", ["-B", "-c", stage, folder], {
			encoding: "utf8",
			env: {
				...process.env, GIT_CONFIG_NOSYSTEM: "1", GIT_CONFIG_GLOBAL: process.platform === "win32" ? "NUL" : "/dev/null",
				GIT_AUTHOR_NAME: "Test", GIT_COMMITTER_NAME: "Test",
				GIT_AUTHOR_EMAIL: "test@example.invalid", GIT_COMMITTER_EMAIL: "test@example.invalid",
			},
		}));
		const notes = { history: "notes" };
		expect(await readWorktreeVersion(folder, notes)).toEqual({ commit, privateCommit: saved, linked: false });
		expect(await readWorktreeVersion(join(folder, "side"), notes)).toEqual({ commit, privateCommit: null, linked: true });
		for (const history of ["empty", "absent"]) {
			expect(await readWorktreeVersion(folder, { history })).toEqual({ commit, privateCommit: null, linked: false });
		}
		const gone = join(folder, ".worktrees", "gone");
		mkdirSync(gone, { recursive: true });
		await expect(readWorktreeVersion(gone, notes)).rejects.toThrow();
		writeFileSync(join(folder, ".git", "notes", "HEAD"), "broken\n");
		await expect(readWorktreeVersion(folder, notes)).rejects.toThrow();
	} finally {
		rmSync(folder, { recursive: true, force: true });
	}
});
