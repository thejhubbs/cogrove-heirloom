// A `@Concept Reference` by character offset — no vscode coupling.
// `@CoGrove IDE Range Adapter` maps these offsets to editor ranges.
export interface ConceptReference {
	stem: string;
	stemStart: number;
	stemEnd: number;
	mdaiHeading: string | null;
	mdaiHeadingPath: string[];
	mdaiHeadingStart: number | null;
	mdaiHeadingEnd: number | null;
	fullStart: number;
	fullEnd: number;
}

const BACKTICK_REGEX = /`@([^`]+)`/g;
// The ` - ` of `@Concept Reference Standard - Format` (space-hyphen-space) only.
// Mirrors `_MDAI_HEADING_SEP_RE` in `@Concept Reference Py Module`. An unspaced hyphen inside a token never
// splits. `String.split` on this regex yields one segment per parent-child
// edge.
const MDAI_HEADING_SEP_REGEX = /\s+-\s+/;

// The characters `@Concept Standard - Naming Convention - Shape` allows.
// Mirrors `_CONCEPT_NAME_SHAPE_RE` in `@Concept Reference Py Module`, so the
// `@CoGrove IDE Extension` and the `@Mdai Linter` agree on what counts as a real `@Concept Reference`.
export const CONCEPT_NAME_SHAPE_REGEX = /^[A-Za-z0-9][A-Za-z0-9 ',]*$/;

// Text with the backticks and `@` of each `@Concept Reference` taken off.
export function unmarkConceptReferences(text: string): string {
	return text.replace(BACKTICK_REGEX, "$1");
}

export function isConceptNameShape(name: string): boolean {
	return CONCEPT_NAME_SHAPE_REGEX.test(name);
}

export function findConceptReferences(text: string): ConceptReference[] {
	const conceptReferences: ConceptReference[] = [];

	for (const match of text.matchAll(BACKTICK_REGEX)) {
		const conceptReference = parseBackticked(match);
		if (!isConceptNameShape(conceptReference.stem)) {
			continue;
		}
		conceptReferences.push(conceptReference);
	}

	return conceptReferences;
}

function parseBackticked(match: RegExpMatchArray): ConceptReference {
	const fullStart = match.index!;
	const contents = match[1];
	const contentsStart = fullStart + 2; // past the opening backtick and at-sign
	const contentsEnd = contentsStart + contents.length;
	const fullEnd = contentsEnd + 1; // the closing backtick

	const sepIndex = contents.search(MDAI_HEADING_SEP_REGEX);
	if (sepIndex > 0) {
		const sepMatch = contents.slice(sepIndex).match(/^\s+-\s+/)!;
		const sepLen = sepMatch[0].length;
		const stem = contents.slice(0, sepIndex);
		const mdaiHeading = contents.slice(sepIndex + sepLen);
		const mdaiHeadingPath = mdaiHeading.split(MDAI_HEADING_SEP_REGEX);
		const stemEnd = contentsStart + sepIndex;
		const mdaiHeadingStart = contentsStart + sepIndex + sepLen;
		return {
			stem,
			stemStart: contentsStart,
			stemEnd,
			mdaiHeading,
			mdaiHeadingPath,
			mdaiHeadingStart,
			mdaiHeadingEnd: contentsEnd,
			fullStart,
			fullEnd,
		};
	}

	return {
		stem: contents,
		stemStart: contentsStart,
		stemEnd: contentsEnd,
		mdaiHeading: null,
		mdaiHeadingPath: [],
		mdaiHeadingStart: null,
		mdaiHeadingEnd: null,
		fullStart,
		fullEnd,
	};
}
