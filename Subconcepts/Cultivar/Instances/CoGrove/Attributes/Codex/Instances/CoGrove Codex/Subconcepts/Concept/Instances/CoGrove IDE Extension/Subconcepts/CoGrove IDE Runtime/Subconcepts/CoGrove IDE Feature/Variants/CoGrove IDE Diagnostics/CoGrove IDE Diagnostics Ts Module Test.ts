import { createHash } from "crypto";
import { mkdtempSync, rmSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import { join } from "path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type * as vscode from "vscode";
import { registerDiagnostics } from "cogrove_ide_diagnostics_ts_module";
import type { GroveRoots } from "cogrove_ide_grove_root_ts_module";
import { readResults } from "quality_gate_ts_module";
import type { GateResults } from "quality_gate_ts_module";

const editor = vi.hoisted(() => {
	const listen = () => vi.fn(() => ({ dispose: vi.fn() }));
	return {
		open: listen(), change: listen(), save: listen(), close: listen(), external: listen(),
		gate: listen(), drop: listen(), provider: listen(), command: listen(),
		set: vi.fn(), clear: vi.fn(), edit: vi.fn(), replace: vi.fn(),
		docs: [] as unknown[],
		file: (fsPath: string) => ({ fsPath, toString: () => fsPath }),
	};
});
vi.mock("vscode", () => ({
	Disposable: { from: (...items: vscode.Disposable[]) => ({ dispose: () => items.forEach((item) => item.dispose()) }) },
	Uri: { file: editor.file },
	Range: class {
		readonly start: vscode.Position;
		readonly end: vscode.Position;
		constructor(...positions: [vscode.Position, vscode.Position]) {
			[this.start, this.end] = positions;
		}
		isEqual(other: vscode.Range) {
			return this.start.line === other.start.line && this.start.character === other.start.character
				&& this.end.line === other.end.line && this.end.character === other.end.character;
		}
	},
	Diagnostic: class {
		constructor(...args: [vscode.Range, string, number]) {
			const [range, message, severity] = args;
			Object.assign(this, { range, message, severity });
		}
	},
	DiagnosticSeverity: { Error: 0, Warning: 1 },
	CodeActionKind: { QuickFix: "quickfix" },
	CodeAction: class { constructor(readonly title: string) {} },
	WorkspaceEdit: class { replace = editor.replace; },
	commands: { registerCommand: editor.command },
	languages: {
		createDiagnosticCollection: () => ({ set: editor.set, delete: editor.clear, dispose: vi.fn() }),
		registerCodeActionsProvider: editor.provider,
	},
	workspace: {
		textDocuments: editor.docs, onDidOpenTextDocument: editor.open, onDidChangeTextDocument: editor.change,
		onDidSaveTextDocument: editor.save, onDidCloseTextDocument: editor.close, applyEdit: editor.edit,
		createFileSystemWatcher: () => ({
			onDidChange: editor.external, onDidCreate: vi.fn(() => ({ dispose: vi.fn() })),
			onDidDelete: vi.fn(() => ({ dispose: vi.fn() })), dispose: vi.fn(),
		}),
	},
}));
vi.mock("quality_gate_ts_module", async (original) => ({
	...await original<typeof import("quality_gate_ts_module")>(), readResults: vi.fn(),
}));

const text = "See `@Bok` in the café.\n";
const version = { commit: "a".repeat(40), artifact_commit: null };
const results: GateResults = {
	version,
	fast: {
		...version, tier: "fast", started: "2026-12-24T12:00:00Z", ok: false,
		checks: [{ gate: "Mdai Gate", check: "Links", tier: "fast", ok: false }],
		findings: [{
			gate: "Mdai Gate", check: "Links", path: "Reader.mdai", message: "`@Bok` resolves to no file",
			code: "concept-reference-broken", severity: "error", start_line: 1, end_line: 1,
			content_sha256: createHash("sha256").update(text).digest("hex"),
		}],
	},
};

function listener(mock: ReturnType<typeof vi.fn>, { index = 0 } = {}) {
	return mock.mock.calls[0][index];
}

describe("a committed finding in a file still being edited", () => {
	let folder: string;
	let path: string;
	let driver: vscode.Disposable;
	let buffer: string;
	let document: ReturnType<typeof open>;
	const open = () => ({
		uri: editor.file(path), version: 1, isClosed: false,
		positionAt: (offset: number) => ({ line: 0, character: offset }),
		getText: (range?: vscode.Range) => range ? buffer.slice(range.start.character, range.end.character) : buffer,
	});
	const root = () => ({ discovery: { groveFolderRoot: folder }, results, index: { allStems: () => ["Book"] } });
	const actions = async (diagnostics: vscode.Diagnostic[]) =>
		listener(editor.provider, { index: 1 }).provideCodeActions(document, {}, { diagnostics });
	beforeEach(() => {
		vi.clearAllMocks();
		folder = mkdtempSync(join(tmpdir(), "diagnostics "));
		path = join(folder, "Reader.mdai");
		buffer = text;
		writeFileSync(path, text);
		document = open();
		editor.docs.splice(0, editor.docs.length, document);
		vi.mocked(readResults).mockResolvedValue(results);
		driver = registerDiagnostics({
			rootFor: vi.fn(), onDidGate: editor.gate, onDidDrop: editor.drop,
		} as unknown as GroveRoots);
	});
	afterEach(() => {
		driver.dispose();
		rmSync(folder, { recursive: true, force: true });
	});

	it("clears marks on edit and withholds fixes until both saved bytes and open text match", async () => {
		listener(editor.gate)(root());
		await vi.waitFor(() => expect(editor.set).toHaveBeenCalledTimes(1));
		const diagnostics = editor.set.mock.calls[0][1];
		expect(diagnostics[0].range.start.character).toBe(6);
		const [fix] = await actions(diagnostics);
		expect(fix.title).toContain("Book");
		const apply = listener(editor.command, { index: 1 });

		buffer = "\n" + text;
		document.version++;
		listener(editor.change)({ document });
		expect(editor.clear).toHaveBeenLastCalledWith(document.uri);
		expect(await actions(diagnostics)).toEqual([]);
		await apply(...fix.command.arguments);
		expect(editor.edit).not.toHaveBeenCalled();

		writeFileSync(path, buffer);
		buffer = text;
		document.version++;
		listener(editor.save)(document);
		expect(await actions(diagnostics)).toEqual([]);
		expect(editor.set).toHaveBeenCalledTimes(1);
		writeFileSync(path, text);
		listener(editor.external)(document.uri);
		await vi.waitFor(() => expect(editor.set).toHaveBeenCalledTimes(2));
		const [restored] = await actions(diagnostics);
		await apply(...restored.command.arguments);
		expect(editor.replace).toHaveBeenCalledWith(document.uri, diagnostics[0].range, "Book");
		expect(editor.edit).toHaveBeenCalledTimes(1);
	});

	it("refuses an earlier menu item after a save outside the editor or a later commit", async () => {
		listener(editor.gate)(root());
		await vi.waitFor(() => expect(editor.set).toHaveBeenCalledTimes(1));
		const [fix] = await actions(editor.set.mock.calls[0][1]);
		const apply = listener(editor.command, { index: 1 });
		writeFileSync(path, "\n" + text);
		await apply(...fix.command.arguments);
		writeFileSync(path, text);
		vi.mocked(readResults).mockResolvedValue({ version });
		await apply(...fix.command.arguments);
		vi.mocked(readResults).mockResolvedValue({ version: { ...version, commit: "b".repeat(40) } });
		await apply(...fix.command.arguments);
		expect(editor.edit).not.toHaveBeenCalled();
	});

	it("marks a closed file by its saved bytes and never restores a dropped root", async () => {
		editor.docs.splice(0);
		const grove = root();
		listener(editor.gate)(grove);
		await vi.waitFor(() => expect(editor.set).toHaveBeenCalledTimes(1));
		listener(editor.external)(document.uri);
		listener(editor.drop)(grove);
		expect(await actions(editor.set.mock.calls[0][1])).toEqual([]);
		expect(editor.set).toHaveBeenCalledTimes(1);
	});
});
