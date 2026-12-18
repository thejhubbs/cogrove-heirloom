import * as vscode from "vscode";
import { MdaiAmbiguousAddressError, collectMdaiHeadingPaths, findMdaiHeadingByPath } from "mdai_heading_ts_module";
import type { MdaiHeadingHit } from "mdai_heading_ts_module";
import type { ConceptReference } from "cogrove_ide_range_adapter_ts_module";
import { ConceptIndex } from "cogrove_ide_index_ts_module";
import { resolveSystemProbeRecordPath } from "cultivar_ts_module";
import type { CultivarDiscovery } from "cultivar_ts_module";

export type ResolveResult =
	| { kind: "unresolved-concept"; conceptReference: ConceptReference }
	| {
			kind: "concept";
			conceptReference: ConceptReference;
			systemProbeRecord: import("system_probe_ts_module").SystemProbeRecord;
			location: vscode.Location;
	  }
	| {
			kind: "mdai-heading";
			conceptReference: ConceptReference;
			systemProbeRecord: import("system_probe_ts_module").SystemProbeRecord;
			location: vscode.Location;
			mdaiHeadingHit: MdaiHeadingHit;
	  }
	| {
			kind: "mdai-heading-not-found";
			conceptReference: ConceptReference;
			systemProbeRecord: import("system_probe_ts_module").SystemProbeRecord;
			location: vscode.Location;
			mdaiHeading: string;
			failedSegment?: number; // which segment in mdaiHeadingPath failed (0-indexed)
	  }
	| {
			kind: "mdai-heading-ambiguous";
			conceptReference: ConceptReference;
			systemProbeRecord: import("system_probe_ts_module").SystemProbeRecord;
			location: vscode.Location;
			mdaiHeading: string;
	  };

export async function resolveConceptReference(
	conceptReference: ConceptReference,
	{ index, discovery }: { index: ConceptIndex; discovery: CultivarDiscovery },
): Promise<ResolveResult> {
	const systemProbeRecord = index.lookup(conceptReference.stem);
	if (systemProbeRecord === undefined) {
		return { kind: "unresolved-concept", conceptReference };
	}
	const absolutePath = resolveSystemProbeRecordPath(systemProbeRecord, { discovery });
	const fileUri = vscode.Uri.file(absolutePath);
	const conceptLocation = new vscode.Location(fileUri, new vscode.Position(0, 0));

	if (conceptReference.mdaiHeading === null || conceptReference.mdaiHeadingPath.length === 0) {
		// Names no `@Mdai Heading`: resolve to the H1 of the `@Concept`
		return { kind: "concept", conceptReference, systemProbeRecord, location: conceptLocation };
	}

	// Path-aware resolution: build tree and walk the path
	const tree = await collectMdaiHeadingPaths(absolutePath);
	if (tree.length === 0) {
		return {
			kind: "mdai-heading-not-found",
			conceptReference,
			systemProbeRecord,
			location: conceptLocation,
			mdaiHeading: conceptReference.mdaiHeading,
		};
	}

	let pathHit: ReturnType<typeof findMdaiHeadingByPath>;
	try {
		pathHit = findMdaiHeadingByPath(tree, { pathSegments: conceptReference.mdaiHeadingPath });
	} catch (error) {
		if (!(error instanceof MdaiAmbiguousAddressError)) {
			throw error;
		}
		return {
			kind: "mdai-heading-ambiguous",
			conceptReference,
			systemProbeRecord,
			location: conceptLocation,
			mdaiHeading: conceptReference.mdaiHeading,
		};
	}
	if (pathHit === undefined || pathHit.line === -1) {
		return {
			kind: "mdai-heading-not-found",
			conceptReference,
			systemProbeRecord,
			location: conceptLocation,
			mdaiHeading: conceptReference.mdaiHeading,
			failedSegment: pathHit?.failedSegment,
		};
	}

	return {
		kind: "mdai-heading",
		conceptReference,
		systemProbeRecord,
		location: new vscode.Location(fileUri, new vscode.Position(pathHit.line, 0)),
		mdaiHeadingHit: {
			line: pathHit.line,
			mdaiHeading: pathHit.mdaiHeading,
		},
	};
}
