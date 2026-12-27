# Sprint 15: entrega de Claude

Integraciones con ERP, SCADA existente y archivos. La rama es `claude/sprint-15`, creada desde `main` (`dd0d4fc`). Sigue `docs/sprints/SPRINT-15.md`, incluida la sección «Decisiones de producto» que Juan aprobó el 2026-12-27, y el nuevo [ADR-0010](../ADR/0010-integraciones-erp-scada-archivos.md).

**Declaraciones**

- El PR no se fusionó. Lleva mi revisión arquitectónica (sección 9) y espera la autorización de Juan.
- Ningún tercero accede a tablas internas: todo pasa por rutas versionadas y por los servicios de dominio existentes. No se agrega Celery ni otra cola; la arquitectura sigue siendo Django, PostgreSQL y React.
- No cambian el logo, el login, el modelo de usuario, HMI Lite, el Sprint 06 ni la bandeja de ejecución. No se conecta ningún PLC ni simulador. El MES no guarda IP, puertos, direcciones de equipo ni secretos: solo la referencia `env:NOMBRE`.
- La demostración usó una base aparte, `indugestor_demo_s15`, en el PostgreSQL de Docker del proyecto, un ERP ficticio en `127.0.0.1:8925` y el SCADA simulado con llamadas firmadas. La base `indugestor` de Juan no se tocó ni se migró.
- Datos ficticios en pruebas, golden files y demostración. Las contraseñas, llaves y secretos de la demostración están en el scratchpad y no en Git.

## 1. Resumen funcional

- **Entrada del ERP:** órdenes de producción (siempre en borrador, nunca liberadas solas), materiales y productos, por `POST /inbound/v1/…` con llave y firma HMAC.
- **Entrada del SCADA existente:** estados de equipo (abren y cierran el estado y el paro, como en el Sprint 10) y alarmas (quedan como mensajes consultables), por `POST /webhooks/{código}/receiver/`.
- **Salida al ERP:** resultados de producción y consumos de las órdenes que vinieron de ese ERP, por cursor (`GET /outbound/v1/…`) con confirmación (`POST /outbound/v1/acks/`), o por webhook firmado con reintentos y dead-letter.
- **Mapeos declarativos y versionados** para leer el formato propio del ERP (decimales con coma, fechas locales, equivalencias de códigos del Sprint 06), sin ejecutar código.
- **Archivos JSON/CSV** con vista previa sin escritura y confirmación.
- **Página «Integraciones»** en el menú principal: catálogo con estado y conteos de 24 h; detalle con configuración, llave (se muestra una sola vez), prueba, mapeos, carga de archivos y exportación para conciliación; monitor de mensajes; dead-letter con reintentar, cancelar y ver contenido (con motivo); traza por `correlation_id`.
- **Rol «Administrador de integraciones»** con alcance de empresa.

## 2. Evidencia por prueba obligatoria

Todas en `backend/tests/test_integrations.py` (18 pruebas) salvo donde se indica.

| Prueba del sprint | Dónde |
| --- | --- |
| Firmas, credenciales inválidas y replay | `test_firma_hmac_ventana_y_formato`, `test_llave_credenciales_invalidas_replay_y_auditoria` (llave falsa, otro secreto, sin firma, firma vencida, replay 409, rotación y revocación, auditoría sin secretos), `test_configuracion_valida_url_y_secreto` |
| Idempotencia y orden | `test_orden_entra_en_borrador_idempotente_y_con_conflicto` (duplicado exacto 200, conflicto 409, revisión 2 actualiza, revisión 1 tardía `out_of_order`, orden planeada `order_not_draft`); `test_webhook_firmado_reintento_y_dead_letter` (la salida respeta el orden por objeto) |
| Mapeos, unidades, fechas y códigos desconocidos | `test_mapeo_unidades_fechas_y_reintento_tras_equivalencia` (formato del ERP, `KGM` desconocido, reintento después de crear la equivalencia, histórico de versión, mapeo publicado inmutable en PostgreSQL), `test_mapeo_tabla_de_valores_y_transformaciones`, `test_codigos_desconocidos_y_datos_invalidos_se_rechazan` |
| Reintentos y dead-letter | `test_webhook_firmado_reintento_y_dead_letter` (servidor HTTP real en 127.0.0.1: 503 y reintento, 400 directo a dead-letter, reintento y cancelación manuales, 8 intentos sin conexión, espera máxima de 6 h) |
| Archivos grandes, columnas inesperadas y CSV malicioso | `test_csv_malicioso_columnas_inesperadas_y_limites` (fórmula neutralizada, columna ignorada con aviso, binario, sin encabezado, 10.001 filas, más de 10 MB, JSON roto, extensión), `test_orden_en_csv_agrupa_componentes`; en la demostración, 10.000 filas reales (sección 10) |
| Contrato con golden files | `backend/tests/golden/integrations/*.json` y `test_contrato_golden_de_entrada`; la salida se compara con `production-result-outbound-v1.json` en `test_generacion_desde_produccion_real_y_traza` |

