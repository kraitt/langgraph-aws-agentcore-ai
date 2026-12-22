import { dirname } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Only `npm run dev` and `npm run build` read .env, from the root of the repo, and
// with no .env they take the VITE_ values from the environment. Vitest and the
// end-to-end dashboard run in modes of their own, which read no .env file at all.
const root = dirname(import.meta.dirname);

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  envDir: ["development", "production"].includes(mode) ? root : false,
  // The page gets only the settings named here. Cognito's are named in full, so that a
  // secret such as COGNITO_CLIENT_SECRET could never end up in it.
  envPrefix: [
    "VITE_",
    "COGNITO_USER_POOL_ID",
    "COGNITO_CLIENT_ID",
    "COGNITO_ENDPOINT",
  ],
  build: {
    // The packages apart from our own code, which keeps each script under 500 kB.
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: "amplify", test: /node_modules[\\/](@?aws-|@smithy)/ },
            { name: "packages", test: /node_modules/ },
          ],
        },
      },
    },
  },
  server: {
    proxy: { "/api": process.env.BACKEND_URL ?? "http://127.0.0.1:8000" },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["src/setup.ts"],
    coverage: {
      include: ["src/**"],
      exclude: ["src/main.tsx"],
      thresholds: { statements: 80 },
    },
  },
}));
