import { useCallback, useState } from "react";
import { Loader2, RefreshCw, WifiOff } from "lucide-react";
import { useAuth } from "./auth/AuthProvider";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Header } from "./components/Header";
import { Sidebar } from "./components/Sidebar";
import { Activate } from "./pages/Activate";
import { ChangePassword } from "./pages/ChangePassword";
import { Dashboard } from "./pages/Dashboard";
import { ForgotPassword } from "./pages/ForgotPassword";
import { Login } from "./pages/Login";
import { ExecutionReasonsPage } from "./pages/execution/Reasons";
import { BatchesPage, RunDetailPage } from "./pages/execution/RunDetail";
import { TerminalPage } from "./pages/execution/Terminal";
import { BalancesPage, LocationsPage, LotsPage, MovementsPage, TraceabilityPage } from "./pages/inventory/Inventory";
import { ThirdPartiesPage } from "./pages/catalog/ThirdParties";
import { BatchQualityPage, InspectionPage, InspectionsPage, PendingPage } from "./pages/quality/Inspections";
import { PlanPage, PlansPage } from "./pages/quality/Plans";
import { CleaningsPage, NonConformancesPage, RulesPage } from "./pages/quality/Rules";
import { CalendarPage } from "./pages/downtime/Calendar";
import { EventsPage } from "./pages/downtime/Events";
import { OeePage, RatesPage, SnapshotsPage } from "./pages/downtime/Oee";
import { ReasonsPage } from "./pages/downtime/Reasons";
import { BatchPage, Imports as OrderImports } from "./pages/orders/Imports";
import { OrderDetailPage } from "./pages/orders/OrderDetail";
import { NewOrder } from "./pages/orders/OrderForm";
import { Orders } from "./pages/orders/Orders";
import { Conflicts, Queue, Sequences } from "./pages/orders/Planning";
import { Mappings, Profiles } from "./pages/orders/Profiles";
import { Targets } from "./pages/orders/Targets";
import { Categories } from "./pages/catalog/Categories";
import { Imports } from "./pages/catalog/Imports";
import { Items } from "./pages/catalog/Items";
import { Search } from "./pages/catalog/Search";
import { Units } from "./pages/catalog/Units";
import { Associations } from "./pages/assets/Associations";
import { Configuration } from "./pages/assets/Configuration";
import { Devices } from "./pages/assets/Devices";
import { Diagnostics } from "./pages/assets/Diagnostics";
import { EdgeSync } from "./pages/assets/EdgeSync";
import { EquipmentPage } from "./pages/assets/Equipment";
import { EquipmentTypes } from "./pages/assets/EquipmentTypes";
import { Nodes } from "./pages/assets/Nodes";
import { Signals } from "./pages/assets/Signals";
import { Compare } from "./pages/recipes/Compare";
import { EligibleVersions } from "./pages/recipes/Eligible";
import { RecipeTypes } from "./pages/recipes/RecipeTypes";
import { Recipes } from "./pages/recipes/Recipes";
import { VersionPage } from "./pages/recipes/Version";
import { MasterList } from "./pages/organization/MasterList";
import { OrgTree } from "./pages/organization/OrgTree";
import type { EntityKey } from "./pages/organization/entities";
import { OrgContextProvider } from "./org/OrgContext";
import { Placeholder } from "./pages/Placeholder";
import { Profile } from "./pages/Profile";
import { Assignments } from "./pages/security/Assignments";
import { Audit } from "./pages/security/Audit";
import { Roles } from "./pages/security/Roles";
import { Sessions } from "./pages/security/Sessions";
import { Users } from "./pages/security/Users";
import { ResetPassword } from "./pages/ResetPassword";
import { IntegrationsPage } from "./pages/integrations/Integrations";
import { BoardsPage } from "./pages/reporting/Boards";
import { NotificationsPage } from "./pages/reporting/Notifications";
import { OperationsPage } from "./pages/reporting/Operations";
import { ReportsPage } from "./pages/reporting/Reports";
import { KnownIssuesPage, PilotPage, PilotRunPage } from "./pages/release/Pilot";
import { ReleaseVersionPage } from "./pages/release/Version";
import { Settings } from "./pages/Settings";
import { SystemStatus } from "./pages/SystemStatus";
import { HelpProvider } from "./help/HelpProvider";
import { publicRoutes, useRoute, type Route } from "./router";

