# ADR-0006: HMI Lite como proceso edge con base local SQLite

- Estado: Aceptada
- Fecha: 2026-12-25
- Decide: Juan (orquestador) con la revisión arquitectónica

## Contexto

El Sprint 11 construye el núcleo de HMI Lite: un servicio que se instala cerca de los PLC, lee tags en ciclos, conserva valores y eventos cuando el MES está desconectado y ofrece una consola local. El ADR-0004 fija PostgreSQL como única base transaccional del MES. HMI Lite necesita guardar su configuración, sus muestras y su cola de eventos en el propio nodo, sin depender del servidor central.

## Decisión

1. **HMI Lite es un proceso Python independiente** (FastAPI con el ciclo de lectura en segundo plano). No comparte base ni código de dominio con Django. Funciona sin navegador y se instala como servicio de Windows o Linux con reinicio automático.
2. **Su base es SQLite local** en modo WAL, dentro del nodo. Guarda la identidad del nodo, dispositivos, tags, muestras, la cola local, los usuarios locales y la auditoría local. No es una base del MES: PostgreSQL sigue siendo la única fuente de verdad del MES (ADR-0004).
3. **La configuración se carga en memoria al arrancar** y se recarga solo cuando cambia. El ciclo de lectura no consulta la base por cada lectura; el último valor de cada tag vive en memoria.
4. **Las direcciones de los tags y los perfiles de conexión viven solo en HMI Lite** (ADR-0005), nunca en Django. Las credenciales nunca se guardan: el perfil solo referencia el nombre de una variable de entorno y la API, la consola, los registros y la auditoría la muestran redactada.
5. **El MES nunca lee la base de HMI Lite.** La comunicación con el MES será por contratos versionados y la cola local (Sprint 14). En el Sprint 11 los eventos quedan pendientes en la cola local, sin envío.
6. **Usuarios locales.** La consola usa cuentas propias del nodo (Ingeniería y Consulta), para operar sin conexión con el MES.

## Consecuencias

- Instalar un nodo no requiere otro servicio de base de datos.
- Las muestras se guardan por banda muerta o cambio de calidad y se retienen 7 días; el histórico de largo plazo no vive en el nodo.
- Un nodo con varios procesos escribiendo a la vez no está soportado: hay un único proceso dueño de la base.
