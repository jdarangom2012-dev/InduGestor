import { useCallback, useState } from "react";
import { Header } from "./components/Header";
import { Sidebar } from "./components/Sidebar";
import { Dashboard } from "./pages/Dashboard";
import { NewOrder } from "./pages/NewOrder";
import { Placeholder } from "./pages/Placeholder";
import { Settings } from "./pages/Settings";
import { useRoute, type Route } from "./router";

const titles: Record<Route, string> = {
  "/": "Resumen", "/produccion": "Producción", "/ordenes": "Órdenes", "/ordenes/nueva": "Nueva orden",
  "/materiales": "Materiales", "/calidad": "Calidad", "/personal": "Personal", "/configuracion": "Configuración",
};

function Page({ route }: { route: Route }) {
  if (route === "/") return <Dashboard />;
  if (route === "/ordenes/nueva") return <NewOrder />;
  if (route === "/configuracion") return <Settings />;
  return <Placeholder title={titles[route]} />;
}

export function App() {
  const route = useRoute();
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  document.title = `${titles[route]} · InduGestor MES`;

  return (
    <div className="min-h-screen bg-canvas">
      <a href="#main" className="sr-only z-50 rounded-lg bg-accent px-4 py-2 font-semibold text-on-accent focus:not-sr-only focus:fixed focus:left-3 focus:top-3">Saltar al contenido</a>
      <Sidebar open={open} close={close} route={route} />
      <div className="lg:pl-72">
        <Header menuOpen={open} openMenu={() => setOpen(true)} />
        <main id="main" tabIndex={-1} className="px-4 py-5 focus:outline-none sm:p-8">
          <div className="mx-auto max-w-[120rem]">
            <Page route={route} />
          </div>
        </main>
      </div>
    </div>
  );
}