const titles: Record<Route, string> = {
  "/": "Resumen", "/produccion": "Producción", "/ordenes": "Órdenes", "/ordenes/nueva": "Nueva orden",
  "/materiales": "Materiales", "/calidad": "Calidad", "/personal": "Personal", "/configuracion": "Configuración",
  "/sistema": "Estado del sistema",
  "/cambiar-clave": "Cambiar contraseña", "/login": "Iniciar sesión", "/recuperar": "Recuperar contraseña",
  "/restablecer": "Crear contraseña nueva",
  "/maestros/organizacion": "Organización", "/maestros/organizacion/empresas": "Empresas",
  "/maestros/organizacion/sedes": "Sedes", "/maestros/organizacion/plantas": "Plantas",
  "/maestros/organizacion/areas": "Áreas", "/maestros/organizacion/lineas": "Líneas de producción",
  "/maestros/organizacion/turnos": "Turnos",
  "/perfil": "Mi perfil", "/activar": "Activar cuenta", "/seguridad/usuarios": "Usuarios", "/seguridad/roles": "Roles y permisos",
  "/seguridad/asignaciones": "Asignaciones", "/seguridad/sesiones": "Sesiones", "/seguridad/auditoria": "Auditoría",
  "/catalogos/unidades": "Unidades y conversor", "/catalogos/categorias-materiales": "Categorías de materiales",
  "/catalogos/categorias-productos": "Categorías de productos", "/catalogos/materiales": "Materiales (catálogo)",
  "/catalogos/productos": "Productos", "/catalogos/importaciones": "Importaciones", "/catalogos/busqueda": "Búsqueda en catálogos",
  "/recursos/equipos": "Equipos", "/recursos/tipos": "Tipos de equipo", "/recursos/nodos": "Nodos edge",
  "/recursos/dispositivos": "Dispositivos lógicos", "/recursos/senales": "Señales lógicas", "/recursos/asociaciones": "Asociaciones",
  "/recursos/configuracion": "Configuración de planta", "/recursos/diagnostico": "Diagnóstico de configuración", "/recursos/sincronizacion": "Sincronización edge",
  "/recetas": "Recetas", "/recetas/tipos": "Tipos de receta", "/recetas/version": "Versión de receta", "/recetas/comparar": "Comparar versiones",
  "/recetas/elegibles": "Versiones elegibles",
  "/ordenes/detalle": "Orden", "/ordenes/cola": "Cola por línea", "/ordenes/conflictos": "Conflictos de planeación",
  "/ordenes/importaciones": "Importación de órdenes", "/ordenes/importaciones/lote": "Lote de importación",
  "/ordenes/perfiles": "Perfiles de importación", "/ordenes/equivalencias": "Equivalencias de códigos", "/ordenes/secuencias": "Secuencias de numeración", "/ordenes/destinos": "Destinos de ejecución",
  "/produccion/ejecucion": "Ejecución", "/produccion/lotes": "Lotes", "/produccion/causas": "Causas de producción",
  "/materiales/movimientos": "Movimientos de inventario", "/materiales/ubicaciones": "Ubicaciones", "/materiales/lotes": "Lotes de inventario",
  "/materiales/trazabilidad": "Trazabilidad", "/catalogos/terceros": "Terceros",
  "/calidad/inspecciones": "Inspecciones", "/calidad/inspeccion": "Inspección", "/calidad/lote": "Calidad del lote",
  "/calidad/planes": "Planes de calidad", "/calidad/plan": "Plan de calidad", "/calidad/no-conformidades": "No conformidades",
  "/calidad/secuencias": "Reglas de secuencia", "/calidad/limpiezas": "Limpiezas de línea",
  "/paros": "Paros", "/paros/causas": "Causas de paro", "/paros/calendario": "Calendario productivo",
  "/oee": "OEE", "/oee/snapshots": "Snapshots OEE", "/oee/velocidades": "Velocidades ideales",
  "/integraciones": "Integraciones",
  "/tableros": "Tableros", "/reportes": "Reportes", "/operacion": "Operación del sistema", "/notificaciones": "Notificaciones",
  "/version": "Versión y diagnóstico", "/piloto": "Piloto", "/piloto/ronda": "Ronda de piloto", "/piloto/problemas": "Problemas conocidos",
};

const masters: Partial<Record<Route, EntityKey>> = {
  "/maestros/organizacion/empresas": "companies", "/maestros/organizacion/sedes": "sites",
  "/maestros/organizacion/plantas": "plants", "/maestros/organizacion/areas": "areas",
  "/maestros/organizacion/lineas": "lines", "/maestros/organizacion/turnos": "shifts",
};

