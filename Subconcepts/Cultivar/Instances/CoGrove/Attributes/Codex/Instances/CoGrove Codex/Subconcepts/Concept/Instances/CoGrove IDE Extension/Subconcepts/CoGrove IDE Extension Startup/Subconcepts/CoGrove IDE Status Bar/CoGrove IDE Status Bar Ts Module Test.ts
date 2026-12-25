import { expect, it, vi } from "vitest";
import { registerStatusBar } from "cogrove_ide_status_bar_ts_module";
import { viewOf } from "quality_gate_ts_module";
import type { GatePayload } from "quality_gate_ts_module";

const item = vi.hoisted(() => ({
	show: vi.fn(), hide: vi.fn(), text: "", tooltip: { value: "" },
}));
vi.mock("vscode", () => ({
	window: { createStatusBarItem: () => item },
	commands: { registerCommand: vi.fn() },
	StatusBarAlignment: { Right: 0 },
	Disposable: { from: vi.fn(() => ({ dispose: vi.fn() })) },
	MarkdownString: class {
		value = "";
		appendMarkdown(text: string) { this.value += text; }
	},
}));

it("names the current version, distinguishes a pending check and leaves the full tier outstanding", () => {
	const bar = registerStatusBar({ label: "Grove", commandPrefix: "test", onRunFull: vi.fn(), onShowLog: vi.fn() });
	const groveFolderRoot = "shelf";
	const version = { commit: "a".repeat(40), artifact_commit: "c".repeat(40) };
	bar.show({ groveFolderRoot, running: ["fast"], view: viewOf({ version }) });
	expect(item.text).toContain("aaaaaaaa · unchecked");
	expect(item.text).toContain("fast");
	expect(item.tooltip.value).toContain(version.artifact_commit);

	const fast: GatePayload = {
		...version, started: "2026-12-20T00:00:00Z", ok: false, tier: "fast",
		checks: [{ gate: "Shelf", check: "Order", tier: "fast", ok: false }], findings: [],
	};
	bar.show({ groveFolderRoot, running: [], view: viewOf({ version, fast }) });
	expect(item.text).toContain("$(error) 1");
	expect(item.text).toContain("aaaaaaaa · fast");
	expect(item.tooltip.value).toContain("Last full run: none yet");

	const full: GatePayload = { ...fast, tier: "full", ok: true, checks: [{ ...fast.checks[0], ok: true }] };
	bar.show({ groveFolderRoot, running: [], view: viewOf({ version, fast, full }) });
	expect(item.text).toContain("$(check)");
	expect(item.text).toContain("aaaaaaaa · full");
	bar.show({ groveFolderRoot, running: [], view: viewOf({ version: { ...version, commit: "b".repeat(40) }, full }) });
	expect(item.text).toContain("bbbbbbbb · unchecked");
	expect(item.text).not.toContain("$(check)");
	bar.show({ groveFolderRoot: undefined, view: undefined, running: [] });
	expect(item.hide).toHaveBeenCalled();
	bar.dispose();
});
