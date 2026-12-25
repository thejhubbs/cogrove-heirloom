import * as cp from "child_process";

// The build includes the launcher itself. Each call starts in the chosen
// worktree and lets that launcher read its committed entry.
declare const PYCLI_LAUNCHER: string;

export interface InvokeErrorEnvelope {
	error: string;
}

export class InvokeError extends Error {
	constructor(message: string) {
		super(message);
		this.name = "InvokeError";
	}
}

export async function invokePyScript<T>(
	pyScript: string,
	{
		groveFolderRoot,
		args = [],
		pythonCommand = "python",
		onStderrLine,
		payloadExitCodes = [0],
	}: {
		groveFolderRoot: string;
		args?: string[];
		pythonCommand?: string;
		onStderrLine?: (line: string) => void;
		payloadExitCodes?: number[];
	},
): Promise<T> {
	const { stdout, code, stderr } = await spawnCollect({
		command: pythonCommand,
		args: ["-I", "-c", PYCLI_LAUNCHER, pyScript, ...args],
		cwd: groveFolderRoot,
		onStderrLine,
	});

	if (code !== 0 && stdout.trim() === "" && stderr.trim() !== "") {
		throw new InvokeError(`${pyScript} failed (exit ${code}): ${truncate(stderr.trim(), { max: 400 })}`);
	}

	let parsed: T | InvokeErrorEnvelope;
	try {
		parsed = JSON.parse(stdout);
	} catch (e) {
		throw new InvokeError(
			`${pyScript} stdout was not valid JSON (exit ${code}): ${(e as Error).message}. stderr: ${truncate(stderr, { max: 400 })}`,
		);
	}

	if (isErrorEnvelope(parsed)) {
		throw new InvokeError(`${pyScript} refused: ${parsed.error}`);
	}

	if (code === null || !payloadExitCodes.includes(code)) {
		throw new InvokeError(
			`${pyScript} exited ${code} with valid JSON but no error envelope; treating as failure.`,
		);
	}

	return parsed;
}

// Key presence alone is not enough — a payload may legitimately carry a
// top-level `error` field (e.g. `null`); only a string marks a refusal.
function isErrorEnvelope(value: unknown): value is InvokeErrorEnvelope {
	return (
		typeof value === "object" &&
		value !== null &&
		typeof (value as { error?: unknown }).error === "string"
	);
}

interface SpawnResult {
	stdout: string;
	stderr: string;
	code: number | null;
}

function spawnCollect({
	command,
	args,
	cwd,
	onStderrLine,
}: {
	command: string;
	args: string[];
	cwd: string;
	onStderrLine?: (line: string) => void;
}): Promise<SpawnResult> {
	return new Promise((resolve, reject) => {
		const proc = cp.spawn(command, args, { cwd });
		const stdoutChunks: Buffer[] = [];
		const stderrChunks: Buffer[] = [];
		// A line can arrive split across chunks, so the unfinished end waits for the next one.
		let unfinished = "";

		proc.stdout.on("data", (chunk: Buffer) => stdoutChunks.push(chunk));
		proc.stderr.on("data", (chunk: Buffer) => {
			stderrChunks.push(chunk);
			if (onStderrLine === undefined) {
				return;
			}
			const lines = (unfinished + chunk.toString("utf8")).split(/\r?\n/);
			unfinished = lines.pop() ?? "";
			lines.forEach((line) => onStderrLine(line));
		});
		proc.on("error", (err) =>
			reject(new InvokeError(`Failed to spawn '${command}': ${err.message}`)),
		);
		proc.on("close", (code) => {
			if (onStderrLine !== undefined && unfinished !== "") {
				onStderrLine(unfinished);
			}
			resolve({
				stdout: Buffer.concat(stdoutChunks).toString("utf8"),
				stderr: Buffer.concat(stderrChunks).toString("utf8"),
				code,
			});
		});
	});
}

function truncate(s: string, { max }: { max: number }): string {
	return s.length <= max ? s : s.slice(0, max) + "…";
}
