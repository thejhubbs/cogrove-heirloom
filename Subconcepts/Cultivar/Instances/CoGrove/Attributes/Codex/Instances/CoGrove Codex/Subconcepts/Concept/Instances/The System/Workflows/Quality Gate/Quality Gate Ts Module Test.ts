import { mkdirSync, mkdtempSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { readResults, RESULTS_FOLDER, viewOf } from "quality_gate_ts_module";
import type { GateFinding, GatePayload } from "quality_gate_ts_module";

function finding(check: string, { gate = "Py Gate" }: { gate?: string } = {}): GateFinding {
	return { gate, check, path: "Shelf/Shelf Py Module.py", message: `${check} found it`, code: "x", severity: "error", start_line: 3, end_line: 3 };
}

function run({ tier, started, failing }: { tier: "fast" | "full"; started: string; failing: string[] }): GatePayload {
	const names = tier === "fast" ? ["Py Linter"] : ["Py Linter", "pytest"];
	return {
		ok: failing.length === 0,
		tier,
		started,
		checks: names.map((check) => ({ gate: "Py Gate", check, tier: check === "pytest" ? "full" : "fast", ok: !failing.includes(check) })),
		findings: failing.map((check) => finding(check)),
	};
}

describe("viewOf", () => {
	it("gives nothing ran where no run is kept", () => {
		expect(viewOf({})).toEqual({ ran: false, ok: true, failed: 0, findings: [], lastFast: undefined, lastFull: undefined });
	});

	it("takes a fast check from a fast run newer than the full run", () => {
		const view = viewOf({
			full: run({ tier: "full", started: "2026-12-14T01:00:00+00:00", failing: ["Py Linter", "pytest"] }),
			fast: run({ tier: "fast", started: "2026-12-14T01:05:00+00:00", failing: [] }),
		});
		expect(view.failed).toBe(1);
		expect(view.findings.map((f) => f.check)).toEqual(["pytest"]);
		expect(view.lastFast).toBe("2026-12-14T01:05:00+00:00");
	});

	it("takes every check from a full run newer than the fast run", () => {
		const view = viewOf({
			fast: run({ tier: "fast", started: "2026-12-14T01:00:00+00:00", failing: ["Py Linter"] }),
			full: run({ tier: "full", started: "2026-12-14T01:05:00+00:00", failing: [] }),
		});
		expect(view).toMatchObject({ ran: true, ok: true, failed: 0, findings: [] });
	});
});

describe("readResults", () => {
	it("reads the run kept for each tier, and passes over a tier with none", async () => {
		const grove = mkdtempSync(path.join(tmpdir(), "quality-gate-"));
		mkdirSync(path.join(grove, RESULTS_FOLDER), { recursive: true });
		const fast = run({ tier: "fast", started: "2026-12-14T01:00:00+00:00", failing: [] });
		writeFileSync(path.join(grove, RESULTS_FOLDER, "fast.json"), JSON.stringify(fast));
		expect(await readResults(grove)).toEqual({ fast });
	});
});
