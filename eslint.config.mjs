import eslint from "@eslint/js";
import tseslint from "typescript-eslint";

// `@Function Standard - Named Arguments`: a `@Function` keeps only its
// subject positional and takes the rest in one destructured object. Inline
// callbacks are never selected, and a method of a class with an `implements`
// clause follows its interface; in both, the caller sets the signature.
const namedFunction =
	":matches(FunctionDeclaration, MethodDefinition > FunctionExpression, VariableDeclarator > ArrowFunctionExpression, VariableDeclarator > FunctionExpression)" +
	":not(ClassDeclaration[implements.length>0] > ClassBody > MethodDefinition[kind='method'] > FunctionExpression)";
const namedArgumentsMessage =
	"Named Arguments: keep only the subject positional and pass the rest in one destructured object.";

export default tseslint.config(
	eslint.configs.recommended,
	...tseslint.configs.recommended,
	{
		ignores: ["**/node_modules/**", "**/*.js", "**/dist/**", "**/out/**"],
	},
	{
		files: ["Subconcepts/Cultivar/Instances/**/*.ts"],
		rules: {
			"@typescript-eslint/no-unused-vars": [
				"error",
				{
					argsIgnorePattern: "^_",
					varsIgnorePattern: "^_",
				},
			],
			"no-restricted-syntax": [
				"error",
				{ selector: `${namedFunction}[params.length>2]`, message: namedArgumentsMessage },
				{
					selector: `${namedFunction}[params.length=2]:not([params.1.type='ObjectPattern']):not([params.1.left.type='ObjectPattern'])`,
					message: namedArgumentsMessage,
				},
			],
		},
	},
	{
		files: ["Subconcepts/Cultivar/Instances/**/* Test.ts"],
		rules: {
			"@typescript-eslint/no-explicit-any": "off",
		},
	},
);
