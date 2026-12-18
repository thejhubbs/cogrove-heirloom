import * as fs from "fs";
import * as path from "path";
import type { SystemProbeRecord } from "system_probe_ts_module";

const CULTIVAR_INSTANCES_REL = "Subconcepts/Cultivar/Instances";

export interface CultivarDiscovery {
	groveFolderRoot: string;
	instancesRelative: string;
	cultivarRoots: Map<string, string>;
}

// One installed extension can serve two different versions. Only a Grove with
// its own entry file can use the older path. Otherwise the Subconcepts folder
// of every new Grove would look like the root of an older one.
async function instancesIn(root: string): Promise<string | undefined> {
	if (await dirExists(path.join(root, CULTIVAR_INSTANCES_REL))) {
		return CULTIVAR_INSTANCES_REL;
	}
	const earlier = "Cultivar/Instances";
	if (await dirExists(path.join(root, earlier)) && fs.existsSync(path.join(root, "py_entry.py"))) {
		return earlier;
	}
	return undefined;
}

// The nearest wins, so a file in a `@Work Grove` nested at `.worktrees/<name>/`
// finds that `@Work Grove`, never the `@Grove - Primary` `@Folder` around it.
export async function findGroveFolderRoot(filePath: string): Promise<string | undefined> {
	let dir = path.dirname(path.resolve(filePath));
	// A file whose folder is gone, such as one in a removed `@Work Grove`, would
	// otherwise walk up into the `@Grove` `@Folder` that held it.
	if (!(await dirExists(dir))) {
		return undefined;
	}
	for (;;) {
		if (await instancesIn(dir) !== undefined) {
			return dir;
		}
		const parent = path.dirname(dir);
		if (parent === dir) {
			return undefined;
		}
		dir = parent;
	}
}

export async function discoverCultivar(root: string): Promise<CultivarDiscovery | undefined> {
	// Everything downstream joins onto `groveFolderRoot` and also runs with it
	// as the working directory, so a relative root would resolve twice.
	const groveFolderRoot = path.resolve(root);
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
