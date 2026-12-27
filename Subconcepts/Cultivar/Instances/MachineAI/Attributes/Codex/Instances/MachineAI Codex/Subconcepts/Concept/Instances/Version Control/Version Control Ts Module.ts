import { execFile } from "child_process";
import { realpath, stat } from "fs/promises";
import * as path from "path";
import { promisify } from "util";

const execute = promisify(execFile);
const COMMIT = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/;

export interface WorktreeVersion {
	commit: string;
	linked: boolean;
	privateCommit: string | null;
}

async function git(args: string[], { cwd }: { cwd: string }): Promise<string> {
	const { stdout } = await execute("git", args, { cwd, timeout: 5000, windowsHide: true });
	return stdout.replace(/\r?\n$/, "");
}

async function privateCommit(location: string, { cwd }: { cwd: string }): Promise<string | null> {
	try {
		await stat(location);
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
		throw error;
	}
	const dir = `--git-dir=${location}`;
	try {
		const id = await git([dir, "rev-parse", "--verify", "-q", "HEAD^{commit}"], { cwd });
		if (!COMMIT.test(id)) throw new Error("Invalid commit in the separate history");
		return id;
	} catch (error) {
		// An unborn history has no references. A damaged one must not
		// silently select results for a Grove without private files.
		if ((error as { code?: number }).code !== 1) throw error;
		try {
			await git([dir, "show-ref", "--head", "--quiet"], { cwd });
		} catch (refs) {
			if ((refs as { code?: number }).code === 1) return null;
			throw refs;
		}
		throw error;
	}
}

export async function readWorktreeVersion(
	folder: string,
	{ history }: { history: string },
): Promise<WorktreeVersion> {
	if (!/^[a-z][a-z0-9-]*$/.test(history)) throw new Error("Expected a name for the separate history");
	const cwd = await realpath(folder);
	const info = await git([
		"rev-parse", "--path-format=absolute", "--show-toplevel", "--git-dir", "--git-common-dir", "--verify", "HEAD^{commit}",
	], { cwd });
	const [top, state, common, commit] = info.split(/\r?\n/);
	if (!COMMIT.test(commit) || path.relative(cwd, top) !== "") throw new Error(`Cannot identify the version in ${folder}`);
	const linked = path.relative(state, common) !== "";
	return { commit, linked, privateCommit: linked ? null : await privateCommit(path.join(common, history), { cwd }) };
}
