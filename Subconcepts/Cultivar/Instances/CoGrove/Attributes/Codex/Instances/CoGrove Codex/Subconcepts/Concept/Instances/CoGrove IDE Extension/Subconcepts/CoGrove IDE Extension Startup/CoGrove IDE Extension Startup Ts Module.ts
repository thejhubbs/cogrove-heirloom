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

	// The root of the file in view, or else of the first folder of the window that is a `@Grove`.
	const activeRoot = async (): Promise<GroveRoot | undefined> => {
		const document = vscode.window.activeTextEditor?.document;
		const root = document === undefined ? undefined : await roots.rootFor(document);
		if (root !== undefined) {
			return root;
		}
		for (const folder of vscode.workspace.workspaceFolders ?? []) {
			const folderRoot = await roots.rootForFolder(folder.uri.fsPath);
			if (folderRoot !== undefined) {
				return folderRoot;
			}
		}
		return undefined;
	};
	const runFull = async (): Promise<void> => {
		const root = await activeRoot();
		if (root === undefined) {
			void vscode.window.showInformationMessage("No `@Grove` holds the file in view or a folder of this window.");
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
	const showActiveRoot = async (): Promise<void> => {
		shown = await activeRoot();
		statusBar.show({
			groveFolderRoot: shown?.discovery.groveFolderRoot,
			view: shown === undefined ? undefined : viewOf(shown.results),
			running: shown?.running ?? false,
		});
	};
	context.subscriptions.push(
		vscode.commands.registerCommand(RUN_QUALITY_GATE_COMMAND, () => void runFull()),
		vscode.window.onDidChangeActiveTextEditor(() => void showActiveRoot()),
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
