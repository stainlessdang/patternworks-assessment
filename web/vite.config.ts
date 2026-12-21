import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const env = (globalThis as unknown as { process: { env: Record<string, string | undefined> } }).process.env;

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": env.API_URL ?? "http://127.0.0.1:8000" } },
  test: { include: ["src/**/*.test.ts"] },
} as never);
