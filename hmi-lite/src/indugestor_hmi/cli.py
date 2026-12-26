"""Comandos del nodo: ``python -m indugestor_hmi <comando>``."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from datetime import UTC, datetime

from .config import Settings
from .store import Conflict, Store


def _password(args) -> str:
    """La contraseña llega por variable de entorno o se pide en consola; nunca por argumento."""
    value = os.environ.get("HMI_NEW_PASSWORD")
    if value:
        return value
    if not sys.stdin.isatty():
        raise SystemExit("Define HMI_NEW_PASSWORD o ejecuta el comando en una consola interactiva.")
    first = getpass.getpass("Contraseña: ")
    if first != getpass.getpass("Repite la contraseña: "):
        raise SystemExit("Las contraseñas no coinciden.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="indugestor-hmi", description="InduGestor HMI Lite")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Arranca el servicio")
    serve.add_argument("--host", default=os.environ.get("HMI_HOST", "127.0.0.1"))
    serve.add_argument("--port", type=int, default=int(os.environ.get("HMI_PORT", "8765")))
    create = sub.add_parser("createuser", help="Crea un usuario local")
    create.add_argument("username")
    create.add_argument(
        "--role", choices=["engineering", "supervisor", "operator", "viewer"], default="viewer"
    )
    reset = sub.add_parser("setpassword", help="Cambia la contraseña de un usuario local")
    reset.add_argument("username")
    seed = sub.add_parser("seed-demo", help="Crea el escenario, el dispositivo simulado y 100 tags")
    seed.add_argument(
        "--drivers",
        action="store_true",
        help="Agrega equipos Modbus TCP y OPC UA que apuntan a los servidores simulados locales",
    )
    sims = sub.add_parser(
        "sim-servers", help="Arranca los servidores simulados Modbus TCP y OPC UA en 127.0.0.1"
    )
    sims.add_argument("--modbus-port", type=int, default=5020)
    sims.add_argument("--opcua-port", type=int, default=4840)
    sims.add_argument("--load-tags", type=int, default=0, help="Variables OPC UA de carga")
    sims.add_argument("--only", choices=["modbus", "opcua"], help="Arranca solo uno de los dos")
    args = parser.parse_args(argv)

    if args.command == "sim-servers":
        import asyncio
        import contextlib

        from .simservers import serve_forever

        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(
                serve_forever(
                    None if args.only == "opcua" else args.modbus_port,
                    None if args.only == "modbus" else args.opcua_port,
                    args.load_tags,
                )
            )
        return 0

    settings = Settings.from_env()

    if args.command == "serve":
        import uvicorn

        from .main import create_app

        uvicorn.run(create_app(settings), host=args.host, port=args.port, log_level="info")
        return 0

    store = Store(settings.db_path)
    now = datetime.now(UTC)
    try:
        if args.command == "createuser":
            from .security import create_user

            create_user(store, args.username, _password(args), args.role, now)
            print(f"Usuario {args.username} creado con el rol {args.role}.")
        elif args.command == "setpassword":
            from .security import set_password

            set_password(store, args.username, _password(args), now)
            print(f"Contraseña de {args.username} cambiada; sus sesiones se cerraron.")
        elif args.command == "seed-demo":
            from .seed import seed_demo

            print(seed_demo(store, settings, now))
            from .seed import seed_hmi

            print(seed_hmi(store, settings, now))
            if args.drivers:
                from .seed import seed_drivers

                print(seed_drivers(store, settings, now))
                from .seed import seed_commands

                print(seed_commands(store, settings, now))
    except (ValueError, Conflict) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        store.close()
    return 0
