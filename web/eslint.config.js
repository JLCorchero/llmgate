import js from "@eslint/js";
import jsxA11yX from "eslint-plugin-jsx-a11y-x";
import reactHooks from "eslint-plugin-react-hooks";
import tseslint from "typescript-eslint";

export default tseslint.config(
  { ignores: ["dist", "src/contract.ts"] },
  js.configs.recommended,
  ...tseslint.configs.strict,
  reactHooks.configs.flat.recommended,
  {
    files: ["src/**/*.tsx"],
    plugins: { "jsx-a11y-x": jsxA11yX },
    rules: {
      ...jsxA11yX.configs.strict.rules,
      // Una región con desplazamiento y nombre propio debe poder recibir el foco para moverla con teclado;
      // un panel de pestañas también, según el patrón de pestañas de WAI-ARIA (APG).
      "jsx-a11y-x/no-noninteractive-tabindex": ["error", { roles: ["region", "tabpanel"] }],
    },
  },
);