Además: permisos negativos y alcance (`test_permisos_alcance_y_contenido_sensible`), integridad en PostgreSQL (`test_integridad_en_postgresql`), retención (`test_retencion_purga_mensajes_y_nonces`), maestros (`test_maestros_alta_y_cambio`), SCADA (`test_scada_estado_abre_paro_y_alarma_queda_como_evento`), producción real de punta a punta con traza (`test_generacion_desde_produccion_real_y_traza`) y la página (`frontend/src/pages/integrations/integrations.test.tsx`, 7 pruebas).

## 3. Decisiones e interpretaciones para revisar

1. **Nonce en la firma.** Además de la marca de tiempo, cada solicitud lleva `X-IG-Nonce`. Sin él, un reenvío legítimo en el mismo segundo tendría la misma firma y se confundiría con un replay.
2. **Conciliación con `POST /outbound/v1/acks/`.** El documento del sprint solo pedía el GET de resultados; el acuse permite al ERP confirmar lo aplicado y al MES exportar lo pendiente.
3. **Solo se envían resultados de órdenes de ese ERP** (mismo `source_system`). Las órdenes creadas a mano o por otro sistema no salen.
4. **Un GET se firma sobre la ruta con su consulta**, porque no tiene cuerpo.
5. **Reintentar una entrada rechazada** usa el mapeo publicado en ese momento; el contenido original no cambia y cada intento guarda su versión de mapeo.
6. **Alarmas SCADA solo como mensajes**: el MES no tiene todavía un modelo de alarmas de planta.
7. **Órdenes en CSV** se agrupan por `external_no`: cada fila es un componente.
8. **La entrada no se limita por red**: la protegen la llave, la firma y el límite de tasa. El ERP puede estar fuera de la red interna.
9. **La exportación usa el resumen redactado**, sin descifrar contenido.
10. **La traza** sigue el mensaje de entrada hasta la orden, todo el historial de esa orden y los mensajes de salida que la reportan.
11. **`origin = integration`** en las órdenes: su desviación contra la receta se calcula igual que la importada por archivo (`ERP_ORIGINS`).

## 4. Archivos, migraciones, endpoints y configuración

- **Backend nuevo:** `backend/apps/integrations/`: `models.py`, `mapping.py`, `processors.py`, `security.py`, `access.py`, `services.py`, `files.py`, `views.py`, `urls.py`, `management/commands/run_integrations.py` y `seed_integrations_roles.py`.
- **Migraciones:** `integrations 0001_initial`, `integrations 0002_integrity` (secuencia, FK compuestas y triggers), `orders 0005_origin_integration`, `audit 0016_integration_actions`.
- **Cambios fuera de la app:**
  - `config/settings.py` (`apps.integrations`, `INTEGRATIONS_THROTTLE_RATE`) y `config/urls.py`.
  - `security/authz.py` (permisos de empresa).
  - `orders/models.py`, `services.py` y `views.py` (origen `integration`, `ERP_ORIGINS`).
  - `accounts/serializers.py` (capacidades `view_integrations`, `manage_integrations`, `retry_integration_messages`, `view_integration_payload`).
- **Frontend:**
  - `src/api/integrations.ts`, `src/pages/integrations/Integrations.tsx` y su prueba.
  - La ruta `/integraciones`, el enlace en el menú, `AuthProvider` y `NO_CAPS`.
- **Endpoints:** 28 rutas nuevas documentadas en `docs/openapi/openapi-v1.yaml` (etiqueta «Integraciones»).
  - Sistema externo: `/inbound/v1/orders|materials|products/`, `/webhooks/{código}/receiver/`, `/outbound/v1/production-results|consumptions|acks/`.
  - Sesión: `/integrations/` (CRUD, `enable`, `disable`, `test`, `key`, `key/revoke`, `mappings`, `files/preview`, `export`), `/mapping-profiles/{id}/publish|retire|discard/`, `/integration-files/{id}/` e `import/`, `/integration-messages/` (`retry`, `cancel`, `payload`) y `/integration-trace/`.
- **Configuración nueva:**
  - `INTEGRATIONS_THROTTLE_RATE` (600/min por defecto).
  - Una variable de entorno por integración con el secreto (mínimo 32 caracteres), nombrada en `auth_ref`.
- **Tras desplegar:**
  1. Ejecutar `migrate` y `seed_integrations_roles`.
  2. Programar `run_integrations` cada minuto con el programador del sistema. Hace la salida, la entrega y la purga de 90 días.

## 5. Integridad en PostgreSQL

- La secuencia `integrations_message_seq` es el cursor de salida.
- Unicidad de idempotencia por empresa y dirección (los conflictos aparte).
- FK compuestas: mensaje, llave, mapeo y archivo quedan en la empresa y la planta de su integración.
- Triggers:
  - La identidad de un mensaje no cambia.
  - Un estado final no se reabre; un mensaje entregado solo pasa a confirmado.
  - Un mapeo publicado es inmutable y solo se borran borradores.
  - Intentos y nonces son de solo inserción.
  - Un dead-letter resuelto no cambia.
  - Una llave solo se revoca o registra su uso, y no se borra.

