# Sprint 01: entrega de Claude (13 de diciembre de 2026)

Pendiente de revisión arquitectónica (Codex) y aceptación del orquestador (Juan). Rama `claude/project-thread-767gwq`.

## 1. Resultado

Maestros organizacionales **Empresa › Sede › Planta › Área › Línea de producción** y **Turnos** por planta, de punta a punta (PostgreSQL, API v1, React), agrupados en el menú como **Maestros › Organización**. Todo respeta la jerarquía y el alcance organizacional del usuario: nadie ve ni modifica registros de una empresa o planta que no tiene asignada. Incluye selector global de empresa y planta, vista jerárquica navegable con teclado, borrado lógico con motivo, histórico de auditoría por registro y una prueba E2E en navegador real.

No se tocaron el logo aprobado, el login ni el identificador entero de usuario.

## 2. Historias y criterios completados

| Historia o criterio | Cómo se cumple |
| --- | --- |
| Administrador corporativo crea empresas y sedes sin mezclar información | Alcance por `OrganizationAccess`; fuera de alcance → 404; pruebas `test_aislamiento_de_listados`, `test_objetos_de_otra_empresa_no_existen_para_el_usuario` y E2E. |
| Administrador de planta configura plantas, áreas, líneas y turnos | Grupo **Administrador de planta** (`manage_plant`) limitado a su planta y descendientes; pruebas de permisos positivos y negativos. |
| El usuario selecciona solo plantas a las que tiene acceso | `GET/PUT /me/context/` ofrece solo organizaciones activas del alcance; selector en la barra lateral; el cambio queda auditado y recarga las consultas. |
| El auditor identifica la organización responsable | `AuditEvent` guarda `entity_type`, `entity_id`, `company_id`, `plant_id`, actor, resultado y `correlation_id`; histórico visible en cada detalle. |
| Códigos únicos por ámbito sin distinguir mayúsculas | Índices únicos `Lower(code)` en PostgreSQL + validación de API con mensaje por campo. |
| Sin borrado físico con datos relacionados | `DELETE` → 409 `has_dependents`; se desactiva con motivo (5–500 caracteres). |
| Planta inactiva no admite configuración nueva | Crear, editar o activar bajo un nivel superior inactivo → 400/409 `inactive_parent`. |
| Sin ciclos entre áreas | Recorrido de ancestros con bloqueo de la planta (`select_for_update`) + CHECK de no ser su propio padre + FK compuesta (mismo plant). |
| Líneas con capacidad nominal y unidad | `Decimal(14,4)` > 0 (CHECK) y unidad obligatoria si hay capacidad. |
| Turnos que cruzan medianoche, con descansos y vigencias, sin solapes | Ventanas en reloj circular de 24 h; `crosses_midnight` calculado; descansos dentro del turno y sin solaparse; solape por planta y vigencia → 400 en creación/edición y 409 `shift_overlap` en activación. |
| Zona horaria por planta, heredada de la sede solo como valor inicial | Campo propio por planta; se propone el de la sede (y país/zona de la empresa para la sede). Almacenamiento en UTC. |

## 3. Archivos modificados

**Backend**

- `apps/organization/` (nuevo): `models.py`, `scope.py` (alcance y permisos), `rules.py` (ciclos, ventanas de turno, solapes, descansos), `serializers.py`, `views.py`, `urls.py`, `audit.py`, `admin.py`, `countries.py`, `migrations/0001…0003`, `management/commands/seed_organization_demo.py`.
- `apps/audit/`: acciones `organization.*`, campos de entidad y organización, migración `0002_organization_events`.
- `apps/common/`: `authentication.py` (401 con `WWW-Authenticate: Session`), `pagination.py`, `errors.py` (`Conflict` 409).
- `config/settings.py`, `config/urls.py`, `pyproject.toml` (`tzdata`).
- Pruebas: `tests/conftest.py`, `tests/test_org_*.py` (5 archivos), `tests/test_openapi.py`.

**Frontend**

- Nuevos: `api/organization.ts`, `hooks/useApi.ts`, `org/` (contexto, navegación, tarjeta de planta), `components/{Modal,ConfirmDialog,ContextSelector}.tsx`, `components/data/` (tabla, paginación, errores, estado), `pages/organization/` (lista, formulario, detalle, árbol, configuración por entidad, 17 pruebas).
- Modificados: `App.tsx`, `router.ts` (parámetros en la URL), `api/client.ts` (401 → sesión vencida, cancelación, sin caché HTTP), `auth/AuthProvider.tsx`, `components/{Header,Sidebar}.tsx`, `pages/Dashboard.tsx`, `data/mock.ts` (se quitó la lista ficticia de plantas).
- E2E: `playwright.config.ts`, `e2e/organization.spec.ts`, `@playwright/test` en `package.json`.

**Documentación y CI**: `docs/openapi/openapi-v1.yaml`, `docs/API-AUTH.md`, `docs/INSTALL.md`, `README.md`, este documento, `.github/workflows/ci.yml` (job E2E), `.gitignore`.

