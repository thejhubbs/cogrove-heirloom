import * as vscode from "vscode";
import { registerCompletion } from "cogrove_ide_completion_ts_module";
import { registerDiagnostics } from "cogrove_ide_diagnostics_ts_module";
import { registerFolding } from "cogrove_ide_folding_ts_module";
import { RootKeeper } from "cogrove_ide_grove_root_ts_module";
import { registerHover } from "cogrove_ide_hover_ts_module";
import { registerIndentation } from "cogrove_ide_indentation_ts_module";
import { createChannelLogger } from "cogrove_ide_logger_ts_module";
import { registerNavigation } from "cogrove_ide_navigation_ts_module";
import { registerStatusBar } from "cogrove_ide_status_bar_ts_module";
import { registerSymbols } from "cogrove_ide_symbols_ts_module";
import { viewOf } from "quality_gate_ts_module";
import type { GroveRoot } from "cogrove_ide_grove_root_ts_module";

// The display name in package.json.
const CHANNEL_NAME = "CoGrove IDE";
const STATUS_BAR_LABEL = "CoGrove";
// The name in package.json.
const STATUS_BAR_COMMAND_PREFIX = "cogrove-ide";
// The command package.json contributes as `CoGrove: Run Quality Gate`.
const RUN_QUALITY_GATE_COMMAND = "cogrove-ide.runQualityGate";

export async function activate(context: vscode.ExtensionContext): Promise<void> {
	const channel = vscode.window.createOutputChannel(CHANNEL_NAME);
	context.subscriptions.push(channel);
	const logger = createChannelLogger(channel);

	// Read only the open file, so they need no root.
	context.subscriptions.push(registerSymbols(), registerFolding(), registerIndentation());

	const roots = new RootKeeper(logger);
	context.subscriptions.push(roots);

	// Only a window with no active document can choose a folder on its own.
	const activeRoot = async (document: vscode.TextDocument | undefined): Promise<GroveRoot | undefined> => {
		if (document !== undefined) {
			return roots.rootFor(document);
		}
		for (const folder of vscode.workspace.workspaceFolders ?? []) {
			if (folder.uri.scheme !== "file") {
				continue;
			}
			const root = await roots.rootForFolder(folder.uri.fsPath);
			if (root !== undefined) {
				return root;
			}
		}
		return undefined;
	};
	const runFull = async (): Promise<void> => {
		const document = vscode.window.activeTextEditor?.document;
		const root = await showActiveRoot(document);
		if (root === undefined) {
			const reason = document === undefined
				? "No folder in this window belongs to a Grove."
				: "No Grove found for the active document. Check that its worktree contains Subconcepts/Cultivar/Instances.";
			void vscode.window.showInformationMessage(`Cannot run Quality Gate. ${reason}`);
			return;
		}
		channel.show(true);
		root.runGate("full");
	};

	const statusBar = registerStatusBar({
		label: STATUS_BAR_LABEL,
		commandPrefix: STATUS_BAR_COMMAND_PREFIX,
		onRunFull: () => void runFull(),
		onShowLog: () => channel.show(true),
	});
	context.subscriptions.push(statusBar);
	let shown: GroveRoot | undefined;
	// A folder can disappear or return without a tab change. A request
	// refreshes the verdict for the same root it is about to check.
	const showActiveRoot = async (document = vscode.window.activeTextEditor?.document): Promise<GroveRoot | undefined> => {
		const root = await activeRoot(document);
		if (document !== vscode.window.activeTextEditor?.document) {
			return root;
		}
		shown = root;
		statusBar.show({
			groveFolderRoot: shown?.discovery.groveFolderRoot,
			view: shown === undefined ? undefined : viewOf(shown.results),
			running: shown?.running ?? [],
		});
		return root;
	};
	context.subscriptions.push(
		vscode.commands.registerCommand(RUN_QUALITY_GATE_COMMAND, runFull),
		vscode.window.onDidChangeActiveTextEditor(() => void showActiveRoot()),
		vscode.workspace.onDidChangeWorkspaceFolders(() => void showActiveRoot()),
		roots.onDidDrop(() => void showActiveRoot()),
		roots.onDidGate((root) => {
			if (root === shown) {
				void showActiveRoot();
			}
		}),
	);

	context.subscriptions.push(
		...registerNavigation(roots),
		registerHover(roots),
		registerCompletion(roots),
		registerDiagnostics(roots),
	);
	await showActiveRoot();
	logger.log("[activate] each file reads the index and the `@Quality Gate` of the nearest `@Cultivar - Ecosystem`.");
}
