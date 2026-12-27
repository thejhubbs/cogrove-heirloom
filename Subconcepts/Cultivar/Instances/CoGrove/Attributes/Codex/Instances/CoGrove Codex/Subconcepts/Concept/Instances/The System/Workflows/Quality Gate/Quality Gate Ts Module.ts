import { readFile } from "fs/promises";
import * as path from "path";
import { readWorktreeVersion } from "version_control_ts_module";
import { invokePyScript } from "pycli_invoke_ts_module";

export type GateTier = "fast" | "full";

export interface GateVersion {
	commit: string;
	artifact_commit: string | null;
}

export interface GateFinding {
	gate: string;
	check: string;
	path: string;
	message: string;
	code: string;
	severity: "error" | "warning";
	start_line: number | null;
	end_line: number | null;
	marked_by_extension?: boolean;
	content_sha256: string | null;
}

export interface GateCheck {
	gate: string;
	check: string;
	tier: GateTier;
	ok: boolean;
}

export interface GatePayload extends GateVersion {
	ok: boolean;
	tier: GateTier;
	started: string;
	checks: GateCheck[];
	findings: GateFinding[];
}

export interface GateResults {
	version?: GateVersion;
	fast?: GatePayload;
	full?: GatePayload;
}

export interface GateView {
	version?: GateVersion;
	ran: boolean;
	ok: boolean;
	failed: number;
	findings: GateFinding[];
	lastFast?: string;
	lastFull?: string;
}

// Where `@Quality Gate Py Module Wrapper - run` keeps each run over the whole `@Cultivar - Ecosystem`.
export const RESULTS_FOLDER = ".cache/quality-gate";

const COMMIT = /^(?:[0-9a-f]{40}|[0-9a-f]{64})$/;
const TIERS: GateTier[] = ["fast", "full"];

// The spawn/parse/envelope mechanics belong to `@Pycli Invoke`; a red run exits 1
// with its payload, which is a verdict and not a failure to run.
export async function runQualityGate(
	groveFolderRoot: string,
	{
		tier,
		onStderrLine,
		pythonCommand = "python",
	}: { tier: GateTier; onStderrLine?: (line: string) => void; pythonCommand?: string },
): Promise<GatePayload> {
	try {
		const run = await invokePyScript<GatePayload>("quality_gate_py_script", {
			groveFolderRoot,
			args: ["--tier", tier],
			pythonCommand,
			onStderrLine,
			payloadExitCodes: [0, 1],
		});
		if (!current(run, { tier, version: run })) throw new Error("The Quality Gate returned no versioned verdict");
		return run;
	} catch (err) {
		throw new QualityGateError(err instanceof Error ? err.message : String(err));
	}
}

export class QualityGateError extends Error {
	constructor(message: string) {
		super(message);
		this.name = "QualityGateError";
	}
}

function validVersion(version: GateVersion | undefined): version is GateVersion {
	return version !== undefined && version !== null
		&& typeof version.commit === "string" && COMMIT.test(version.commit)
		&& (version.artifact_commit === null || (typeof version.artifact_commit === "string" && COMMIT.test(version.artifact_commit)));
}

function current(run: GatePayload | undefined, { version, tier }: { version?: GateVersion; tier: GateTier }): run is GatePayload {
	return validVersion(version) && validVersion(run) && run.tier === tier
		&& run.commit === version.commit && run.artifact_commit === version.artifact_commit
		&& typeof run.started === "string" && typeof run.ok === "boolean"
		&& Array.isArray(run.checks) && Array.isArray(run.findings);
}

async function versionIn(groveFolderRoot: string): Promise<GateVersion> {
	const { commit, linked, privateCommit } = await readWorktreeVersion(groveFolderRoot, { history: "artifacts" });
	const artifact = linked
		? (await readFile(path.join(groveFolderRoot, ".cache/artifact-snapshot/.commit"), "utf8")).trim() || null
		: privateCommit;
	if (artifact !== null && !COMMIT.test(artifact)) throw new QualityGateError("Cannot read the `@Artifact` snapshot id");
	return { commit, artifact_commit: artifact };
}

export async function readResults(groveFolderRoot: string): Promise<GateResults> {
	const version = await versionIn(groveFolderRoot);
	const folder = path.join(groveFolderRoot, RESULTS_FOLDER, version.commit, version.artifact_commit ?? "none");
	const results: GateResults = { version };
	for (const tier of TIERS) {
		try {
			const run = JSON.parse(await readFile(path.join(folder, `${tier}.json`), "utf8"));
			if (current(run, { version, tier })) results[tier] = run;
		} catch (error) {
			if ((error as NodeJS.ErrnoException).code !== "ENOENT" && !(error instanceof SyntaxError)) throw error;
		}
	}
	return results;
}

// Each check is read from the newest run that ran it, so a fast run replaces the fast
// checks of an older full run, and a check only the full tier runs stays until the next full run.
export function viewOf(results: GateResults): GateView {
	const { version } = results;
	const fast = current(results.fast, { version, tier: "fast" }) ? results.fast : undefined;
	const full = current(results.full, { version, tier: "full" }) ? results.full : undefined;
	const runs = [fast, full]
		.filter((run): run is GatePayload => run !== undefined)
		.sort((a, b) => a.started.localeCompare(b.started));
	const newest = new Map<string, { run: GatePayload; check: GateCheck }>();
	for (const run of runs) {
		for (const check of run.checks) {
			newest.set(`${check.gate}\u0000${check.check}`, { run, check });
		}
	}
	let failed = 0;
	const findings: GateFinding[] = [];
	for (const { run, check } of newest.values()) {
		if (!check.ok) {
			failed += 1;
		}
		findings.push(...run.findings.filter((finding) => finding.gate === check.gate && finding.check === check.check));
	}
	return {
		version,
		ran: runs.length > 0,
		ok: failed === 0,
		failed,
		findings,
		lastFast: fast?.started,
		lastFull: full?.started,
	};
}
