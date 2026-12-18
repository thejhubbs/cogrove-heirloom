const BOM = "\uFEFF";

// Python `str.splitlines`, so the index of each `@Mdai Heading` matches its source span.

export function prepareText(text: string): string {
	let prepared = text;
	if (prepared.startsWith(BOM)) {
		prepared = prepared.slice(BOM.length);
	}
	return prepared.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

function splitPrepared(prepared: string): string[] {
	if (prepared === "") {
		return [];
	}
	const lines = prepared.split("\n");
	if (prepared.endsWith("\n")) {
		lines.pop();
	}
	return lines;
}

export function splitLines(text: string): string[] {
	return splitPrepared(prepareText(text));
}

export function isBlank(line: string): boolean {
	return line.trim() === "";
}
