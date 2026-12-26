import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { stdout } from "node:process";

// Resolve only the installation in the folder chosen by the check.
const ts = createRequire(resolve("package.json"))("./node_modules/typescript");
const { SyntaxKind } = ts;

function parse(text, { path = "cell.ts" } = {}) {
	return ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
}

// The parser knows where a literal ends, including a regexp or a template span.
// A list's final comma and a type member's terminator only separate items.
function tokens(node) {
	if (ts.isToken(node)) return [node.getText()];
	if (ts.isJSDoc(node)) return [];
	const children = node.getChildren();
	const last = children.at(-1);
	const trailingComma = node.kind === SyntaxKind.SyntaxList && last?.kind === SyntaxKind.CommaToken
		&& children.at(-2)?.kind !== SyntaxKind.OmittedExpression;
	const terminator = ts.isTypeElement(node)
		&& (last?.kind === SyntaxKind.SemicolonToken || last?.kind === SyntaxKind.CommaToken);
	if (trailingComma || terminator) {
		return children.slice(0, -1).flatMap(tokens);
	}
	return children.flatMap(tokens);
}

function cellValue(text, { type }) {
	const file = parse((type ? "function f(): " : "const x = ") + text);
	if (file.parseDiagnostics.length || file.statements.length !== 1) return;
	const statement = file.statements[0];
	const node = type ? statement.type : statement.declarationList.declarations[0].initializer;
	if (node?.end === file.endOfFileToken.pos) return node;
}

function hasModifier(node, kind) {
	return node.modifiers?.some(modifier => modifier.kind === kind);
}

function optionMembers(type, { types }) {
	if (type && ts.isTypeLiteralNode(type)) return type.members;
	if (!type || !ts.isTypeReferenceNode(type)) return;
	const declaration = types.get(type.typeName.getText());
	if (!declaration || declaration.typeParameters || type.typeArguments) return;
	if (ts.isInterfaceDeclaration(declaration)) return declaration.members;
	if (ts.isTypeLiteralNode(declaration.type)) return declaration.type.members;
}

function readParameters(node, { types, spelling, issue }) {
	const parameters = [];
	for (const param of node.parameters) {
		const { name, type, initializer } = param;
		if (ts.isIdentifier(name)) {
			if (name.text === "this") continue;
			parameters.push({
				name: name.text, positional: true, repeatable: !!param.dotDotDotToken,
				required: !(param.questionToken || param.dotDotDotToken || initializer),
				type: spelling(type), default: spelling(initializer),
			});
			continue;
		}
		if (!ts.isObjectBindingPattern(name) || param !== node.parameters.at(-1)) {
			return issue(param, "Expected a positional subject or a final object of named arguments");
		}
		const members = optionMembers(type, { types });
		if (!members) {
			return issue(param, "Expected an inline options type or a local interface or type alias");
		}
		for (const item of name.elements) {
			const property = item.propertyName ?? item.name;
			if (item.dotDotDotToken || !ts.isIdentifier(property) || !ts.isIdentifier(item.name)) {
				return issue(item, "Expected a named option");
			}
			const member = members.find(m => ts.isPropertySignature(m) && m.name.text === property.text);
			if (!member?.type) return issue(item, "Cannot read the declared type of option `" + property.text + "`");
			parameters.push({
				name: property.text, required: !(member.questionToken || item.initializer),
				type: spelling(member.type), default: spelling(item.initializer),
			});
		}
	}
	return parameters;
}

