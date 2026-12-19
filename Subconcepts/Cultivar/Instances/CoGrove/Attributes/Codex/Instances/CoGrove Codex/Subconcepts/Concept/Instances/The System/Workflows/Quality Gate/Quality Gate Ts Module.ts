import { readFile } from "fs/promises";
import * as path from "path";
import { invokePyScript } from "pycli_invoke_ts_module";

export type GateTier = "fast" | "full";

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
}

export interface GateCheck {
	gate: string;
	check: string;
	tier: GateTier;
	ok: boolean;
}

export interface GatePayload {
	ok: boolean;
	tier: GateTier;
	started: string;
	checks: GateCheck[];
	findings: GateFinding[];
}

export interface GateResults {
	fast?: GatePayload;
	full?: GatePayload;
}

export interface GateView {
	ran: boolean;
	ok: boolean;
	failed: number;
	findings: GateFinding[];
	lastFast?: string;
	lastFull?: string;
}

// Where `@Quality Gate Py Module Wrapper - run` keeps each run over the whole `@Cultivar - Ecosystem`.
export const RESULTS_FOLDER = ".cache/quality-gate";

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
		return await invokePyScript<GatePayload>("quality_gate_py_script", {
			groveFolderRoot,
			args: ["--tier", tier],
			pythonCommand,
			onStderrLine,
			payloadExitCodes: [0, 1],
		});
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

export async function readResults(groveFolderRoot: string): Promise<GateResults> {
	const results: GateResults = {};
	for (const tier of TIERS) {
		try {
			const text = await readFile(path.join(groveFolderRoot, RESULTS_FOLDER, `${tier}.json`), "utf8");
			results[tier] = JSON.parse(text) as GatePayload;
		} catch {
			// No run of this tier is kept yet.
		}
	}
	return results;
}

// Each check is read from the newest run that ran it, so a fast run replaces the fast
// checks of an older full run, and a check only the full tier runs stays until the next full run.
export function viewOf(results: GateResults): GateView {
	const runs = TIERS.map((tier) => results[tier])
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
		ran: runs.length > 0,
		ok: failed === 0,
		failed,
		findings,
		lastFast: results.fast?.started,
		lastFull: results.full?.started,
	};
}
