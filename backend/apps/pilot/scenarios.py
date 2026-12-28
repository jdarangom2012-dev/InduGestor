"""Catálogo de escenarios del piloto (Sprint 17, decisión 5).

Cada escenario recorre una función que ya existe, con el rol que la usa en planta. No define
reglas productivas: el resultado esperado es lo que la aplicación ya hace. Los códigos son
estables; ``seed_pilot_scenarios`` agrega los nuevos, actualiza el texto de los existentes y
desactiva los que ya no están (nunca borra: hay resultados que los citan).
"""

S = [
    # (código, rol, componente, título, pasos, resultado esperado)
    (
        "ACC-01",
        "Administrador corporativo",
        "access",
        "Crear un usuario y asignarle un rol por planta",
        [
            "Seguridad › Usuarios: crear el usuario con nombre y correo.",
            "Seguridad › Asignaciones: asignar el rol Supervisor con alcance de una planta.",
            "Iniciar sesión con ese usuario en otra ventana privada.",
        ],
        "El usuario entra, ve solo su planta y el menú muestra solo lo que su rol permite.",
    ),
    (
        "ACC-02",
        "Administrador corporativo",
        "access",
        "Bloqueo por intentos y revocación de sesión",
        [
            "Intentar entrar con una contraseña equivocada hasta el bloqueo.",
            "Seguridad › Sesiones: revocar la sesión activa de un usuario.",
        ],
        "El acceso queda bloqueado temporalmente; la sesión revocada pide entrar de nuevo. Ambos quedan en Auditoría.",
    ),
    (
        "ORG-01",
        "Administrador corporativo",
        "organization",
        "Estructura de la empresa",
        [
            "Maestros › Organización: crear sede, planta, área, línea y turnos.",
            "Revisar el árbol de la organización.",
        ],
        "La jerarquía queda completa y los turnos cubren el día sin traslapes.",
    ),
    (
        "CAT-01",
        "Administrador corporativo",
        "catalog",
        "Catálogo de materiales y productos",
        [
            "Catálogos: crear unidades y conversiones, categorías, materiales y productos.",
            "Importar un archivo de catálogo de ejemplo y revisar el resultado.",
        ],
        "Los ítems quedan con su unidad base; la importación informa filas válidas y con error sin cargar las inválidas.",
    ),
    (
        "AST-01",
        "Administrador de planta",
        "assets",
        "Equipos y líneas de la planta",
        [
            "Recursos › Equipos: registrar los equipos de una línea.",
            "Recursos › Diagnóstico de configuración: revisar advertencias.",
        ],
        "Los equipos quedan en su línea y el diagnóstico no muestra errores bloqueantes.",
    ),
    (
        "REC-01",
        "Formulador",
        "recipes",
        "Receta en borrador hasta aprobación",
        [
            "Recetas: crear una receta con sus componentes y tolerancias.",
            "Enviarla a aprobación.",
            "Con el rol Aprobador de recetas, aprobarla.",
        ],
        "La versión pasa de borrador a aprobada; el cambio queda con autor y fecha.",
    ),
    (
        "REC-02",
        "Aprobador de recetas",
        "recipes",
        "Comparar versiones de receta",
        [
            "Recetas › Comparar versiones: elegir dos versiones de la misma receta.",
        ],
        "Se ven las diferencias de componentes y cantidades entre las dos versiones.",
    ),
    (
        "ORD-01",
        "Planificador",
        "orders",
        "Crear y liberar una orden",
        [
            "Órdenes › Nueva orden: elegir producto, receta elegible, cantidad y línea.",
            "Revisar la cola de la línea y liberar la orden.",
        ],
        "La orden queda liberada en la cola con su numeración y la receta aprobada.",
    ),
    (
        "ORD-02",
        "Planificador",
        "orders",
        "Importar órdenes desde archivo",
        [
            "Órdenes › Importación: cargar un archivo de ejemplo con el perfil configurado.",
            "Revisar el análisis y confirmar las filas válidas.",
        ],
        "Se crean solo las órdenes válidas; las inválidas quedan explicadas por fila.",
    ),
    (
        "EXE-01",
        "Operario",
        "execution",
        "Ejecutar una orden en la terminal",
        [
            "Producción: tomar la orden liberada en su línea.",
            "Iniciar, declarar producción buena y rechazo, y cerrar.",
        ],
        "La ejecución registra cantidades y tiempos; la orden muestra su avance.",
    ),
    (
        "EXE-02",
        "Supervisor",
        "execution",
        "Corregir una declaración",
        [
            "Producción › Ejecución: abrir una declaración del turno.",
            "Registrar la corrección con motivo.",
        ],
        "La declaración original se conserva y la corrección queda enlazada, con motivo y autor.",
    ),
    (
        "INV-01",
        "Supervisor",
        "inventory",
        "Consumo de materiales y trazabilidad",
        [
            "Materiales › Movimientos: revisar consumos de la orden ejecutada.",
            "Materiales › Trazabilidad: buscar el lote producido.",
        ],
        "Se ven los lotes consumidos y el lote producido, hacia atrás y hacia adelante.",
    ),
    (
        "QUA-01",
        "Calidad",
        "quality",
        "Inspección en proceso",
        [
            "Calidad › Inspecciones: abrir la inspección pendiente del lote.",
            "Registrar mediciones dentro y fuera de especificación.",
        ],
        "Las mediciones fuera de rango se marcan; el lote queda en el estado que corresponde al plan.",
    ),
    (
        "QUA-02",
        "Jefe de calidad",
        "quality",
        "No conformidad y liberación de lote",
        [
            "Calidad › No conformidades: abrir una por una medición fuera de rango.",
            "Registrar la disposición y liberar o retener el lote.",
        ],
        "La no conformidad queda con disposición y el lote con su decisión registrada.",
    ),
    (
        "QUA-03",
        "Jefe de calidad",
        "quality",
        "Plan de calidad de la empresa",
        [
            "Calidad › Planes: crear un plan con características y frecuencias.",
            "Aprobarlo y verificar que aplique al producto.",
        ],
        "Solo Calidad con alcance de empresa diseña el plan; queda aplicado al producto.",
    ),
    (
        "DWN-01",
        "Supervisor",
        "downtime",
        "Registrar y clasificar un paro",
        [
            "Paros: registrar un paro de la línea con su causa.",
            "Revisar el calendario productivo del día.",
        ],
        "El paro descuenta del tiempo disponible y aparece clasificado por causa.",
    ),
    (
        "DWN-02",
        "Analista de producción",
        "downtime",
        "OEE del turno",
        [
            "OEE: consultar la línea en el turno con producción y paros.",
        ],
        "Disponibilidad, rendimiento y calidad coinciden con lo declarado y los paros.",
    ),
    (
        "EDG-01",
        "Ingeniero de automatización",
        "edge",
        "Estado de HMI Lite y sincronización",
        [
            "Recursos › Sincronización edge: revisar el nodo de la planta.",
            "Detener HMI Lite unos minutos y volver a iniciarlo.",
        ],
        "El nodo pasa a desconectado y vuelve a conectado; los eventos pendientes se sincronizan sin duplicados.",
    ),
    (
        "INT-01",
        "Administrador de integraciones",
        "integrations",
        "Integración ERP con un mensaje de prueba",
        [
            "Integraciones: revisar la integración ERP y su clave.",
            "Enviar un mensaje de prueba y revisar la bandeja.",
        ],
        "El mensaje se procesa o queda en dead-letter con su motivo; nada se pierde.",
    ),
    (
        "REP-01",
        "Gerente",
        "reporting",
        "Tablero ejecutivo y reporte",
        [
            "Tableros: abrir el ejecutivo de los últimos 30 días.",
            "Reportes: generar producción por orden y descargar en Excel.",
        ],
        "El tablero responde en segundos y el reporte trae solo las plantas del alcance.",
    ),
    (
        "REP-02",
        "Auditor",
        "reporting",
        "Consulta de auditoría",
        [
            "Seguridad › Auditoría: filtrar por usuario y fecha.",
        ],
        "Se ven las acciones con quién, cuándo y desde dónde; el auditor no puede modificar nada.",
    ),
    (
        "OPS-01",
        "Administrador corporativo",
        "operations",
        "Salud del sistema y respaldo verificado",
        [
            "Operación del sistema: revisar salud, colas y latidos.",
            "Revisar el último respaldo verificado.",
            "Versión y diagnóstico: descargar el diagnóstico.",
        ],
        "Todo en verde, el respaldo de las últimas 24 h verificado y el diagnóstico sin secretos.",
    ),
    (
        "OPS-02",
        "Administrador de planta",
        "operations",
        "Notificaciones de la planta",
        [
            "Notificaciones: revisar las de la planta y marcarlas como leídas.",
            "Ajustar la suscripción por correo.",
        ],
        "La campana muestra solo lo de su alcance y respeta la suscripción.",
    ),
]


def catalog() -> list[dict[str, object]]:
    return [
        {
            "code": code,
            "role": role,
            "component": component,
            "title": title,
            "steps": steps,
            "expected": expected,
            "position": index * 10,
        }
        for index, (code, role, component, title, steps, expected) in enumerate(S, start=1)
    ]
