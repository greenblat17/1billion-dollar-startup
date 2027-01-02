import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "tests",
  testMatch: "**/*.spec.ts",
  use: {
    baseURL: "http://127.0.0.1:43939",
    viewport: { width: 390, height: 844 },
  },
  webServer: {
    command:
      "pnpm exec vite preview --host 127.0.0.1 --port 43939 --strictPort",
    url: "http://127.0.0.1:43939",
  },
});
