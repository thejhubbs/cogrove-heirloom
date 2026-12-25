// Builds `@CoGrove IDE Extension` into dist/extension.js. Programmatic-name
// imports resolve from the same local map as the compiler.
// esbuild itself resolves from node_modules at that `@Folder - Root`.

const path = require("path");
const fs = require("fs");
const esbuild = require("esbuild");

const watch = process.argv.includes("--watch");
const extensionRoot = __dirname;

function findGroveFolderRoot(startDir) {
	let dir = startDir;
	// The build can be in a copy of a commit with no .git of its own.
	while (!fs.existsSync(path.join(dir, "Subconcepts/Cultivar/Instances"))) {
		const parent = path.dirname(dir);
		if (parent === dir) {
			throw new Error("Cannot find the Cultivar collection above " + startDir);
		}
		dir = parent;
	}
	return dir;
}

const groveFolderRoot = findGroveFolderRoot(extensionRoot);
const pathsFile = path.join(groveFolderRoot, ".cache/tsconfig.paths.json");

// Resolve and load inside the selected copy. Otherwise esbuild also
// reads package.json and tsconfig.json in the working folder above it.
const importMapPlugin = {
	name: "ts-module-import-map",
	setup(build) {
		let paths;
		build.onStart(() => {
			paths = JSON.parse(fs.readFileSync(pathsFile, "utf8")).compilerOptions?.paths ?? {};
		});
		build.onResolve({ filter: /.*/ }, (args) => {
			if (args.kind === "entry-point") {
				return { path: path.relative(groveFolderRoot, args.path), namespace: "grove" };
			}
			const entries = paths[args.path];
			const rel = Array.isArray(entries) ? entries[0] : undefined;
			if (rel === undefined) return null;
			const file = path.resolve(path.dirname(pathsFile), rel);
			return { path: path.relative(groveFolderRoot, file), namespace: "grove" };
		});
		build.onLoad({ filter: /.*/, namespace: "grove" }, (args) => {
			const file = path.join(groveFolderRoot, args.path);
			return { contents: fs.readFileSync(file, "utf8"), loader: "ts", watchFiles: [file, pathsFile] };
		});
	},
};

const options = {
	entryPoints: [
		path.join(extensionRoot, "Subconcepts/CoGrove IDE Extension Startup/CoGrove IDE Extension Startup Ts Script.ts"),
	],
	outfile: path.join(extensionRoot, "dist", "extension.js"),
	bundle: true,
	tsconfig: path.join(groveFolderRoot, "tsconfig.json"),
	define: {
		PYCLI_LAUNCHER: JSON.stringify(fs.readFileSync(path.join(groveFolderRoot, "pycli_launcher.py"), "utf8")),
	},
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
