import { invokePyScript } from "pycli_invoke_ts_module";

export interface SystemProbeRecord {
	cultivar: string;
	path: string;
	facet: string | null;
	facet_chain: string[] | null;
	concept: string | null;
	concept_chain: string[] | null;
	concept_kind: string | null;
	parent_concept: string | null;
	mdai_file_title: string | null;
	definition: string | null;
	structural_error: string | null;
}

export interface ProbeFilters {
	facet: string[] | null;
	concept_kind: string[] | null;
	parent_concept: string | null;
	name_glob: string | null;
	cultivar: string[] | null;
	filetype?: string[] | null;
}

export interface ProbePayload {
	scanned_count: number;
	filtered_count: number;
	filters: ProbeFilters;
	system_probe_records: SystemProbeRecord[];
}

export interface ProbeErrorEnvelope {
	error: string;
}

// Runs a probe over the whole `@Cultivar - Ecosystem` — the default of
// `@System Probe Py Script` (no anchor, no `--cultivar` filter, every
// `@Cultivar` walked). The spawn/parse/envelope mechanics belong to
// `@Pycli Invoke`; `runProbe` pins the `@Py Script` and keeps the `ProbeError`
// surface.
export async function runProbe(
	groveFolderRoot: string,
	{ pythonCommand = "python", onDisk = false, refreshTsPaths = false }: {
		pythonCommand?: string; onDisk?: boolean; refreshTsPaths?: boolean;
	} = {},
): Promise<ProbePayload> {
	try {
		return await invokePyScript<ProbePayload>("system_probe_py_script", {
			groveFolderRoot,
			args: [...(onDisk ? ["--on-disk"] : []), ...(refreshTsPaths ? ["--refresh-ts-paths"] : [])],
			pythonCommand,
		});
	} catch (err) {
		throw new ProbeError(err instanceof Error ? err.message : String(err));
	}
}

export class ProbeError extends Error {
	constructor(message: string) {
		super(message);
		this.name = "ProbeError";
	}
}