## 6. Permisos

| Acción | Quién |
| --- | --- |
| Ver catálogo, monitor y traza (`integrations.view`) | Administrador de integraciones, Administrador corporativo y Auditor (empresa); Supervisor (su planta) |
| Configurar, llaves, mapeos y archivos (`integrations.manage`) | Administrador de integraciones |
| Probar (`integrations.test`) | Administrador de integraciones |
| Reintentar o cancelar (`integrations.retry`) | Administrador de integraciones |
| Ver el contenido completo (`integrations.view_payload_sensitive`) | Administrador de integraciones, con motivo auditado |

Las respuestas negativas siguen la regla del proyecto:

- Una integración o un mensaje fuera del alcance responde `404`.
- Una empresa ajena en el cuerpo responde `400` neutral.
- Sin permiso, la respuesta es `403` auditado (`integrations.denied`).
- Una llave o firma inválida responde `401` auditado (`integrations.auth_failed`).

## 7. Comandos y resultados

```powershell
cd backend; .venv\Scripts\python.exe -m ruff check .; .venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe manage.py check; .venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_integrations.py tests/test_openapi.py   # 22 aprobadas
cd frontend; npx tsc --noEmit -p .; npm run lint; npx vitest run                                              # 144 aprobadas
```

La suite completa del backend se corre en CI (ver el PR).

## 8. Riesgos y deuda

- **Importar archivos grandes es lento y síncrono.** En la demostración, la vista previa de 10.000 filas tardó 3 s, pero la importación tardó unos 9,5 minutos en la misma solicitud HTTP (unos 57 ms por mensaje: auditoría, cifrado e intento). La suite completa corría al mismo tiempo en el equipo. Detrás de un proxy con tiempo límite corto, la importación se cortaría; lo ya procesado queda, y repetirla no duplica gracias a la idempotencia. **Propuesta de backlog:** importar en segundo plano con `run_integrations` y mostrar el avance.
- **Sin `run_integrations` programado, los webhooks no avanzan.** La salida por cursor sí funciona.
- **El secreto se lee de variables de entorno.** Rotarlo exige reiniciar el servidor y avisar al ERP; no hay rotación con dos secretos vigentes.
- **Las alarmas SCADA no crean registros productivos**, porque falta el modelo de alarmas de planta.
- **Backlog del sprint:**
  - Adaptadores de recetas desde PDF o software de formulación.
  - Importación en segundo plano.
  - Rotación de secreto con periodo de gracia.
  - Notificación de dead-letter.

## 9. Revisión arquitectónica (Claude)

Ver el cuerpo del PR.

## 10. Guion de demostración

Base `indugestor_demo_s15` con los seeds de demostración, la receta `REC-MASA` aprobada y los usuarios `integ.admin`, `plan.demo`, `oper.demo` y `sup.demo`. El MES corre en `127.0.0.1:8025` y Vite en `127.0.0.1:5181`. El ERP ficticio en `127.0.0.1:8925` verifica la firma, responde 400 al primer webhook y 200 después.

1. `integ.admin` crea `ERP-DEMO` (entrada y salida, webhook al ERP ficticio) y `SCADA-PN` (entrada, Planta Norte), las activa y genera las llaves. La prueba confirma el secreto, la llave y que el ERP verificó la firma del ping.
2. El ERP envía `OF-2027-001` con `X-Correlation-ID: ERP-DEMO-0001` y la respuesta es 201: «Orden OPM-00001 creada en borrador.»
   - El reenvío idéntico responde 200 con `duplicate: true`.
   - El mismo `message_id` con otra cantidad responde 409 `conflict`.
   - Un producto y una unidad desconocidos responden 422 con `unknown_code` por campo.
   - Una firma con otro secreto responde 401 `invalid_signature`.
3. El planificador enlaza la receta aprobada (sin desviación: los componentes del ERP coinciden), valida y libera. El supervisor inicia la corrida (turno elegido con motivo) y declara 500 kg buenos y 4 rechazados.
4. `run_integrations` genera el resultado y lo envía firmado con la correlación `ERP-DEMO-0001`. El ERP responde 400 y el mensaje pasa a dead-letter (captura `s15-dead-letter`).
5. El SCADA envía una falla en L-01 (201, «Estado fault en L-01.», abre el paro) y una alarma de sobrecarga (201).
6. `integ.admin` reintenta con el motivo «El ERP corrigió su validación». `run_integrations` lo entrega (200 del ERP) y el ERP lo lee con el cursor y lo confirma (`confirmed: 1`).
7. La traza `ERP-DEMO-0001` muestra la entrada, la recepción en borrador, la validación, la liberación, el inicio de la corrida y el resultado confirmado (captura `s15-traza`).
8. Archivo CSV de 10.000 materiales con una celda `=HYPERLINK(...)`:
   - La vista previa tarda 3 s, con 10.000 válidos y avisos de fórmula neutralizada y de columna ignorada.
   - La importación procesa 10.000 sin rechazos (ver la sección 8 por el tiempo).
