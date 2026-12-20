import eslint from "@eslint/js";
import tseslint from "typescript-eslint";

// A callback can be declared some distance from the call that sets its signature.
// Follow references to this binding, since another scope can use the same name.
function passedAsCallback(declaration, { sourceCode }) {
	const binding = sourceCode.getDeclaredVariables(declaration).find(
		(variable) => variable.identifiers.includes(declaration.id),
	);
	return binding?.references.some(({ identifier }) => {
		const parent = identifier.parent;
		return (parent.type === "CallExpression" || parent.type === "NewExpression")
			&& parent.arguments.includes(identifier);
	});
}

const namedArguments = {
	meta: {
		type: "problem",
		schema: [],
		messages: {
			positional: "Named Arguments: keep only the subject positional and pass the rest in one destructured object.",
		},
	},
	create(context) {
		function check(node) {
			const params = node.params.filter((param) => param.name !== "this");
			if (params.length < 2) return;
			const second = params[1];
			if (params.length === 2 && (second.type === "ObjectPattern" || second.left?.type === "ObjectPattern")) return;

			const declaration = node.type === "FunctionDeclaration" ? node : node.parent;
			if (declaration.type === "MethodDefinition") {
				const owner = declaration.parent.parent;
				if (declaration.override || (declaration.kind === "method" && owner.implements?.length)) return;
			} else if (passedAsCallback(declaration, context)) {
				return;
			}
			context.report({ node, messageId: "positional" });
		}

		return {
			FunctionDeclaration: check,
			"MethodDefinition > FunctionExpression": check,
			"VariableDeclarator > ArrowFunctionExpression": check,
			"VariableDeclarator > FunctionExpression": check,
		};
	},
};

export default tseslint.config(
	eslint.configs.recommended,
	...tseslint.configs.recommended,
	{
		ignores: ["**/node_modules/**", "**/*.js", "**/dist/**", "**/out/**"],
	},
	{
		files: ["Subconcepts/Cultivar/Instances/**/*.ts"],
		plugins: { cogrove: { rules: { "named-arguments": namedArguments } } },
		rules: {
			"@typescript-eslint/no-unused-vars": [
				"error",
				{
					argsIgnorePattern: "^_",
					varsIgnorePattern: "^_",
				},
			],
			"cogrove/named-arguments": "error",
		},
	},
	{
		files: ["Subconcepts/Cultivar/Instances/**/* Test.ts"],
		rules: {
			"@typescript-eslint/no-explicit-any": "off",
		},
	},
);
