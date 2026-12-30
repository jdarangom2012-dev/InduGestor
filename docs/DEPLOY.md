# Instalación de producción

Guía para instalar, actualizar y respaldar InduGestor MES en un servidor Linux de la planta. La instalación de desarrollo está en `docs/INSTALL.md`; las decisiones de arquitectura, en `docs/ADR/0012-instalacion-de-produccion-y-liberacion.md`.

## Requisitos

- Ubuntu Server 24.04 LTS con Docker Engine y el plugin Compose v2.
- 4 vCPU, 8 GB de RAM y 100 GB de disco como punto de partida (más si se guardan muchos respaldos en el mismo disco).
- Un nombre en la red de la planta (por ejemplo `mes.planta.local`) que apunte al servidor.
- Un **servidor alterno** con PostgreSQL 18 para verificar las restauraciones (puede ser una máquina virtual modesta).
- Un lugar fuera del servidor para custodiar `IMPORT_FILES_KEY` y las copias de los respaldos.

HMI Lite se instala aparte en el equipo de cada línea (ver `docs/HMI-LITE-COMPATIBILIDAD.md`). Este servidor no se conecta a PLC ni a SCADA.

## 1. Preparar el servidor

```bash
sudo mkdir -p /srv/indugestor && cd /srv/indugestor
git clone https://github.com/jdarangom2012-dev/InduGestor.git app && cd app
git checkout v1.0.0-rc.1          # o la versión que se libere
cp infra/.env.prod.example infra/.env.prod
chmod 600 infra/.env.prod
sudo install -d -o 10001 -g 10001 -m 750 /srv/indugestor/backups
```

## 2. Configurar `infra/.env.prod`

Genera cada secreto en el servidor y no lo copies a ningún otro lugar salvo la custodia:

```bash
openssl rand -base64 48   # DJANGO_SECRET_KEY
openssl rand -hex 24      # POSTGRES_PASSWORD
openssl rand -base64 32   # IMPORT_FILES_KEY (guárdala también fuera del servidor)
```

| Variable | Qué es |
| --- | --- |
| `SITE_ADDRESS` | Nombre con el que los usuarios abren el MES, sin `https://`. |
| `CADDY_TLS` | `internal` (certificado propio de Caddy), la ruta a un certificado de la empresa en `/certs`, o un correo para ACME si el nombre es público. |
| `BACKUP_HOST_DIR` | `/srv/indugestor/backups`. |
| `RESTORE_POSTGRES_*` | Servidor alterno para verificar restauraciones. El usuario debe poder crear y borrar bases. |
| `EMAIL_*` | Servidor SMTP de la empresa. En producción el correo siempre sale por SMTP. |
| `INTERNAL_SUBNET` | Solo si `172.30.17.0/24` choca con una red de la planta. |
| `ADMIN_NETWORKS` | Redes que pueden ver `ready` y `meta` técnicos. |

Con un certificado de la empresa, deja `fullchain.pem` y `privkey.pem` en `infra/certs/` y pon `CADDY_TLS=/certs/fullchain.pem /certs/privkey.pem`.

## 3. Instalar

```bash
C="docker compose --env-file infra/.env.prod -f infra/compose.prod.yaml"
$C build
$C up -d --wait postgres redis
$C run --rm backend python manage.py migrate
$C run --rm backend sh -c 'for m in catalog assets recipes orders execution inventory quality downtime edge integrations reporting release plant_admin; do python manage.py seed_${m}_roles; done; python manage.py seed_pilot_scenarios'
$C run --rm backend python manage.py createsuperuser
$C up -d --wait
$C exec -T caddy cat /srv/www/build-manifest.json | $C exec -T backend python manage.py release_manifest --frontend -
$C exec -T backend python manage.py check --deploy
```

Comprueba en el navegador `https://SITE_ADDRESS/` y en «Versión y diagnóstico» que el manifiesto esté al día y sin migraciones pendientes.

Si una empresa tiene su ERP en SQL Server, sigue [SQLSERVER.md](SQLSERVER.md). El servidor de InduGestor necesita salida por red a ese SQL Server.

## 4. Respaldos

- El programador crea un respaldo diario a las `SCHEDULER_DAILY_HOUR` (2 a. m. por defecto) y uno semanal el domingo, y conserva 7 diarios y 4 semanales.
- Cada semana restaura el último respaldo en el servidor alterno y compara migraciones y conteos por tabla. **Un respaldo solo cuenta cuando esa restauración pasó.**
- Copia la carpeta de respaldos fuera del servidor (por ejemplo con `rsync` nocturno). La copia sin `IMPORT_FILES_KEY` no permite leer los archivos importados cifrados.

A mano:

```bash
$C exec -T backend python manage.py backup_database --kind manual
$C exec -T backend python manage.py verify_restore --latest
```

## 5. Actualizar

1. Avisa la ventana de mantenimiento y confirma en «Versión y diagnóstico» que hay un respaldo verificado reciente.
2. Respaldo manual: `backup_database --kind manual`.
3. `git fetch && git checkout <nueva versión>`.
4. `$C build`, luego `$C stop scheduler backend`.
5. `$C run --rm backend python manage.py migrate`.
6. Los `seed_*_roles` y `seed_pilot_scenarios` de la nueva versión (son idempotentes).
7. `$C up -d --wait` y el comando `release_manifest` del paso 3.

### Si la actualización falla

La política es corregir hacia adelante. Si no se puede en la ventana, vuelve atrás así:

```bash
$C stop scheduler backend caddy
git checkout <versión anterior> && $C build
$C exec -T postgres dropdb -U indugestor indugestor
$C exec -T postgres createdb -U indugestor indugestor
$C run --rm backend sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" pg_restore --no-owner -h postgres -U indugestor -d indugestor /srv/backups/<respaldo previo>.dump'
$C up -d --wait
```

## 6. Diagnóstico para soporte

«Versión y diagnóstico» descarga un JSON con versiones, migraciones, banderas de configuración, salud y errores por código. No contiene contraseñas, claves, direcciones ni contenido; se puede enviar al soporte.

```bash
$C logs --since 1h backend scheduler     # registros, una línea por evento
$C ps                                     # estado de los servicios
```

## 7. Variables de afinación

| Variable | Por defecto |
| --- | --- |
| `GUNICORN_WORKERS` / `GUNICORN_THREADS` | 3 / 4 (con 50 usuarios simultáneos, 2 × vCPU + 1 procesos) |
| `GUNICORN_TIMEOUT` | 600 s (las exportaciones grandes) |
| `SCHEDULER_DAILY_HOUR` | 2 |
| `RESTORE_VERIFY_WEEKDAY` | 6 (domingo) |
| `LOG_LEVEL` | `INFO` |
| `LOGIN_THROTTLE_RATE` | `20/min` por IP; súbelo si muchos usuarios entran detrás de un mismo NAT |
