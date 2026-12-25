import { execFileSync } from "child_process";
import { mkdtempSync, rmSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import { join } from "path";
import { afterEach, describe, expect, it } from "vitest";
import { invokePyScript, InvokeError } from "pycli_invoke_ts_module";

const PYTHON = process.platform === "win32" ? "python" : "python3";
const folders: string[] = [];

afterEach(() => {
	for (const folder of folders.splice(0)) {
		rmSync(folder, { recursive: true, force: true });
	}
});

// The committed entry acts like a red gate. Only the launcher can call
// start, and the working folder has no launcher or entry of its own.
const RED = `# Grove Python entry 1
import json, sys

def start(*, root, commit, cwd, argv):
    print("[1/2] first", file=sys.stderr, flush=True)
    sys.stderr.write("[2/2] sec")
    sys.stderr.flush()
    sys.stderr.write("ond\\nlast without a newline")
    print(json.dumps({"ok": False, "args": argv, "isolated": sys.flags.isolated}))
    return 1
`;

function commitEntry(folder: string, { source }: { source: string }): void {
	const entry = join(folder, "py_entry.py");
	writeFileSync(entry, source);
	const commit = `
import sys
from pathlib import Path
import py_bootstrap, version_control_repository_py_module, version_control_py_module
root = Path(sys.argv[1])
if not (root / ".git").exists():
    version_control_repository_py_module.start_repository("dev", root=root)
version_control_py_module.commit_paths(["py_entry.py"], message="Set the entry", root=root)
`;
	execFileSync(PYTHON, ["-B", "-c", commit, folder], {
		env: {
			...process.env,
			GIT_CONFIG_NOSYSTEM: "1",
			GIT_CONFIG_GLOBAL: process.platform === "win32" ? "NUL" : "/dev/null",
			GIT_AUTHOR_NAME: "Test",
			GIT_COMMITTER_NAME: "Test",
			GIT_AUTHOR_EMAIL: "test@example.invalid",
			GIT_COMMITTER_EMAIL: "test@example.invalid",
		},
	});
	rmSync(entry);
}

function groveOfOneEntry(): string {
	const folder = mkdtempSync(join(tmpdir(), "pycli invoke "));
	folders.push(folder);
	commitEntry(folder, { source: RED });
	return folder;
}

describe("invokePyScript", () => {
	it("passes on each line of stderr, joined across chunks, while the run is in flight", async () => {
		const lines: string[] = [];
		await invokePyScript("red_py_script", {
			groveFolderRoot: groveOfOneEntry(),
			pythonCommand: PYTHON,
			onStderrLine: (line) => lines.push(line),
			payloadExitCodes: [0, 1],
		});
		expect(lines).toEqual(["[1/2] first", "[2/2] second", "last without a newline"]);
	});

	it("starts isolated and forwards each argument, accepting an exit the caller names", async () => {
		const args = ["--tier", "two words", "-C", "café"];
		const payload = await invokePyScript("red_py_script", {
			groveFolderRoot: groveOfOneEntry(),
			pythonCommand: PYTHON,
			args,
			payloadExitCodes: [0, 1],
		});
		expect(payload).toEqual({ ok: false, args: ["red_py_script", ...args], isolated: 1 });
	});

	it("refuses a payload whose exit the caller did not name", async () => {
		await expect(
			invokePyScript("red_py_script", { groveFolderRoot: groveOfOneEntry(), pythonCommand: PYTHON }),
		).rejects.toBeInstanceOf(InvokeError);
	});

	it("ignores drafts, takes the next commit and reports a refusal from the launcher", async () => {
		const folder = groveOfOneEntry();
		const call = () => invokePyScript("gate_py_script", {
			groveFolderRoot: folder, pythonCommand: PYTHON, payloadExitCodes: [0, 1],
		});
		const green = RED.replace("False", "True").replace("return 1", "return 0");
		writeFileSync(join(folder, "py_entry.py"), green);
		writeFileSync(join(folder, "pycli_launcher.py"), "raise AssertionError()");
		expect(await call()).toMatchObject({ ok: false });
		commitEntry(folder, { source: green });
		expect(await call()).toMatchObject({ ok: true });
		commitEntry(folder, { source: "print(42)" });
		writeFileSync(join(folder, "py_entry.py"), green);
		await expect(call()).rejects.toThrow("unrecognized py_entry.py");
	});
});