function Page({ route, params }: { route: Route; params: URLSearchParams }) {
  if (route === "/") return <Dashboard />;
  if (route === "/maestros/organizacion") return <OrgTree params={params} />;
  const entity = masters[route];
  if (entity) return <MasterList key={entity} entity={entity} params={params} />;
  if (route === "/produccion") return <TerminalPage params={params} />;
  if (route === "/produccion/ejecucion") return <RunDetailPage key={params.get("id") ?? ""} params={params} />;
  if (route === "/produccion/lotes") return <BatchesPage params={params} />;
  if (route === "/produccion/causas") return <ExecutionReasonsPage params={params} />;
  if (route === "/materiales") return <BalancesPage params={params} />;
  if (route === "/materiales/movimientos") return <MovementsPage params={params} />;
  if (route === "/materiales/ubicaciones") return <LocationsPage params={params} />;
  if (route === "/materiales/lotes") return <LotsPage params={params} />;
  if (route === "/materiales/trazabilidad") return <TraceabilityPage key={(params.get("lote") ?? "") + (params.get("lote_producido") ?? "")} params={params} />;
  if (route === "/catalogos/terceros") return <ThirdPartiesPage params={params} />;
  if (route === "/calidad") return <PendingPage params={params} />;
  if (route === "/calidad/inspecciones") return <InspectionsPage params={params} />;
  if (route === "/calidad/inspeccion") return <InspectionPage key={params.get("id") ?? ""} params={params} />;
  if (route === "/calidad/lote") return <BatchQualityPage key={params.get("id") ?? ""} params={params} />;
  if (route === "/calidad/planes") return <PlansPage params={params} />;
  if (route === "/calidad/plan") return <PlanPage key={params.get("id") ?? ""} params={params} />;
  if (route === "/calidad/no-conformidades") return <NonConformancesPage params={params} />;
  if (route === "/calidad/secuencias") return <RulesPage params={params} />;
  if (route === "/calidad/limpiezas") return <CleaningsPage params={params} />;
  if (route === "/paros") return <EventsPage params={params} />;
  if (route === "/paros/causas") return <ReasonsPage params={params} />;
  if (route === "/paros/calendario") return <CalendarPage params={params} />;
  if (route === "/oee") return <OeePage params={params} />;
  if (route === "/oee/snapshots") return <SnapshotsPage params={params} />;
  if (route === "/oee/velocidades") return <RatesPage params={params} />;
  if (route === "/integraciones") return <IntegrationsPage params={params} />;
  if (route === "/tableros") return <BoardsPage params={params} />;
  if (route === "/reportes") return <ReportsPage params={params} />;
  if (route === "/operacion") return <OperationsPage />;
  if (route === "/notificaciones") return <NotificationsPage />;
  if (route === "/version") return <ReleaseVersionPage />;
  if (route === "/piloto") return <PilotPage />;
  if (route === "/piloto/ronda") return <PilotRunPage key={params.get("id") ?? ""} params={params} />;
  if (route === "/piloto/problemas") return <KnownIssuesPage />;
  if (route === "/ordenes") return <Orders params={params} />;
  if (route === "/ordenes/nueva") return <NewOrder params={params} />;
  if (route === "/ordenes/detalle") return <OrderDetailPage key={params.get("id") ?? ""} params={params} />;
  if (route === "/ordenes/cola") return <Queue params={params} />;
  if (route === "/ordenes/conflictos") return <Conflicts params={params} />;
  if (route === "/ordenes/secuencias") return <Sequences params={params} />;
  if (route === "/ordenes/destinos") return <Targets params={params} />;
  if (route === "/ordenes/importaciones") return <OrderImports params={params} />;
  if (route === "/ordenes/importaciones/lote") return <BatchPage key={params.get("id") ?? ""} params={params} />;
  if (route === "/ordenes/perfiles") return <Profiles params={params} />;
  if (route === "/ordenes/equivalencias") return <Mappings params={params} />;
  if (route === "/configuracion") return <Settings />;
  if (route === "/cambiar-clave") return <ChangePassword />;
  if (route === "/sistema") return <SystemStatus />;
  if (route === "/perfil") return <Profile params={params} />;
  if (route === "/seguridad/usuarios") return <Users params={params} />;
  if (route === "/seguridad/roles") return <Roles params={params} />;
  if (route === "/seguridad/asignaciones") return <Assignments params={params} />;
  if (route === "/seguridad/sesiones") return <Sessions params={params} />;
  if (route === "/seguridad/auditoria") return <Audit params={params} />;
  if (route === "/catalogos/unidades") return <Units params={params} />;
  if (route === "/catalogos/categorias-materiales") return <Categories key="material" kind="material" params={params} />;
  if (route === "/catalogos/categorias-productos") return <Categories key="product" kind="product" params={params} />;
  if (route === "/catalogos/materiales") return <Items key="material" kind="material" params={params} />;
  if (route === "/catalogos/productos") return <Items key="product" kind="product" params={params} />;
  if (route === "/catalogos/importaciones") return <Imports params={params} />;
  if (route === "/catalogos/busqueda") return <Search params={params} />;
  if (route === "/recursos/equipos") return <EquipmentPage params={params} />;
  if (route === "/recursos/tipos") return <EquipmentTypes params={params} />;
  if (route === "/recursos/nodos") return <Nodes params={params} />;
  if (route === "/recursos/dispositivos") return <Devices params={params} />;
  if (route === "/recursos/senales") return <Signals params={params} />;
  if (route === "/recursos/asociaciones") return <Associations params={params} />;
  if (route === "/recursos/configuracion") return <Configuration params={params} />;
  if (route === "/recursos/diagnostico") return <Diagnostics params={params} />;
  if (route === "/recursos/sincronizacion") return <EdgeSync params={params} />;
  if (route === "/recetas") return <Recipes params={params} />;
  if (route === "/recetas/tipos") return <RecipeTypes params={params} />;
  if (route === "/recetas/version") return <VersionPage params={params} />;
  if (route === "/recetas/comparar") return <Compare params={params} />;
  if (route === "/recetas/elegibles") return <EligibleVersions params={params} />;
  return <Placeholder title={titles[route]} />;
}

