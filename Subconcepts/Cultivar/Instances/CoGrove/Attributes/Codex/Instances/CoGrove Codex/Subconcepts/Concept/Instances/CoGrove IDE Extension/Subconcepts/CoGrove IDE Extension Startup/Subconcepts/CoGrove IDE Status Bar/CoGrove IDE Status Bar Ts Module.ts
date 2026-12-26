import * as vscode from "vscode";
import type { GateTier, GateView } from "quality_gate_ts_module";

export interface StatusBar extends vscode.Disposable {
	show({ groveFolderRoot, view, running }: {
		groveFolderRoot: string | undefined;
		view: GateView | undefined;
		running: GateTier[];
	}): void;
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
	running: GateTier[];
}): { text: string; tooltip: vscode.MarkdownString } {
	const tooltip = new vscode.MarkdownString();
	tooltip.isTrusted = false;
	tooltip.supportHtml = false;
	tooltip.appendMarkdown(`**${label}** — \`${groveFolderRoot}\`\n\n`);
	const version = view?.version;
	const commit = version?.commit.slice(0, 8);
	const title = commit ? `${label} ${commit}` : label;
	if (version !== undefined) {
		tooltip.appendMarkdown(`Commit \`${version.commit}\`\n\nArtifacts \`${version.artifact_commit ?? "none"}\`\n\n`);
	}
	tooltip.appendMarkdown(`Last fast run: ${shown(view?.lastFast)}\n\n`);
	tooltip.appendMarkdown(`Last full run: ${shown(view?.lastFull)}\n\n`);
	if (running.length) tooltip.appendMarkdown(`In progress in this window: ${running.join(", ")}\n\n`);
	tooltip.appendMarkdown("Click to run the full Quality Gate or show the log.");

	const pending = running.length ? `$(sync~spin) ${running.join("+")}` : "";
	if (!view?.ran) {
		const waiting = version === undefined ? "version unavailable" : "unchecked";
		return { text: `$(circle-outline) ${title} · ${waiting} ${pending}`.trimEnd(), tooltip };
	}
	const tiers = view.lastFull === undefined ? "fast" : view.lastFast && view.lastFast > view.lastFull ? "fast + full" : "full";
	const verdict = view.ok ? "$(check)" : `$(error) ${view.failed}`;
	return { text: `${verdict} ${title} · ${tiers} ${pending}`.trimEnd(), tooltip };
}

function shown(started: string | undefined): string {
	return started === undefined ? "none yet" : new Date(started).toLocaleString();
}
