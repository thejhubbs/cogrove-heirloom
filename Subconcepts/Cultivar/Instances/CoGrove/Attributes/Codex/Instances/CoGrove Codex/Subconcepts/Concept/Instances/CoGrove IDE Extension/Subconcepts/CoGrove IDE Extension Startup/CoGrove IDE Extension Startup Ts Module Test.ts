import { execFileSync, spawn } from "child_process";
import { once } from "events";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import { join } from "path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ExtensionContext } from "vscode";
import { activate } from "cogrove_ide_extension_startup_ts_module";

const editor = vi.hoisted(() => ({
	document: { uri: { scheme: "file", fsPath: "pocket/Heirloom Grove.mdai" } },
	window: {
		activeTextEditor: undefined as { document: unknown } | undefined,
		createOutputChannel: () => ({ appendLine: vi.fn(), show: vi.fn() }),
		onDidChangeActiveTextEditor: vi.fn(),
		showInformationMessage: vi.fn(),
	},
	registerCommand: vi.fn(),
	showStatus: vi.fn(),
	rootFor: vi.fn(),
	rootForFolder: vi.fn(),
}));

vi.mock("vscode", () => ({
	window: editor.window,
	workspace: { onDidChangeWorkspaceFolders: vi.fn(), workspaceFolders: [{ uri: { scheme: "file", fsPath: "primary" } }] },
	commands: { registerCommand: editor.registerCommand },
}));
vi.mock("cogrove_ide_grove_root_ts_module", () => ({
	RootKeeper: class {
		rootFor = editor.rootFor;
		rootForFolder = editor.rootForFolder;
		onDidDrop = vi.fn();
		onDidGate = vi.fn();
	},
}));
vi.mock("cogrove_ide_status_bar_ts_module", () => ({ registerStatusBar: () => ({ show: editor.showStatus }) }));
vi.mock("cogrove_ide_navigation_ts_module", () => ({ registerNavigation: () => [] }));
vi.mock("cogrove_ide_hover_ts_module");
vi.mock("cogrove_ide_symbols_ts_module");
vi.mock("cogrove_ide_folding_ts_module");
vi.mock("cogrove_ide_indentation_ts_module");
vi.mock("cogrove_ide_diagnostics_ts_module");
vi.mock("cogrove_ide_completion_ts_module");

describe("CoGrove: Run Quality Gate", () => {
	const primary = { discovery: { groveFolderRoot: "primary" }, results: {}, runGate: vi.fn() };
	const pocket = { discovery: { groveFolderRoot: "pocket" }, results: {}, runGate: vi.fn() };
	let runFull: () => Promise<void>;

	beforeEach(async () => {
		vi.clearAllMocks();
		editor.window.activeTextEditor = { document: editor.document };
		editor.rootFor.mockResolvedValue(pocket);
		editor.rootForFolder.mockResolvedValue(primary);
		await activate({ subscriptions: [] } as unknown as ExtensionContext);
		runFull = editor.registerCommand.mock.calls.find(([name]) => name === "cogrove-ide.runQualityGate")![1];
	});

	it("checks the Grove of the document in view", async () => {
		await runFull();
		expect(editor.rootFor).toHaveBeenCalledWith(editor.document);
		expect(pocket.runGate).toHaveBeenCalledWith("full");
		expect(editor.rootForFolder).not.toHaveBeenCalled();
	});

	it("refuses a file with no recognizable Grove even after it had a root", async () => {
		editor.rootFor.mockResolvedValue(undefined);
		await runFull();
		expect(editor.window.showInformationMessage).toHaveBeenCalledWith(expect.stringContaining("active document"));
		expect(editor.rootForFolder).not.toHaveBeenCalled();
		expect(pocket.runGate).not.toHaveBeenCalled();
		expect(primary.runGate).not.toHaveBeenCalled();
	});

	it("clears and restores the verdict when the same tab loses and regains its Grove", async () => {
		editor.rootFor.mockResolvedValueOnce(undefined);
		await runFull();
		expect(editor.showStatus).toHaveBeenLastCalledWith({ groveFolderRoot: undefined, view: undefined, running: [] });
		await runFull();
		expect(editor.showStatus).toHaveBeenLastCalledWith(expect.objectContaining({ groveFolderRoot: "pocket" }));
	});

	it("uses the first Grove in the window when no document is active", async () => {
		editor.window.activeTextEditor = undefined;
		await runFull();
		expect(editor.rootForFolder).toHaveBeenCalledWith("primary");
		expect(primary.runGate).toHaveBeenCalledWith("full");
	});
});

it("bundles the launcher and follows the local map without reading the enclosing drafts", async () => {
	const work = mkdtempSync(join(tmpdir(), "editor build "));
	try {
		const code = join(work, ".cache/pycli/run/commit");
		const extension = join(code, "Subconcepts/Cultivar/Instances/Extension");
		const startup = join(extension, "Subconcepts/CoGrove IDE Extension Startup");
		mkdirSync(startup, { recursive: true });
		for (const name of ["package.json", "tsconfig.json", ".cache/tsconfig.paths.json"]) {
			writeFileSync(join(work, name), "broken");
		}
		writeFileSync(join(code, "tsconfig.json"), "{}");
		mkdirSync(join(code, ".cache"));
		const paths = { example_ts_module: ["../Example.ts"] };
		writeFileSync(join(code, ".cache/tsconfig.paths.json"), JSON.stringify({ compilerOptions: { paths } }));
		writeFileSync(join(code, "pycli_launcher.py"), "# launcher from the copy");
		writeFileSync(join(code, "Example.ts"), "declare const PYCLI_LAUNCHER: string; export const source = PYCLI_LAUNCHER;");
		writeFileSync(join(startup, "CoGrove IDE Extension Startup Ts Script.ts"), "export { source } from \"example_ts_module\";");
		writeFileSync(join(extension, "package.json"), "{}");
		copyFileSync(new URL("../../esbuild.js", import.meta.url), join(extension, "esbuild.js"));
		const options = {
			cwd: extension,
			env: { ...process.env, NODE_PATH: join(process.cwd(), "node_modules") },
			stdio: "pipe" as const,
		};
		const bundle = join(extension, "dist/extension.js");
		execFileSync(process.execPath, ["esbuild.js"], options);
		expect(readFileSync(bundle, "utf8")).toContain("# launcher from the copy");

		// A map change alone must be enough for a running watch build.
		rmSync(bundle);
		const child = spawn(process.execPath, ["esbuild.js", "--watch"], options);
		try {
			const built = (needle: string) => vi.waitFor(() => {
				expect(readFileSync(bundle, "utf8")).toContain(needle);
			}, { timeout: 4000 });
			await built("# launcher from the copy");
			writeFileSync(join(code, "Moved.ts"), 'export const source = "moved";');
			paths.example_ts_module = ["../Moved.ts"];
			writeFileSync(join(code, ".cache/tsconfig.paths.json"), JSON.stringify({ compilerOptions: { paths } }));
			await built("moved");
		} finally {
			if (child.exitCode === null) {
				const exited = once(child, "exit");
				child.kill();
				await exited;
			}
		}
	} finally {
		rmSync(work, { force: true, recursive: true });
	}
}, 12000);