## 4. Modelos y migraciones

| Modelo | Clave de unicidad (sin mayúsculas) | Notas |
| --- | --- | --- |
| `Company` | `code` | Razón social, nombre comercial, identificación tributaria, país ISO, zona horaria. |
| `Site` | `company + code` | Dirección, ciudad, país y zona (heredados como valor inicial). |
| `Plant` | `site + code` | Zona horaria local obligatoria. |
| `Area` | `plant + code` | `parent` opcional de la misma planta (FK compuesta), `sort_order`. |
| `ProductionLine` | `plant + code` | `area` de la misma planta (FK compuesta), capacidad `Decimal`. |
| `Shift` / `ShiftBreak` | `plant + code` | Horas locales, vigencia, `crosses_midnight`; CHECK de duración y vigencia. |
| `OrganizationAccess` | `user + company` / `user + plant` | Alcance del usuario (administración de Django, auditado). |
| `UserContext` | `user` | Empresa y planta activas (preferencia de interfaz). |

Campos comunes: `id` UUID público, `created_at`/`updated_at` (UTC), `created_by`/`updated_by`, `is_active`, `deactivated_at/by/reason`. Las FK usan `PROTECT`. Índices por padre y estado.

Migraciones: `organization.0001_initial`, `0002_composite_keys` (FK compuestas diferidas en SQL), `0003_roles` (grupos **Administrador corporativo** y **Administrador de planta**; permisos de consulta a los grupos existentes); `audit.0002_organization_events`. Aplican en base vacía (CI) y sobre la base del Sprint 00 (local).

## 5. Endpoints y OpenAPI

Bajo `/api/v1/`, todos con sesión (401 sin ella) y `X-Request-ID`:

- `companies/`, `sites/`, `plants/`, `areas/`, `lines/`, `shifts/`: lista paginada (`page`, `page_size` ≤ 100, `search`, `ordering` con lista blanca, `is_active`, filtros por padre; `areas` con `root`, `shifts` con `date`), detalle, `POST`, `PUT`, `PATCH`, `DELETE` (solo sin dependientes), `activate/`, `deactivate/` (motivo obligatorio) e `history/`.
- `organization/tree/` (`company`, `plant`, `include_inactive`; consultas constantes), `organization/catalogs/` (países y zonas IANA), `me/context/` (`GET`/`PUT`).

Errores: `{code, message, fields, correlation_id}`; 400 `validation_error` (con `fields`), 401 `not_authenticated`, 403 `permission_denied`, 404 `not_found`, 409 `has_dependents` / `already_active` / `already_inactive` / `inactive_parent` / `shift_overlap`.

`docs/openapi/openapi-v1.yaml` (versión 0.2.0) documenta las 33 rutas nuevas con sus esquemas; valida con `openapi-spec-validator` y `tests/test_openapi.py` falla si una ruta o método del módulo queda sin documentar.

## 6. Pantallas implementadas

- **Maestros › Organización**: Vista jerárquica, Empresas, Sedes, Plantas, Áreas, Líneas de producción y Turnos.
- Listas con búsqueda en servidor, filtro de estado y de padre, ordenamiento por columna, paginación y tamaño de página; todo se conserva en la URL (`buscar`, `estado`, `orden`, `pagina`, `por_pagina`, `sede`, `area`, `fecha`, `ver`, `editar`).
- Formulario lateral con validación en línea, errores del servidor por campo con foco en el primero, valores heredados del padre y editor de descansos.
- Detalle con histórico de auditoría y acciones Editar, Activar, Desactivar (motivo obligatorio) y Eliminar, siempre con confirmación.
- Selector global de empresa y planta en la barra lateral; el encabezado muestra la planta y la hora en su zona horaria; el resumen muestra la estructura y el turno en curso de la planta activa.
- Estados de carga, vacío, error (con `correlation_id`), sin permiso y sin conexión. Responsive, navegable con teclado (árbol con flechas, modales con foco atrapado y Escape).

## 7. Permisos y auditoría

| Rol (grupo) | Puede |
| --- | --- |
| Superusuario | Todo, incluida la creación de empresas. |
| Administrador corporativo | En sus empresas: crear y editar sedes, plantas y toda su estructura; activar y desactivar. |
| Administrador de planta | En su planta: áreas, líneas y turnos; activar y desactivar. Consulta de su sede y empresa. |
| Administrador, Supervisor, Operario, Calidad | Consulta de la estructura dentro de su alcance. |

Se auditan creación, edición (valores anterior y nuevo), activación, desactivación (con motivo), eliminación, cambio de contexto, altas y bajas de acceso e intentos de escritura denegados (403), con actor, fecha, entidad, empresa, planta, resultado y `correlation_id`.

## 8. Pruebas ejecutadas con resultados

