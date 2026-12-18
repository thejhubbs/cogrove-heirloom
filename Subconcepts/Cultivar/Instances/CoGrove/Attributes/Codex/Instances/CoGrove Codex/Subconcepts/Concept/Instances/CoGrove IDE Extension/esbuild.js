// Builds `@CoGrove IDE Extension` into dist/extension.js. Programmatic-name
// imports (`mdai_heading_ts_module`, ...) resolve through tsconfig.paths.json at
// the `@Grove` `@Folder - Root`; regenerate it with `@Sync Probe Caches`.
// esbuild itself resolves from node_modules at that `@Folder - Root`.

const path = require("path");
const fs = require("fs");
const esbuild = require("esbuild");

const watch = process.argv.includes("--watch");
const extensionRoot = __dirname;

function findGroveFolderRoot(startDir) {
	let dir = startDir;
	while (!fs.existsSync(path.join(dir, "py_entry.py"))) {
		const parent = path.dirname(dir);
		if (parent === dir) {
			throw new Error("Cannot find the `@Grove` `@Folder - Root` (a folder holding py_entry.py) walking up from: " + startDir);
		}
		dir = parent;
	}
	return dir;
}

const groveFolderRoot = findGroveFolderRoot(extensionRoot);
const pathsFile = path.join(groveFolderRoot, "tsconfig.paths.json");
const paths = JSON.parse(fs.readFileSync(pathsFile, "utf8")).compilerOptions?.paths ?? {};

const importMapPlugin = {
	name: "ts-module-import-map",
	setup(build) {
		build.onResolve({ filter: /^\w+$/ }, (args) => {
			const entries = paths[args.path];
			const rel = Array.isArray(entries) ? entries[0] : undefined;
			return rel === undefined ? null : { path: path.join(groveFolderRoot, rel) };
		});
	},
};

const options = {
	entryPoints: [
		path.join(extensionRoot, "Subconcepts", "CoGrove IDE Extension Startup", "CoGrove IDE Extension Startup Ts Script.ts"),
	],
	outfile: path.join(extensionRoot, "dist", "extension.js"),
	bundle: true,
	sourcemap: true,
	logLevel: "info",
	external: ["vscode"],
	format: "cjs",
	platform: "node",
	target: "node18",
	plugins: [importMapPlugin],
};

(async () => {
	if (watch) {
		await (await esbuild.context(options)).watch();
	} else {
		await esbuild.build(options);
	}
})();
