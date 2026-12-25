// Rules that catch bugs, not style. Run from the repository root (scripts/check.sh does).
// Findings that were in the code before these rules are recorded in eslint-suppressions.json:
// they do not fail the check, but a new one in the same file does.
import reactHooks from 'eslint-plugin-react-hooks';
import tseslint from 'typescript-eslint';

export default tseslint.config(
  { ignores: ['**/node_modules/**', '**/dist/**', '**/.next/**', 'web/public/**'] },
  {
    files: ['web/src/**/*.{ts,tsx}'],
    extends: [tseslint.configs.recommended],
    // The site's code carries `eslint-disable @next/next/no-img-element` comments; the rule has to exist for them, and is not used.
    plugins: { 'react-hooks': reactHooks, '@next/next': { rules: { 'no-img-element': { create: () => ({}) } } } },
    linterOptions: { reportUnusedDisableDirectives: 'off' },
    languageOptions: { parserOptions: { projectService: true, tsconfigRootDir: process.cwd() } },
    rules: {
      eqeqeq: ['error', 'always', { null: 'ignore' }],
      // A promise nobody waits for hides its failure: the screen looks fine and nothing was saved.
      '@typescript-eslint/no-floating-promises': 'error',
      '@typescript-eslint/no-misused-promises': ['error', { checksVoidReturn: { attributes: false } }],
      '@typescript-eslint/await-thenable': 'error',
      '@typescript-eslint/switch-exhaustiveness-check': ['error', { considerDefaultExhaustiveForUnions: true }],
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_', varsIgnorePattern: '^_' }],
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'error',
    },
  },
);