| Verificación | Resultado |
| --- | --- |
| Backend `pytest` (PostgreSQL 18) | 162 aprobadas (65 funciones de prueba nuevas del módulo y del contrato, más la regresión del Sprint 00). |
| `ruff check`, `ruff format --check`, `manage.py check`, `makemigrations --check` | Sin hallazgos. |
| Frontend `npm run typecheck`, `npm test` (Vitest), `npm run build` | Sin errores; 41 pruebas aprobadas. |
| E2E Playwright (Chrome, Django + PostgreSQL reales) | Aprobada: Empresa → código duplicado → cambio de contexto → Sede → Planta → Áreas padre e hija → Línea → Turno diurno y nocturno → solape rechazado → vista jerárquica. |
| OpenAPI | Válido (OpenAPI 3.1) y cubierto por prueba. |
| `docker compose ... --profile app config --quiet` | Válido. |
| `scripts/check_secrets.py` | Sin secretos. |

Cubren: unicidad por ámbito, aislamiento entre empresas y jerarquía completa, ciclos de áreas, turnos normales y nocturnos, solapes y descansos, activación y desactivación, bloqueo de borrado físico, permisos positivos y negativos, 401/403/404/validación, filtros, ordenamiento y paginación, y flujo completo por API y por navegador.

La prueba E2E encontró y corrigió dos fallos reales: la sede no proponía país y zona horaria de la empresa activa, y consultas idénticas simultáneas podían quedar esperando la caché HTTP del navegador (ahora se cancelan las consultas reemplazadas y no se usa caché HTTP para datos).

## 9. Guion de demostración

Preparación (una vez):

```powershell
cd backend
python manage.py migrate
$env:DEMO_USER_PASSWORD="<clave de demostración>"   # opcional; si no, se generan y se muestran
python manage.py seed_organization_demo
python manage.py runserver
# otra terminal
cd frontend; npm run dev
```

1. **Dos empresas aisladas.** Entrar como `corporativo.a`: en Empresas solo aparece DEMO-A. Salir y entrar como `corporativo.b`: solo DEMO-B. Con `corporativo.b`, abrir por URL un registro de DEMO-A (`#/maestros/organizacion/empresas?ver=<id de DEMO-A>`): responde "no existe".
2. Como superusuario, **crear una empresa** nueva en Empresas › Nueva empresa y elegirla en el selector "Empresa activa".
3. **Crear una sede** (país y zona se proponen de la empresa) y **una planta** (la zona se propone de la sede).
4. Elegir la planta en "Planta activa". **Crear el área padre** `PROD` y **el área hija** `MEZ` con "Área superior" = PROD.
5. **Crear varias líneas** (`L-01`, `L-02`, `L-03`) en MEZ, con capacidad y unidad.
6. **Crear un turno diurno** `T1` 06:00–14:00 y **uno nocturno** `T3` 22:00–06:00 (aparece "Cruza medianoche"), con un descanso.
7. **Código duplicado:** crear otra área con código `prod` → "Ya existe un área con este código en la planta."
8. **Ciclo de áreas:** editar `PROD` y poner como superior a `MEZ` → el formulario lo rechaza en el campo.
9. **Solape de turnos:** crear `T9` 05:00–08:00 con la misma vigencia → "Se solapa con turnos vigentes…".
10. **Desactivar un maestro usado:** en Áreas, abrir `PROD` y pulsar Eliminar → "tiene registros relacionados"; pulsar Desactivar con motivo → queda inactiva, sus líneas siguen visibles con el filtro "Todos" y el histórico muestra creación, ediciones y desactivación con actor, fecha y motivo. Intentar crear una línea en ella → rechazado por área inactiva.
11. **Permiso denegado:** entrar como `consulta` (Supervisor): ve DEMO-A y DEMO-B, sin botones de creación ni edición; un `PATCH` por API responde 403 y queda auditado.

## 10. Riesgos, deuda y pendientes

- **Autenticación sin cambios:** los endpoints de `auth/` siguen respondiendo 403 sin sesión (Sprint 00); los nuevos responden 401. Unificarlo requiere decisión (cambio de contrato).
- **Identificador de usuario entero** en la API (`accounts.User`), sin cambios por instrucción del sprint.
- **OpenAPI escrito a mano** (sin dependencias nuevas); la prueba evita rutas sin documentar, pero no valida esquemas contra las respuestas. Propuesta: drf-spectacular en un sprint posterior.
- **Calendarios complejos** (excepciones, festivos, rotaciones) fuera de alcance: los turnos son un horario diario con vigencia.
- **Turnos semanales:** un turno aplica todos los días de su vigencia; días de la semana quedan para el backlog.
- `@playwright/test` es la única dependencia nueva (desarrollo). En local se puede usar el Chrome instalado (`E2E_BROWSER_CHANNEL=chrome`).
- Backlog propuesto: importación/exportación de maestros, filtros guardados por usuario, auditoría consultable en la interfaz para auditores, días de la semana en turnos.
