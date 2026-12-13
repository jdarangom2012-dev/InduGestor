import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // El archivo .env vive en la raíz del repositorio, junto a backend/ e infra/.
  envDir: "..",
  // Pre-empaqueta las dependencias al arrancar: evita que en la primera carga Vite
  // las reoptimice a mitad de camino y la página quede sin estilos o con módulos viejos.
  optimizeDeps: {
    include: ["react", "react-dom", "react-dom/client", "react/jsx-runtime", "lucide-react"],
  },
  server: {
    port: 5173,
    strictPort: true,
    // En desarrollo, /api se reenvía a Django para evitar problemas de CORS y cookies.
    proxy: {
      "/api": { target: "http://localhost:8000" },
      // Administración de Django (Jazzmin) y sus archivos estáticos.
      "/admin": { target: "http://localhost:8000" },
      "/static": { target: "http://localhost:8000" },
    },
  },
});
