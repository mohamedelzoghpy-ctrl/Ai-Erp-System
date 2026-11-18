/**
 * ESLint (flat config) — بوابة جودة الفرونت (تدقيق 2026-11-18).
 * القواعد الأثمن فعليًا هنا: react-hooks (deps صحيحة + قواعد الـ hooks) و
 * no-unused-vars عبر typescript-eslint (الـ tsconfig strict يغطي noUnusedLocals
 * لكنه لا يشمل المتغيرات غير المستخدمة داخل الدوال المصدَّرة).
 * no-explicit-any معطل مؤقتًا: ~125 any موجودة (تركّز في Accounting/Eta/CRM) —
 * تُقلَّص تدريجيًا ثم تُفعَّل القاعدة.
 */
import js from "@eslint/js";
import tseslint from "typescript-eslint";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";

export default tseslint.config(
  { ignores: ["dist/", "node_modules/", "coverage/"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["**/*.ts", "**/*.tsx"],
    languageOptions: {
      globals: { ...globals.browser },
    },
    plugins: { "react-hooks": reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      // قواعد react-hooks v7 الجديدة الصارمة — تكشف أنماطًا تحتاج إعادة هيكلة
      // (state داخل effect للجلب، init-once refs، Date.now في render…) —
      // تحذيرات الآن كأهداف refactor، تُرقَّى إلى errors تدريجيًا.
      "react-hooks/purity": "warn",
      "react-hooks/set-state-in-effect": "warn",
      "react-hooks/immutability": "warn",
      "react-hooks/refs": "warn",
      "react-hooks/static-components": "warn",
      "@typescript-eslint/no-explicit-any": "off",
      "@typescript-eslint/no-unused-vars": ["warn", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
      "no-console": "warn",
    },
  },
);
