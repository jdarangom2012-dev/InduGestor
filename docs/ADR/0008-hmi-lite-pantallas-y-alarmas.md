# ADR-0008: Pantallas configurables y alarmas locales en HMI Lite

- Estado: Aceptada
- Fecha: 2026-12-26
- Decide: Juan (orquestador) con la revisión arquitectónica

## Contexto

El Sprint 13 convierte a HMI Lite en un HMI que se configura sin programar: pantallas de proceso, alarmas con reconocimiento y tendencias. Todo ocurre en el nodo local y su consola; nada se envía al MES (eso es el Sprint 14). Las decisiones de producto están en `docs/sprints/SPRINT-13.md`. Este ADR fija cómo se guardan, validan y animan.

## Decisión

1. **Layout declarativo, sin código.** Una pantalla es JSON (`schema: 1`) sobre una cuadrícula de 24 columnas pensada para 1366×768: cada widget tiene tipo, posición y tamaño en celdas, capa (`z` 0–99), propiedades y enlaces. No hay campo para scripts, HTML, URL ni colores libres: los tonos son los del sistema de diseño (`neutral`, `info`, `success`, `warning`, `danger`, `accent`) y las imágenes salen de una biblioteca fija de pictogramas incluida en la consola.
2. **Catálogo cerrado de 12 widgets** (`screens.py`): texto, valor, indicador, estado, barra, tanque, motor, bomba, válvula, imagen, tendencia y alarmas. Cada enlace declara los tipos de tag que acepta; el servidor rechaza un tag inexistente o incompatible, una propiedad desconocida y un widget fuera de la cuadrícula. La consola arma el editor desde `GET /widget-types`. Ningún widget escribe en equipos.
3. **Versiones inmutables.** `hmi_screen_version` guarda un borrador y versiones numeradas. Publicar retira la publicada anterior y publica el borrador; volver atrás publica una **copia** de una versión anterior con número nuevo. La base lo garantiza además de la API: índices parciales únicos (un borrador y una publicada por pantalla), un trigger que solo deja pasar una versión publicada a retirada y otro que impide borrar versiones no borrador. Una pantalla publicada no se borra: se retira.
4. **Visibilidad limitada.** Un widget solo puede mostrarse u ocultarse según un tag sí/no. No hay expresiones.
5. **Alarmas evaluadas en el ciclo de lectura.** `AlarmEngine` (`alarms.py`) recibe cada valor que escribe el caché de valores, solo para los tags con reglas (búsqueda por diccionario). Alta y baja usan umbral e histéresis de salida; digital compara con un sí/no. El retardo se mide con reloj monotónico y vence aunque no llegue otra lectura. Con calidad mala o vieja la regla no se evalúa y la consola lo indica.
6. **Eventos de alarma inmutables.** Activar, reconocer, volver a normal y cerrar por cambio de regla son filas de `alarm_event` que un trigger impide modificar; solo la purga de 90 días las borra. Reconocer exige comentario (CHECK en la base) y no borra la alarma. Los eventos del ciclo se escriben en la misma transacción por lotes que las muestras. Al arrancar, el estado de cada regla se restaura de su último evento.
7. **Roles.** Se agrega el rol local Supervisor. Ingeniería diseña, publica, vuelve atrás, gestiona reglas y reconoce; Supervisor opera y reconoce; Consulta opera y ve el historial. Los demás roles solo ven pantallas publicadas.
8. **Tendencias desde las muestras.** `GET /trends` agrupa en SQL las muestras del nodo en tramos (mínimo, máximo, promedio, último y cantidad) con un máximo de 1.000 puntos por tag, hasta 8 tags y la retención del nodo. Como solo se guardan cambios mayores a la banda muerta, también devuelve el último valor anterior al rango.
9. **Canal en vivo.** `GET /live` (Server-Sent Events) envía valores de los tags de la pantalla y la foto de alarmas; primero todo y luego solo lo que cambia, cada segundo, con `retry` para que el navegador reconecte solo. Al cortarse, la consola muestra «Desconectado» y marca los valores como viejos.
10. **Integridad de tags.** Un tag usado por una regla o por una pantalla en borrador o publicada no se borra ni cambia de tipo (`409 tag_in_use`); las reglas además tienen FK `RESTRICT`.

## Consecuencias

- Se puede diseñar y operar una pantalla sin tocar código y sin riesgo de inyectar scripts.
- La migración v3→v4 de SQLite reconstruye `local_user` para admitir el rol Supervisor y crea las tablas nuevas; es automática al arrancar.
- Con 5.000 tags y 2.000 reglas el nodo sigue dentro del presupuesto del Sprint 12 (ver la entrega del Sprint 13).
- Quedan fuera: escritura en equipos, envío al MES, notificaciones externas y expresiones de visibilidad.
