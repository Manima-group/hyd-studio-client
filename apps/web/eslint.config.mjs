import next from "eslint-config-next";

const config = [
  { ignores: [".next/**", "node_modules/**", "playwright-report/**", "test-results/**", "public/sw.js"] },
  ...next,
  {
    rules: {
      // Images are private and served by the API behind the session cookie, so the
      // Next.js image optimizer (which fetches without the user's cookies) cannot be used.
      "@next/next/no-img-element": "off",
    },
  },
];

export default config;
