/// <reference types="vitest/config" />
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig(({ mode }) => {
  // El archivo .env vive en la raíz del repositorio, junto a backend/ e infra/.
  const env = loadEnv(mode, "..", "");
  // Destino del proxy de desarrollo: Django local, o el servicio "backend" en Docker Compose.
  const target = env.API_PROXY_TARGET || "http://localhost:8000";

  return {
    plugins: [react(), tailwindcss()],
    envDir: "..",
    // Pre-empaqueta las dependencias al arrancar: evita que en la primera carga Vite
    // las reoptimice a mitad de camino y la página quede sin estilos o con módulos viejos.
    optimizeDeps: {
      include: ["react", "react-dom", "react-dom/client", "react/jsx-runtime", "lucide-react"],
    },
    test: {
      environment: "jsdom",
      include: ["src/**/*.test.{ts,tsx}"],
      restoreMocks: true,
    },
    server: {
      port: 5173,
      strictPort: true,
      // En desarrollo, /api se reenvía a Django para evitar problemas de CORS y cookies.
      proxy: {
        "/api": { target },
        // Administración de Django (Jazzmin) y sus archivos estáticos.
        "/admin": { target },
        "/static": { target },
      },
    },
  };
});
