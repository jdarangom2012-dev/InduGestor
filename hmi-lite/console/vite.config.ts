/// <reference types="vitest/config" />
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// La consola la sirve el propio HMI Lite; en desarrollo, /api y /health van al servicio local.
export default defineConfig(({ mode }) => {
  const target = loadEnv(mode, ".", "HMI_").HMI_PROXY_TARGET || "http://127.0.0.1:8765";
  return {
    plugins: [react(), tailwindcss()],
    test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"], restoreMocks: true },
    server: {
      port: 5174,
      strictPort: true,
      proxy: { "/api": target, "/health": target, "/ready": target, "/metrics": target },
    },
    build: { outDir: "dist", emptyOutDir: true },
  };
});
