import * as vscode from "vscode";

export interface IdeExtensionLogger {
	log(line: string): void;
}

export function createChannelLogger(channel: vscode.OutputChannel): IdeExtensionLogger {
	return {
		log(line: string): void {
			channel.appendLine(line);
		},
	};
}
