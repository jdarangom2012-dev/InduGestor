# InduGestor HMI Lite

Servicio edge en Python que se instala cerca de los equipos: lee tags en ciclos, conserva el último valor y una cola local aunque el MES esté desconectado, y ofrece una consola local. Arquitectura en [ADR-0006](../docs/ADR/0006-hmi-lite-almacenamiento-local.md), [ADR-0007](../docs/ADR/0007-hmi-lite-contrato-de-drivers.md) y [ADR-0008](../docs/ADR/0008-hmi-lite-pantallas-y-alarmas.md); alcance en [SPRINT-11](../docs/sprints/SPRINT-11.md), [SPRINT-12](../docs/sprints/SPRINT-12.md) y [SPRINT-13](../docs/sprints/SPRINT-13.md).

Drivers: **simulador**, **Modbus TCP** y **OPC UA**, todos de solo lectura. No se escribe en ningún equipo y nada se envía al MES. La [matriz de compatibilidad](../docs/HMI-LITE-COMPATIBILIDAD.md) declara solo lo probado contra servidores simulados.

## Instalación local

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
cd console; npm ci; npm run build; cd ..
```

## Uso

```powershell
$env:HMI_DB_PATH = "data\hmi-lite.db"
.venv\Scripts\python.exe -m indugestor_hmi createuser ingenieria --role engineering   # pide la contraseña
.venv\Scripts\python.exe -m indugestor_hmi seed-demo      # escenario DEMO, SIM-01, 100 tags, pantalla PLANTA-01 y 4 alarmas
.venv\Scripts\python.exe -m indugestor_hmi serve          # http://127.0.0.1:8765
```

- La contraseña se pide en consola o se toma de `HMI_NEW_PASSWORD`; nunca va como argumento ni en Git.
- Roles locales: `engineering` (configura, diseña pantallas y reglas), `supervisor` (opera y reconoce alarmas) y `viewer` (consulta).
- `HMI_ALLOWED_NETWORKS` agrega redes (CIDR) además del propio equipo; desde otras redes todo responde 403.
- `HMI_RETENTION_DAYS` (7 por defecto) fija cuántos días se guardan las muestras.

## Pantallas, alarmas y tendencias

- **Pantallas** (`/pantallas`): Ingeniería arma la pantalla sobre una cuadrícula de 24 columnas con 12 widgets (texto, valor, indicador, estado, barra, tanque, motor, bomba, válvula, imagen, tendencia y alarmas). Se mueven con el mouse, el dedo o las flechas (Mayús + flechas cambia el tamaño). Se guarda un borrador, se publica y se puede volver a una versión anterior; la versión publicada no se edita.
- **Operación** (`/operacion`): la pantalla publicada con valores en vivo. Si se corta la conexión aparece «Desconectado» y los valores se marcan viejos.
- **Alarmas** (`/alarmas`): activas, historial de 90 días y reglas (alta, baja o digital, con retardo e histéresis). Reconocer pide un comentario.
- **Tendencias** (`/tendencias`): hasta 8 tags numéricos y hasta 7 días, con mínimo, máximo y promedio por tramo.

## Comandos y envío al MES (Sprint 14)

- **Políticas de escritura** (`/politicas`, Ingeniería): un tag solo se escribe con una política publicada que dice qué roles pueden pedirlo, el rango o la lista de valores, el riesgo, la espera entre comandos y cómo se verifica. Una política publicada no se edita: se crea otra versión.
- **Comandos** (`/comandos`) y widgets **Consigna** y **Botón** en Operación: riesgo bajo pide confirmar, medio pide escribir otra vez el valor y alto además lo aprueba otra persona (Supervisor o Ingeniería) en 5 minutos. El resultado solo es «Verificado» si el valor leído de vuelta coincide. El rol **Operador** pide comandos; Consulta nunca escribe.
- **Cola y envío al MES** (`/cola`): el nodo guarda alarmas, resultados de comando y cambios aunque el MES no responda, y los envía en orden cuando vuelve. Se activa con dos variables de entorno del servicio:

```powershell
$env:HMI_MES_URL = "https://mes.planta.local"   # http solo en 127.0.0.1
$env:HMI_MES_TOKEN = "<token que muestra una vez la página «Sincronización edge» del MES>"
```

Con `seed-demo --drivers` también se crean cuatro tags escribibles del PLC simulado con sus políticas (riesgo bajo, medio y alto, y uno que el PLC rechaza por enclavamiento) y la pantalla `DEMO-COMANDOS`.

## Drivers Modbus TCP y OPC UA

Para probar sin equipos reales, levanta los servidores simulados en el propio equipo y crea los dispositivos de demostración:

```powershell
.venv\Scripts\python.exe -m indugestor_hmi sim-servers              # Modbus en 127.0.0.1:5020 y OPC UA en opc.tcp://127.0.0.1:4840/indugestor/sim
.venv\Scripts\python.exe -m indugestor_hmi seed-demo --drivers      # PLC-SIM, OPC-SIM y los comandos de demostración
```

- Direcciones Modbus: `área:posición[:tipo[:registros]][:orden]`, por ejemplo `hr:100:float32`, `hr:6:float32:CDAB`, `co:5` o `hr:200:string:8`.
- Direcciones OPC UA: `ns=2;s=Linea1.Temperatura` o `nsu=urn:planta;s=Temp`.
- Contraseñas, certificados y claves se indican como `env:NOMBRE`; el valor vive en una variable de entorno del servicio.
- OPC UA con seguridad: **Probar conexión** muestra la huella del certificado del servidor; al aceptarla queda guardada y, si cambia, la conexión se bloquea.
- **Importar tags** acepta CSV o JSON de hasta 1.000 filas: primero valida sin guardar y luego importa todo o nada.

## Servicio con reinicio automático

- Linux: `deploy/indugestor-hmi.service` (systemd, `Restart=always`).
- Windows: `deploy/install-windows-task.ps1` registra una tarea que arranca con el equipo y se reinicia cada minuto si se detiene.

## Patrones del simulador

La dirección del tag es el patrón: `const(value=5)`, `ramp(min=0, max=100, period=60)`, `sine(offset=50, amplitude=10, period=30, phase=0)`, `pulse(low=0, high=1, period=10, width=2)`, `random(min=0, max=10, step=1)` y `fault(every=60, duration=10, value=0)`. Un escenario fija la semilla, la época y las fallas programadas del equipo o de un tag.

## Pruebas

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m pytest
cd console; npm test; npm run build
```

La prueba sostenida (`tests/test_load_drivers.py`) lee 5.000 tags durante `HMI_LOAD_SECONDS` segundos (60 por defecto; 600 para la prueba larga).

El contrato de la API local está en `docs/openapi/hmi-lite-local-v1.json` (se regenera con `python scripts/export_openapi.py`).
