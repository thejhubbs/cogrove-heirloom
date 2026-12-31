import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type * as vscode from "vscode";
import { RootKeeper } from "cogrove_ide_grove_root_ts_module";
import { readResults, runQualityGate } from "quality_gate_ts_module";
import type { GatePayload, GateResults } from "quality_gate_ts_module";
import { runProbe } from "system_probe_ts_module";
import type { ProbePayload } from "system_probe_ts_module";

const editor = vi.hoisted(() => ({
	save: vi.fn(),
	pattern: vi.fn(),
	folders: vi.fn(),
	close: vi.fn(),
	listen: () => ({ dispose: vi.fn() }),
}));
vi.mock("vscode", () => ({
	EventEmitter: class {
		event = editor.listen;
		fire = vi.fn();
		dispose = vi.fn();
	},
	Uri: { file: (fsPath: string) => ({ scheme: "file", fsPath }) },
	RelativePattern: editor.pattern,
	workspace: {
		workspaceFolders: [], textDocuments: [],
		onDidSaveTextDocument: editor.save,
		onDidChangeWorkspaceFolders: editor.folders,
		onDidCloseTextDocument: editor.close,
		getWorkspaceFolder: () => undefined,
		createFileSystemWatcher: () => ({
			onDidChange: editor.listen, onDidCreate: editor.listen, onDidDelete: editor.listen, dispose: vi.fn(),
		}),
	},
}));
vi.mock("cultivar_ts_module", () => ({
	CULTIVAR_INSTANCES_REL: "trees",
	findGroveFolderRoot: async () => "garden",
	discoverCultivar: async () => ({ groveFolderRoot: "garden", cultivarRoots: new Map() }),
	isInCultivarTree: (file: string) => file.startsWith("garden/trees/"),
}));
vi.mock("system_probe_ts_module", () => ({ runProbe: vi.fn() }));
vi.mock("quality_gate_ts_module", async (original) => ({
	...await original<typeof import("quality_gate_ts_module")>(), readResults: vi.fn(), runQualityGate: vi.fn(),
}));

const first = { commit: "a".repeat(40), artifact_commit: null };
const second = { commit: "b".repeat(40), artifact_commit: null };
const probe = { system_probe_records: [] } as unknown as ProbePayload;
const fast = { ...first, ok: true, tier: "fast", started: "2026-12-16T12:00:00Z", checks: [], findings: [] } as GatePayload;
const tick = async (ms = 0) => vi.advanceTimersByTimeAsync(ms);

