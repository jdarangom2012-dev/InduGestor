"""Escaneo básico de secretos para InduGestor (sin dependencias externas).

Revisa los archivos versionados y los nuevos no ignorados por Git:

1. Que ningún archivo de entorno o llave (.env, *.pem, *.key) esté versionado.
2. Que no aparezcan llaves privadas, tokens conocidos ni contraseñas en URLs de conexión.
3. Que las variables sensibles de archivos de ejemplo estén vacías o con marcadores.

Uso, desde la raíz del repositorio:  python scripts/check_secrets.py
Sale con código 1 si encuentra hallazgos.
"""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_FILES = re.compile(r"(^|/)\.env(\..+)?$|\.(pem|key|p12|pfx)$")
ALLOWED_FILES = {".env.example", ".env.prod.example"}

PATTERNS: dict[str, re.Pattern[str]] = {
    "llave privada": re.compile(r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "llave AWS": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "token GitHub": re.compile(
        r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{60,}"
    ),
    "token Slack": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "contraseña en URL": re.compile(r"\b(postgres(ql)?|redis|amqp|mysql)://[^:\s/]+:([^@\s]+)@"),
}

# Variables que en archivos de ejemplo deben quedar vacías o con un marcador evidente.
SENSITIVE_VARS = re.compile(
    r"^[ \t]*(DJANGO_SECRET_KEY|POSTGRES_PASSWORD|DB_PASSWORD|DB_ADMIN_PASSWORD|EMAIL_HOST_PASSWORD|IMPORT_FILES_KEY|RESTORE_POSTGRES_PASSWORD)[ \t]*=[ \t]*([^\r\n]*)$",
    re.MULTILINE,
)
PLACEHOLDERS = {"", "change-me", "cambia-esta-clave-local", "ci-only", "solo-prueba"}
URL_PLACEHOLDERS = {"password", "contraseña", "change-me", "ci-only", "${POSTGRES_PASSWORD}"}

SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".ico", ".pdf", ".docx", ".woff", ".woff2", ".lock"}
SKIP_FILES = {"scripts/check_secrets.py", "frontend/package-lock.json"}


def candidate_files() -> list[str]:
    output = subprocess.run(
        [
            "git",
            "-c",
            f"safe.directory={ROOT.as_posix()}",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout.decode()
    return sorted({name for name in output.split("\0") if name})


def scan() -> list[str]:
    findings: list[str] = []
    for name in candidate_files():
        if FORBIDDEN_FILES.search(name) and name.rsplit("/", 1)[-1] not in ALLOWED_FILES:
            findings.append(f"{name}: archivo de entorno o llave no debe versionarse")
            continue
        path = ROOT / name
        if name in SKIP_FILES or path.suffix.lower() in SKIP_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError, OSError:
            continue
        for label, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                if label == "contraseña en URL" and match.group(3) in URL_PLACEHOLDERS:
                    continue
                line = text.count("\n", 0, match.start()) + 1
                findings.append(f"{name}:{line}: posible {label}")
        if name.endswith((".env.example", ".env.sample")):
            for match in SENSITIVE_VARS.finditer(text):
                if match.group(2).strip().strip("\"'") not in PLACEHOLDERS:
                    line = text.count("\n", 0, match.start()) + 1
                    findings.append(
                        f"{name}:{line}: {match.group(1)} debe quedar vacío en el ejemplo"
                    )
    return findings


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    findings = scan()
    if findings:
        print("Posibles secretos encontrados:")
        for finding in findings:
            print(f"  - {finding}")
        return 1
    print(f"Sin secretos detectados ({len(candidate_files())} archivos revisados).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
