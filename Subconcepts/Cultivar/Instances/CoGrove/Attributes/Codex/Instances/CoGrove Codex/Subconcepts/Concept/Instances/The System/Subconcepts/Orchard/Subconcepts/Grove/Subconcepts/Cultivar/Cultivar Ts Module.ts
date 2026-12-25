import * as fs from "fs";
import * as path from "path";
import type { SystemProbeRecord } from "system_probe_ts_module";

const CULTIVAR_INSTANCES_REL = "Subconcepts/Cultivar/Instances";

export interface CultivarDiscovery {
	groveFolderRoot: string;
	instancesRelative: string;
	cultivarRoots: Map<string, string>;
}

// Each layout is meaningful only at the root of its own worktree.
async function instancesIn(root: string): Promise<string | undefined> {
	for (const relative of [CULTIVAR_INSTANCES_REL, "Cultivar/Instances"]) {
		if (await dirExists(path.join(root, relative))) {
			return relative;
		}
	}
	return undefined;
}

// A linked worktree has a .git file and the primary has a .git directory.
// Neither a missing collection nor a different repository lets us walk past it.
export async function findGroveFolderRoot(filePath: string): Promise<string | undefined> {
	let dir = path.dirname(path.resolve(filePath));
	if (!(await dirExists(dir))) {
		return undefined;
	}
	for (;;) {
		try {
			await fs.promises.lstat(path.join(dir, ".git"));
			return (await instancesIn(dir)) === undefined ? undefined : dir;
		} catch (error) {
			if ((error as NodeJS.ErrnoException).code !== "ENOENT") {
				return undefined;
			}
		}
		const parent = path.dirname(dir);
		// A folder left behind when a Work Grove is removed has lost its
		// .git file. The primary around .worktrees must never claim it.
		if (parent === dir || path.basename(parent) === ".worktrees") {
			return undefined;
		}
		dir = parent;
	}
}

export async function discoverCultivar(root: string): Promise<CultivarDiscovery | undefined> {
	// Everything downstream joins onto `groveFolderRoot` and also runs with it
	// as the working directory, so a relative root would resolve twice.
	const groveFolderRoot = path.resolve(root);
	if (!fs.existsSync(path.join(groveFolderRoot, ".git"))) {
		return undefined;
	}
	const instancesRelative = await instancesIn(groveFolderRoot);
	if (instancesRelative === undefined) {
		return undefined;
	}
	const cultivarRoots = await collectPeerCultivars(path.join(groveFolderRoot, instancesRelative));
	if (cultivarRoots.size === 0) {
		return undefined;
	}
	return { groveFolderRoot, instancesRelative, cultivarRoots };
}

async function collectPeerCultivars(cultivarsRoot: string): Promise<Map<string, string>> {
	const map = new Map<string, string>();
	let entries: fs.Dirent[];
	try {
		entries = await fs.promises.readdir(cultivarsRoot, { withFileTypes: true });
	} catch {
		return map;
	}
	for (const entry of entries) {
		if (!entry.isDirectory() || entry.name.startsWith(".")) {
			continue;
		}
		const cultivarName = entry.name;
		const cultivarRoot = path.join(cultivarsRoot, cultivarName);
		if (await dirExists(cultivarRoot)) {
			map.set(cultivarName, cultivarRoot);
		}
	}
	return map;
}

// A `@Work Grove` nested inside a `@Grove - Primary` `@Folder` sits outside its
// `Subconcepts/Cultivar/Instances/` tree, so exactly one root claims any path.
export function isInCultivarTree(
	filePath: string,
	{ groveFolderRoot, instancesRelative = CULTIVAR_INSTANCES_REL }: { groveFolderRoot: string; instancesRelative?: string },
): boolean {
	const rel = path.relative(groveFolderRoot, filePath);
	return rel.startsWith(path.normalize(instancesRelative) + path.sep);
}

export function resolveSystemProbeRecordPath(
	systemProbeRecord: Pick<SystemProbeRecord, "path">,
	{ discovery }: { discovery: CultivarDiscovery },
): string {
	return path.join(discovery.groveFolderRoot, systemProbeRecord.path);
}

async function dirExists(p: string): Promise<boolean> {
	try {
		const stat = await fs.promises.stat(p);
		return stat.isDirectory();
	} catch {
		return false;
	}
}