describe("the open Grove", () => {
	let keeper: RootKeeper;
	beforeEach(() => {
		vi.useFakeTimers();
		vi.resetAllMocks();
		for (const listen of [editor.save, editor.folders, editor.close]) listen.mockImplementation(editor.listen);
		vi.mocked(readResults).mockResolvedValue({ version: first });
		vi.mocked(runQualityGate).mockResolvedValue(fast);
		vi.mocked(runProbe).mockResolvedValue(probe);
		keeper = new RootKeeper({ log: vi.fn() });
	});
	afterEach(() => {
		keeper.dispose();
		vi.useRealTimers();
	});

	it("follows saves for navigation and commits for checks even after a failed index build", async () => {
		vi.mocked(runProbe).mockRejectedValueOnce(new Error("bad index"));
		const root = await keeper.rootForFolder("garden");
		await tick();
		expect(root?.lifecycle.lastBuildError).toBe("bad index");
		expect(runQualityGate).toHaveBeenCalledTimes(1);
		const save = editor.save.mock.calls[0][0];
		save({ uri: { fsPath: "garden/trees/Shelf.mdai" } });
		await tick(700);
		expect(runProbe).toHaveBeenCalledTimes(2);
		expect(runProbe).toHaveBeenLastCalledWith("garden", { onDisk: true, refreshTsPaths: true });
		expect(runQualityGate).toHaveBeenCalledTimes(1);

		vi.mocked(readResults).mockResolvedValue({ version: second });
		await tick(2200);
		const third = { ...second, artifact_commit: "c".repeat(40) };
		vi.mocked(readResults).mockResolvedValue({ version: third });
		await tick(2200);
		expect(root?.results).toEqual({ version: third });
		expect(runProbe).toHaveBeenCalledTimes(2);
		expect(vi.mocked(runQualityGate).mock.calls.map(([, options]) => options.tier)).toEqual(["fast", "fast", "fast"]);
		root?.runGate("full");
		await tick();
		expect(runQualityGate).toHaveBeenLastCalledWith("garden", expect.objectContaining({ tier: "full" }));
	});

	it("watches the application and rebuilds only for a save in this copy", async () => {
		await keeper.rootForFolder("garden");
		await tick();
		expect(editor.pattern).toHaveBeenCalledWith(expect.objectContaining({ fsPath: "garden" }), "{*.mdai,* *.json,Artifacts/**,trees/**}");
		const save = editor.save.mock.calls[0][0];
		for (const fsPath of [
			"other/Book.mdai", "garden/.cache/Book.mdai", "garden/README.md",
			"other/Book Ingredients.json", "garden/.cache/Book Ingredients.json", "garden/package.json",
			"other/Artifacts/Menu/Menu.mdai", "garden/.cache/artifact-snapshot/Artifacts/Menu/Menu.mdai",
		]) {
			save({ uri: { fsPath } });
		}
		await tick(700);
		expect(runProbe).toHaveBeenCalledTimes(1);
		save({ uri: { fsPath: "garden/Book Narrative.mdai" } });
		await tick(700);
		expect(runProbe).toHaveBeenCalledTimes(2);
		save({ uri: { fsPath: "garden/Book Ingredients.json" } });
		await tick(700);
		expect(runProbe).toHaveBeenCalledTimes(3);
		save({ uri: { fsPath: "garden/Artifacts/Menu/Menu.mdai" } });
		await tick(700);
		expect(runProbe).toHaveBeenCalledTimes(4);
		expect(runQualityGate).toHaveBeenCalledTimes(1);
	});

	it("picks up a verdict from another window, clears it on a read failure and stops polling on disposal", async () => {
		const root = await keeper.rootForFolder("garden");
		await tick();
		vi.mocked(readResults).mockResolvedValue({ version: first, fast });
		await tick(2100);
		expect(root?.results.fast).toEqual(fast);
		expect(runQualityGate).toHaveBeenCalledTimes(1);
		vi.mocked(readResults).mockRejectedValueOnce(new Error("unreadable snapshot"));
		await tick(2100);
		expect(root?.results).toEqual({});
		await tick(2100);
		expect(root?.results.fast).toEqual(fast);
		expect(runQualityGate).toHaveBeenCalledTimes(2);
		keeper.dispose();
		const count = vi.mocked(readResults).mock.calls.length;
		await tick(6000);
		expect(readResults).toHaveBeenCalledTimes(count);
	});

	it("keeps checking an open tab after its folder closes, then drops the poll and any queued run", async () => {
		const folder = { uri: { scheme: "file", fsPath: "garden" } };
		const change = editor.folders.mock.calls[0][0];
		let finish!: (result: GatePayload) => void;
		vi.mocked(runQualityGate).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
		change({ added: [folder], removed: [] });
		await tick();
		expect(runQualityGate).toHaveBeenCalledTimes(1);
		const doc = { uri: { scheme: "file", fsPath: "garden/file.mdai" } } as vscode.TextDocument;
		await keeper.rootFor(doc);
		change({ added: [], removed: [folder] });
		vi.mocked(readResults).mockResolvedValue({ version: second });
		await tick(2100);
		expect(readResults).toHaveBeenCalledTimes(2);
		editor.close.mock.calls[0][0](doc);
		finish(fast);
		await tick(6200);
		expect(readResults).toHaveBeenCalledTimes(2);
		expect(runQualityGate).toHaveBeenCalledTimes(1);
	});

	it("never replaces a new version with the result of a superseded read", async () => {
		const root = await keeper.rootForFolder("garden");
		await tick();
		let finish!: (results: GateResults) => void;
		vi.mocked(readResults).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
		await tick(2100);
		vi.mocked(readResults).mockResolvedValue({ version: second });
		root?.runGate("full");
		await tick();
		finish({ version: first, fast });
		await tick();
		expect(root?.results).toEqual({ version: second });
	});
});
