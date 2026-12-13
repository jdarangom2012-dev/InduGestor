# ADR-0001: Django, React y HMI Lite Python

- Estado: Aceptada
- Fecha: 2026-12-12

## Decisión

Usar Django para el servidor MES, React para la interfaz y un servicio Python independiente para HMI Lite.

## Motivos

- Unifica la mayor parte del producto en el ecosistema Python.
- Permite una interfaz web multiusuario y centralizada.
- Aprovecha el ecosistema Python de protocolos y análisis industrial.
- Mantiene aislada la comunicación PLC de las peticiones web y de la lógica MES.

## Consecuencias

- Deben existir contratos versionados entre MES y HMI Lite.
- El HMI necesita almacenamiento local y sincronización idempotente.
- Las funciones críticas permanecen en el PLC.
- Los drivers industriales se validarán por marca, modelo, firmware y protocolo.
