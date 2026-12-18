import * as vscode from "vscode";
import type { GateView } from "quality_gate_ts_module";

export interface StatusBar extends vscode.Disposable {
	show(state: { groveFolderRoot: string | undefined; view: GateView | undefined; running: boolean }): void;
}

export function registerStatusBar({
	label,
	commandPrefix,
	onRunFull,
	onShowLog,
}: {
	label: string;
	commandPrefix: string;
	onRunFull: () => void;
	onShowLog: () => void;
}): StatusBar {
	const commandSlug = `${commandPrefix}.statusBarClick`;
	const item = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
	item.command = commandSlug;
	item.text = label;

	const runFull = "$(play) Run the full Quality Gate";
	const showLog = "$(output) Show the log";
	const clickCommand = vscode.commands.registerCommand(commandSlug, async () => {
		const picked = await vscode.window.showQuickPick([runFull, showLog], { placeHolder: label });
		if (picked === runFull) {
			onRunFull();
		} else if (picked === showLog) {
			onShowLog();
		}
	});
	const disposable = vscode.Disposable.from(item, clickCommand);

	return {
		show: ({ groveFolderRoot, view, running }) => {
			// The item stands only in a window whose file in view sits in a `@Grove`.
			if (groveFolderRoot === undefined) {
				item.hide();
				return;
			}
			const { text, tooltip } = render({ label, groveFolderRoot, view, running });
			item.text = text;
			item.tooltip = tooltip;
			item.show();
		},
		dispose: () => disposable.dispose(),
	};
}

function render({
	label,
	groveFolderRoot,
	view,
	running,
}: {
	label: string;
	groveFolderRoot: string;
	view: GateView | undefined;
	running: boolean;
}): { text: string; tooltip: vscode.MarkdownString } {
	const tooltip = new vscode.MarkdownString();
	tooltip.isTrusted = false;
	tooltip.supportHtml = false;
	tooltip.appendMarkdown(`**${label}** — \`${groveFolderRoot}\`\n\n`);
	tooltip.appendMarkdown(`Last fast run: ${shown(view?.lastFast)}\n\n`);
	tooltip.appendMarkdown(`Last full run: ${shown(view?.lastFull)}\n\n`);
	tooltip.appendMarkdown("Click to run the full `@Quality Gate`, or to show the log.");

	if (running) {
		return { text: `$(sync~spin) ${label}`, tooltip };
	}
	if (view === undefined || !view.ran) {
		return { text: `$(circle-outline) ${label}`, tooltip };
	}
	if (view.ok) {
		return { text: `$(check) ${label}`, tooltip };
	}
	return { text: `$(error) ${label} ${view.failed}`, tooltip };
}

function shown(started: string | undefined): string {
	return started === undefined ? "none yet" : new Date(started).toLocaleString();
}