function readModule(path, { cells }) {
	const file = parse(readFileSync(path, "utf8"), { path });
	if (file.parseDiagnostics.length) {
		const issues = file.parseDiagnostics.map(diagnostic => ({
			line: file.getLineAndCharacterOfPosition(diagnostic.start).line + 1,
			message: ts.flattenDiagnosticMessageText(diagnostic.messageText, "\n"),
		}));
		return { issues };
	}
	const types = new Map();
	for (const node of file.statements) {
		if (ts.isInterfaceDeclaration(node) || ts.isTypeAliasDeclaration(node)) types.set(node.name.text, node);
	}

	// Use the source's spelling in messages, even when the wrapper spaces it differently.
	const spellings = new Map();
	function spelling(node) {
		if (!node) return null;
		const key = JSON.stringify(tokens(node));
		if (!spellings.has(key)) spellings.set(key, node.getText());
		return spellings.get(key);
	}

	const issues = [];
	function issue(node, message) {
		const line = file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1;
		issues.push({ line, message });
	}

	const signatures = new Map();
	function signature(node, { entry }) {
		const key = entry.join(".");
		if (signatures.has(key)) {
			// A wrapper entry holds just one call. Never let a later overload replace it.
			if (signatures.get(key)) issue(node, "Multiple signatures for `" + key + "` cannot share one entry");
			signatures.set(key, null);
			return;
		}
		const parameters = readParameters(node, { types, spelling, issue });
		if (!parameters) return;
		const returns = node.type?.kind === SyntaxKind.VoidKeyword ? null : spelling(node.type);
		signatures.set(key, { entry, parameters, returns });
	}

	const exported = [];
	for (const node of file.statements) {
		if (ts.isExportDeclaration(node) || ts.isExportAssignment(node) || ts.isNamespaceExportDeclaration(node)
			|| hasModifier(node, SyntaxKind.DefaultKeyword)) {
			issue(node, "`" + node.getText().split("\n")[0] + "` is not a named declaration export");
			continue;
		}
		if (!hasModifier(node, SyntaxKind.ExportKeyword)) continue;
		if (ts.isVariableStatement(node)) {
			for (const declaration of node.declarationList.declarations) {
				const { name, initializer } = declaration;
				if (!ts.isIdentifier(name)) {
					issue(name, "Expected a named declaration export");
					continue;
				}
				exported.push(name.text);
				if (initializer && (ts.isArrowFunction(initializer) || ts.isFunctionExpression(initializer))) {
					signature(initializer, { entry: [name.text] });
				}
			}
			continue;
		}
		if (!node.name || !ts.isIdentifier(node.name) || ts.isImportEqualsDeclaration(node) || ts.isModuleDeclaration(node)) {
			issue(node, "Expected a named declaration export");
			continue;
		}
		const name = node.name.text;
		exported.push(name);
		if (ts.isFunctionDeclaration(node)) signature(node, { entry: [name] });
		const owner = ts.isTypeAliasDeclaration(node) ? node.type : node;
		if (!ts.isClassDeclaration(owner) && !ts.isInterfaceDeclaration(owner) && !ts.isTypeLiteralNode(owner)) continue;
		for (const member of owner.members) {
			if (hasModifier(member, SyntaxKind.PrivateKeyword) || hasModifier(member, SyntaxKind.ProtectedKeyword)) continue;
			if (ts.isConstructorDeclaration(member)) {
				signature(member, { entry: [name, "constructor"] });
			} else if (ts.isMethodDeclaration(member) || ts.isMethodSignature(member)) {
				if (ts.isPrivateIdentifier(member.name) || member.name.text?.startsWith("_")) continue;
				if (!ts.isIdentifier(member.name)) {
					issue(member, "Expected a named method");
					continue;
				}
				signature(member, { entry: [name, member.name.text] });
			}
		}
	}

	const normalized = Object.create(null);
	for (const [kind, text] of cells) {
		const node = cellValue(text, { type: kind === "Type" });
		normalized[text] = node ? spelling(node) : text;
	}
	return { exported, signatures: [...signatures.values()].filter(Boolean), issues, normalized };
}

const modules = JSON.parse(readFileSync(0, "utf8"));
const results = Object.entries(modules).map(([path, cells]) => [path, readModule(path, { cells })]);
stdout.write(JSON.stringify(Object.fromEntries(results)));
