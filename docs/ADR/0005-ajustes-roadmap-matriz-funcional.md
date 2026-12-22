# ADR-0005: Ajustes del roadmap tras la matriz funcional de los sistemas anteriores

- Estado: propuesto
- Fecha: 2026-12-22
- Decisores: Juan (orquestador) y Claude (arquitecto). Queda aceptado al fusionarse en `main`.

## Contexto

Antes de implementar el Sprint 07 se compararon las funciones de los dos sistemas anteriores de planta (un administrador de planta de escritorio sobre SQL Server y una aplicación de fórmulas y órdenes con lectura de fórmulas en PDF) con los 18 sprints de InduGestor. Se clasificaron 80 funciones:

| Clasificación | Funciones |
| --- | --- |
| Núcleo universal del MES | 35 |
| Módulo industrial opcional | 17 |
| Configuración por empresa o planta | 5 |
| Adaptador ERP, SCADA o PLC | 12 |
| Particular de un cliente | 3 |
| Obsoleta o reemplazada | 8 |

El roadmap ya cubre todo el núcleo. Los sistemas anteriores se usaron solo como referencia: ni su código ni sus datos entran al repositorio.

## Decisión

Se incorporan cinco ajustes de alcance, todos como módulos opcionales o ampliaciones de sprints existentes, activables por empresa o por línea:

| # | Ajuste | Sprint |
| --- | --- | --- |
| 1 | Baches o cochadas dentro de la ejecución: el lote es la unidad de trazabilidad y el bache es un ciclo del equipo dentro del lote | S04, S07 |
| 2 | Ubicaciones de proceso: tolvas, silos y tanques con material asignado, capacidad y nivel; rutas lógicas entre ubicaciones sin datos de PLC | S04, S08 |
| 3 | Reglas de secuencia y contaminación cruzada entre fórmulas y materiales, por línea | S09, con punto de extensión en S07 |
| 4 | Terceros y maquila: propietario del material en lotes e inventario | S03, S08 |
| 5 | Lectura opcional de códigos de barras de etiquetas de lote | S08 |

Ajustes menores:

- S15: el motor de perfiles del Sprint 06 se reutiliza para importar recetas (CSV, Excel, archivos de software de formulación y fórmulas en PDF), cada formato como adaptador.
- S16: indicadores opcionales de procesos de transformación (molienda, peletizado, extrusión) con datos entregados por HMI Lite; exportación para herramientas de BI externas.

Quedan en backlog, fuera del camino crítico: pasos de proceso con parámetros en la receta, metrología (calibración de básculas e instrumentos), control estadístico de procesos y despachos a granel.

## Reglas que se mantienen

- Ningún nombre, ruta, aditivo comercial o regla propia de un cliente entra al núcleo; se cubre con configuración o con un adaptador.
- Tags, bits, direcciones e IP de rutas, bloqueos, básculas o equipos viven solo en HMI Lite o en el SCADA, nunca en Django.
- La integridad crítica de cada ajuste se implementa en PostgreSQL además de la API.

## Consecuencias

- El Sprint 07 se implementa con el ajuste 1 y el punto de extensión del ajuste 3.
- Los Sprints 03, 04, 08, 09, 15 y 16 incorporan su parte en una sección «Ajustes de la matriz funcional (ADR-0005)».
- El número de sprints y el camino crítico no cambian.
