import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "fs";
import { tmpdir } from "os";
import * as path from "path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { readWorktreeVersion } from "version_control_ts_module";
import { readResults, RESULTS_FOLDER, viewOf } from "quality_gate_ts_module";
import type { GateFinding, GatePayload } from "quality_gate_ts_module";

vi.mock("version_control_ts_module", () => ({ readWorktreeVersion: vi.fn() }));
const version = { commit: "a".repeat(40), artifact_commit: null };
const later = { commit: "b".repeat(40), artifact_commit: "c".repeat(40) };
const temporary: string[] = [];

afterEach(() => {
	for (const folder of temporary.splice(0)) rmSync(folder, { recursive: true, force: true });
});

function finding(check: string, { gate = "Py Gate" }: { gate?: string } = {}): GateFinding {
	return { gate, check, path: "Shelf/Shelf Py Module.py", message: `${check} found it`, code: "x", content_sha256: null, severity: "error", start_line: 3, end_line: 3 };
}

function run({ tier, started, failing }: { tier: "fast" | "full"; started: string; failing: string[] }): GatePayload {
	const names = tier === "fast" ? ["Py Linter"] : ["Py Linter", "pytest"];
	return {
		...version,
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
			version,
			full: run({ tier: "full", started: "2026-12-14T01:00:00+00:00", failing: ["Py Linter", "pytest"] }),
			fast: run({ tier: "fast", started: "2026-12-14T01:05:00+00:00", failing: [] }),
		});
		expect(view.failed).toBe(1);
		expect(view.findings.map((f) => f.check)).toEqual(["pytest"]);
		expect(view.lastFast).toBe("2026-12-14T01:05:00+00:00");
	});

	it("takes every check from a full run newer than the fast run", () => {
		const view = viewOf({
			version,
			fast: run({ tier: "fast", started: "2026-12-14T01:00:00+00:00", failing: ["Py Linter"] }),
			full: run({ tier: "full", started: "2026-12-14T01:05:00+00:00", failing: [] }),
		});
		expect(view).toMatchObject({ ran: true, ok: true, failed: 0, findings: [] });
	});
});

function keep(grove: string, { payload, at = payload }: { payload: GatePayload; at?: Pick<GatePayload, "commit" | "artifact_commit"> }): void {
	const folder = path.join(grove, RESULTS_FOLDER, at.commit, at.artifact_commit ?? "none");
	mkdirSync(folder, { recursive: true });
	writeFileSync(path.join(folder, `${payload.tier}.json`), JSON.stringify(payload));
}

describe("readResults", () => {
	it("leaves a late full run behind when the shared or private commit moves", async () => {
		const grove = mkdtempSync(path.join(tmpdir(), "quality-gate-"));
		temporary.push(grove);
		const fast = run({ tier: "fast", started: "2026-12-14T01:00:00+00:00", failing: [] });
		const full = run({ tier: "full", started: "2026-12-14T01:01:00+00:00", failing: ["pytest"] });
		vi.mocked(readWorktreeVersion).mockResolvedValue({ commit: version.commit, linked: false, privateCommit: null });
		keep(grove, { payload: fast });
		expect(await readResults(grove)).toEqual({ version, fast });
		const updated = { ...fast, ...later };
		keep(grove, { payload: updated });
		vi.mocked(readWorktreeVersion).mockResolvedValue({ commit: later.commit, linked: false, privateCommit: later.artifact_commit });
		keep(grove, { payload: full });
		const current = await readResults(grove);
		expect(current).toEqual({ version: later, fast: updated });
		expect(viewOf({ ...current, full })).toMatchObject({ version: later, ok: true, ran: true, lastFull: undefined });
		vi.mocked(readWorktreeVersion).mockResolvedValue({ commit: later.commit, linked: false, privateCommit: null });
		expect(await readResults(grove)).toEqual({ version: { ...later, artifact_commit: null } });
	});

	it("ignores unversioned runs and a result placed in another snapshot's folder", async () => {
		const grove = mkdtempSync(path.join(tmpdir(), "quality-gate-"));
		temporary.push(grove);
		vi.mocked(readWorktreeVersion).mockResolvedValue({ commit: later.commit, linked: true, privateCommit: null });
		const snapshots = path.join(grove, ".cache/artifact-snapshot");
		mkdirSync(snapshots, { recursive: true });
		await expect(readResults(grove)).rejects.toThrow();
		const marker = path.join(snapshots, ".commit");
		writeFileSync(marker, "../not-a-version");
		await expect(readResults(grove)).rejects.toThrow();
		writeFileSync(marker, later.artifact_commit + "\n");
		const fast = run({ tier: "fast", started: "2026-12-14T01:00:00+00:00", failing: [] });
		keep(grove, { payload: fast, at: later });
		const old = JSON.stringify({ ...fast, tier: "full", commit: undefined, artifact_commit: undefined });
		writeFileSync(path.join(grove, RESULTS_FOLDER, "full.json"), old);
		writeFileSync(path.join(grove, RESULTS_FOLDER, later.commit, later.artifact_commit, "full.json"), old);
		expect(await readResults(grove)).toEqual({ version: later });
		writeFileSync(marker, "");
		expect(await readResults(grove)).toEqual({ version: { ...later, artifact_commit: null } });
	});
});
