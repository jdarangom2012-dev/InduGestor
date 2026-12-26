# Matriz de compatibilidad de HMI Lite

Solo se declara lo probado. **Ningún modelo físico de PLC ni servidor OPC UA comercial está certificado todavía**: todas las pruebas del Sprint 12 corren contra servidores simulados en el propio equipo. La consola muestra la misma información en **Compatibilidad** (desde `GET /api/local/v1/drivers`). Arquitectura: [ADR-0007](ADR/0007-hmi-lite-contrato-de-drivers.md).

## Capacidades

| Capacidad | Simulador | Modbus TCP | OPC UA |
| --- | --- | --- | --- |
| Lectura en lote | Sí | Sí | Sí |
| Agrupa direcciones en bloques | — | Sí (hasta 125 registros o 2.000 bits; hueco máximo configurable, 10 por defecto) | — |
| Orden de bytes y palabras | — | Sí, por dispositivo y por tag (ABCD, BADC, CDAB, DCBA) | — |
| Suscripción a cambios | — | — | Sí (por defecto) |
| Lectura periódica | Sí | Sí | Sí (opcional) |
| Exploración de nodos | — | — | Un nivel a la vez, hasta 500 nodos y 10 s |
| Seguridad | — | — (Modbus TCP no la tiene) | None, Sign y SignAndEncrypt con Basic256Sha256, Aes128_Sha256_RsaOaep y Aes256_Sha256_RsaPss |
| Autenticación | — | — | Anónima o usuario con contraseña en `env:NOMBRE` |
| Escritura en el equipo | Deshabilitada | Deshabilitada | Deshabilitada |

## Tipos de dato

- **Modbus TCP:** `bool` (bobinas `co` y entradas discretas `di`), `int16`, `uint16`, `int32`, `uint32`, `float32`, `float64` y `string:N` (N registros, UTF-8). NaN e infinito se marcan como dato inválido.
- **OPC UA:** Boolean, enteros de SByte a UInt64, Float, Double y String. Los arreglos y las fechas se rechazan con «el tipo del dato no coincide con el tag».

## Probado contra

| Driver | Servidor | Pruebas |
| --- | --- | --- |
| Modbus TCP 1.0.0 (pymodbus 3.17) | Servidor Modbus TCP simulado de HMI Lite, funciones 1 a 4 | `tests/test_modbus.py`: 26 pruebas (tipos, órdenes, bloques, excepciones, respuestas corruptas, demoras, reconexión) |
| OPC UA 1.0.0 (asyncua 3.0) | Servidor OPC UA simulado con asyncua 3.0 | `tests/test_opcua.py`: 8 pruebas (tipos, espacio de nombres por URI, suscripción, exploración, reconexión, usuario, certificado) |
| Ambos | 5 servidores simulados por protocolo, 5.000 tags a 1 s | `tests/test_load_drivers.py` (ver rendimiento) |

## Rendimiento medido

Presupuesto aprobado: p95 del ciclo < 200 ms, < 300 MB de memoria y < 50 % de un núcleo, con 5.000 tags (2.500 Modbus y 2.500 OPC UA) a 1 s. Resultado de 10 minutos en el equipo de desarrollo: 5.000 tags buenos, p95 156 ms, 34 % de un núcleo, 177 MB y ningún retraso. Detalle en [SPRINT-12-ENTREGA](claude/SPRINT-12-ENTREGA.md).

## Cómo certificar un equipo físico (fuera de este sprint)

1. Crear el dispositivo en un nodo de prueba con la red aislada del control.
2. Probar la conexión y comparar la huella del certificado (OPC UA) con la que muestra el equipo.
3. Importar los tags de prueba, dejar leyendo 24 horas y revisar el diagnóstico por dispositivo.
4. Registrar modelo, firmware y resultados en esta matriz antes de declararlo compatible.
