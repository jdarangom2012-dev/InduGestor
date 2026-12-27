# ADR-0007: Contrato común de drivers industriales en HMI Lite

- Estado: Aceptada
- Fecha: 2026-12-26
- Decide: Juan (orquestador) con la revisión arquitectónica

## Contexto

El Sprint 12 agrega los primeros drivers reales de HMI Lite: Modbus TCP y OPC UA, ambos de solo lectura. El Sprint 11 tenía un único driver, el simulador, llamado directamente por el ciclo de lectura. Vendrán más protocolos (Sprint 13 y siguientes) y cada uno trae su librería, sus tipos y sus errores. Hace falta una frontera estable para que el ciclo de lectura, la calidad del dato, la cola local y la consola no dependan de ningún protocolo.

## Decisión

1. **Contrato común.** Todo driver implementa `connect()`, `disconnect()`, `read_batch(tags)`, `health()` y `test()` (`drivers/base.py`). `read_batch` recibe todos los tags de un dispositivo con el mismo intervalo y devuelve, por tag, un valor o un motivo de error. Una falla de conexión se señala con `DeviceError` y la maneja el motor (reintento con espera creciente de 1 a 60 s y ±20 % de variación aleatoria); una falla de un solo tag no tumba al dispositivo.
2. **Ficha del driver.** Cada driver publica una `DriverInfo`: versión, librería, capacidades, tipos de dato, ayuda de direcciones, campos del perfil, contra qué se probó y límites. La consola arma el asistente de dispositivo y la matriz de compatibilidad a partir de esa ficha (`GET /drivers`), sin conocer el protocolo.
3. **Registro de drivers.** `drivers/__init__.py` mantiene un diccionario `PLUGINS` con, por driver, su ficha, su validador de perfil, su validador de direcciones y su constructor. Agregar un protocolo es agregar un módulo y una entrada; el motor, la base y la API no cambian. La restricción `CHECK` de la columna `driver` en SQLite se amplía con una migración.
4. **Solo lectura.** Ningún driver expone escritura. La ficha declara `write: false` y la API rechaza tags `read_write` en drivers que no son el simulador.
   *Modificado por ADR-0009 (Sprint 14): el simulador, Modbus TCP y OPC UA declaran `write`; un tag solo se escribe con una política publicada y desde la consola local.*
5. **Datos de conexión solo en el nodo.** IP, puerto, endpoint, direcciones y NodeId viven solo en la base local de HMI Lite (ADR-0005, ADR-0006). Los secretos (contraseña, certificado y clave del cliente) se indican como `env:NOMBRE` y se resuelven al conectar; nunca se guardan ni se muestran. El rol Consulta ve el diagnóstico con IP, endpoint y usuario ocultos.
6. **Confianza en el servidor OPC UA.** Con una política de seguridad, el certificado del servidor se acepta una vez desde la consola y se guarda su huella SHA-256; si cambia, la conexión se bloquea hasta aceptarlo de nuevo.
7. **Librerías.** pymodbus (BSD) para Modbus TCP y asyncua (LGPL 3, usada sin modificar y como dependencia dinámica) para OPC UA.

## Consecuencias

- El motor agrupa por dispositivo e intervalo y llama a `read_batch` una vez por grupo; cada driver optimiza internamente (bloques Modbus de hasta 125 registros o 2.000 bits con un hueco máximo configurable; suscripción OPC UA acumulativa con lectura directa inicial).
- Los drivers de un mismo nodo comparten un solo bucle de eventos: un driver costoso en CPU sube la latencia de los otros. La prueba sostenida de 5.000 tags lo mide y queda como riesgo a vigilar.
- La matriz de compatibilidad solo declara lo probado contra servidores simulados. Certificar un modelo físico de PLC requiere una prueba en planta, fuera de este sprint.
- asyncua es LGPL: se distribuye sin modificar y puede reemplazarse por otra instalación de la misma librería; un cambio de licencia exigiría revisar esta decisión.
