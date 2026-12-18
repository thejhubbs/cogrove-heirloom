import { mkdtempSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { invokePyScript, InvokeError } from "pycli_invoke_ts_module";

// A `@Grove` of one `py_entry.py`, which prints what a red `@Quality Gate` run would:
// progress on stderr, a payload on stdout, and exit 1.
function groveOfOneEntry(): string {
	const folder = mkdtempSync(path.join(tmpdir(), "pycli-invoke-"));
	writeFileSync(
		path.join(folder, "py_entry.py"),
		[
			"import json, sys",
			"print('[1/2] first', file=sys.stderr, flush=True)",
			"sys.stderr.write('[2/2] sec')",
			"sys.stderr.flush()",
			"sys.stderr.write('ond\\nlast without a newline')",
			"print(json.dumps({'ok': False}))",
			"sys.exit(1)",
		].join("\n"),
	);
	return folder;
}

const PYTHON = process.platform === "win32" ? "python" : "python3";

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

	it("returns the payload of an exit the caller names", async () => {
		const payload = await invokePyScript<{ ok: boolean }>("red_py_script", {
			groveFolderRoot: groveOfOneEntry(),
			pythonCommand: PYTHON,
			payloadExitCodes: [0, 1],
		});
		expect(payload).toEqual({ ok: false });
	});

	it("refuses a payload whose exit the caller did not name", async () => {
		await expect(
			invokePyScript("red_py_script", { groveFolderRoot: groveOfOneEntry(), pythonCommand: PYTHON }),
		).rejects.toBeInstanceOf(InvokeError);
	});
});