function Splash() {
  return (
    <div className="grid min-h-screen place-items-center bg-canvas" role="status">
      <div className="flex flex-col items-center gap-4 text-muted">
        <img src="/brand/indugestor-mark.svg" alt="" className="h-14 w-14 dark:hidden" />
        <img src="/brand/indugestor-mark-inverse.svg" alt="" className="hidden h-14 w-14 dark:block" />
        <Loader2 className="animate-spin" aria-hidden="true" />
        <span className="sr-only">Cargando InduGestor</span>
      </div>
    </div>
  );
}

function Offline({ retry }: { retry: () => void }) {
  return (
    <div className="grid min-h-screen place-items-center bg-canvas px-6 text-center" role="alert">
      <div className="max-w-sm">
        <WifiOff size={36} className="mx-auto text-warning" aria-hidden="true" />
        <h1 className="mt-4 text-xl font-bold text-heading">Sin conexión con el servidor</h1>
        <p className="mt-2 text-sm text-muted">No pudimos comunicarnos con InduGestor. Revisa la red o que el servidor esté en marcha.</p>
        <button onClick={retry} className="mt-6 inline-flex min-h-11 items-center gap-2 rounded-xl bg-accent px-4 text-sm font-semibold text-on-accent hover:bg-accent-hover"><RefreshCw size={17} aria-hidden="true" />Reintentar</button>
      </div>
    </div>
  );
}

export function App() {
  const { route, params } = useRoute();
  const { status, user, refresh } = useAuth();
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  document.title = `${titles[route]} · InduGestor MES`;

  if (status === "loading") return <Splash />;
  if (status === "offline") return <Offline retry={() => void refresh()} />;

  if (status === "anonymous") {
    const access: Route = publicRoutes.includes(route) ? route : "/login";
    return (
      <HelpProvider route={access}>
        {access === "/recuperar" ? <ForgotPassword /> : access === "/restablecer" ? <ResetPassword params={params} /> : access === "/activar" ? <Activate params={params} /> : <Login />}
      </HelpProvider>
    );
  }

  // Autenticado: las pantallas de acceso llevan al inicio; si debe cambiar la contraseña, solo ve esa pantalla.
  const current: Route = user?.must_change_password ? "/cambiar-clave" : route === "/login" || route === "/recuperar" || route === "/restablecer" || route === "/activar" ? "/" : route;

  return (
    <OrgContextProvider>
      <HelpProvider route={current}>
        <div className="min-h-screen bg-canvas">
          <a href="#main" className="sr-only z-50 rounded-lg bg-accent px-4 py-2 font-semibold text-on-accent focus:not-sr-only focus:fixed focus:left-3 focus:top-3">Saltar al contenido</a>
          <Sidebar open={open} close={close} route={current} />
          <div className="lg:pl-72">
            <Header menuOpen={open} openMenu={() => setOpen(true)} />
            <main id="main" tabIndex={-1} className="px-4 py-5 focus:outline-none sm:p-8">
              <div className="mx-auto max-w-[120rem]">
                <ErrorBoundary resetKey={current}>
                  <Page route={current} params={params} />
                </ErrorBoundary>
              </div>
            </main>
          </div>
        </div>
      </HelpProvider>
    </OrgContextProvider>
  );
}
