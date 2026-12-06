"""Agente que normaliza el último commit al estándar Conventional Commits.

Reescribe únicamente el MENSAJE del último commit (nunca su contenido) usando
Gemini y lo publica con ``git push --force-with-lease``.
"""

import os
import re
import subprocess
import sys
import time

from google import genai

MODELO_POR_DEFECTO = "gemini-3.5-flash"
TIPOS_PERMITIDOS = (
    "feat", "fix", "refactor", "style", "perf",
    "docs", "chore", "build", "ci", "test", "revert",
)
# tipo(ámbito opcional)!opcional: descripción
PATRON_CONVENTIONAL = re.compile(
    rf"^({'|'.join(TIPOS_PERMITIDOS)})(\([^()\r\n]+\))?!?: \S.*$"
)
MAX_LONGITUD_CABECERA = 72
MAX_CARACTERES_DIFF = 60_000
# Intento 1 -> espera 5 min -> intento 2 -> espera 10 min -> intento 3 (último)
TIEMPOS_ESPERA = (300, 600)


def git(*args: str) -> str:
    resultado = subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    )
    return resultado.stdout


def es_conventional(cabecera: str) -> bool:
    return bool(PATRON_CONVENTIONAL.match(cabecera)) and len(cabecera) <= MAX_LONGITUD_CABECERA


def es_merge_commit() -> bool:
    padres = git("rev-list", "--parents", "-n", "1", "HEAD").split()
    return len(padres) > 2


def obtener_diff_actual() -> str:
    # `git show` funciona también con el commit raíz (sin HEAD~1).
    diff = git("show", "--format=", "--patch", "HEAD")
    if len(diff) > MAX_CARACTERES_DIFF:
        diff = diff[:MAX_CARACTERES_DIFF] + "\n\n[... diff truncado por tamaño ...]"
    return diff


def limpiar_respuesta(texto: str) -> str:
    """Elimina bloques markdown y espacios sobrantes que el modelo pueda añadir."""
    texto = texto.strip()
    texto = re.sub(r"^```[a-zA-Z]*\s*\n", "", texto)
    texto = re.sub(r"\n?```\s*$", "", texto)
    return texto.strip()


def construir_prompt(diff_texto: str, mensaje_original: str) -> str:
    return f"""
Actúa como un agente experto en Conventional Commits y gobernanza de código.
Analiza el siguiente git diff y genera un mensaje de commit que cumpla estrictamente con esta norma:
- Cabecera: tipo(ámbito opcional): descripción, en minúsculas, en imperativo, sin punto final y de {MAX_LONGITUD_CABECERA} caracteres como máximo.
- Tipos permitidos estrictamente: {', '.join(TIPOS_PERMITIDOS)}.
- Cuerpo y pie: explica el qué y el porqué, separado por una línea en blanco de la cabecera. Si hay cambios incompatibles, añade '!' tras el tipo y especifica 'BREAKING CHANGE:' en el pie.

Devuelve ÚNICAMENTE el texto final del commit (cabecera + línea en blanco + cuerpo/pie si procede), sin bloques de código markdown ni explicaciones adicionales.

Mensaje original del autor (úsalo como contexto de la intención):
{mensaje_original}

Git Diff:
{diff_texto}
"""


def generar_mensaje_con_ia(prompt: str) -> str:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("La variable de entorno GEMINI_API_KEY no está configurada.")

    modelo = os.getenv("GEMINI_MODEL") or MODELO_POR_DEFECTO
    client = genai.Client(api_key=api_key)
    max_intentos = len(TIEMPOS_ESPERA) + 1

    for intento in range(1, max_intentos + 1):
        try:
            response = client.models.generate_content(model=modelo, contents=prompt)
            texto = limpiar_respuesta(response.text or "") if response else ""
            if texto:
                cabecera = texto.splitlines()[0]
                if es_conventional(cabecera):
                    return texto
                motivo = f"cabecera no válida: {cabecera!r}"
            else:
                motivo = "respuesta vacía"
        except Exception as e:  # errores de red / cuota / saturación
            motivo = str(e)

        print(f"Aviso: intento {intento}/{max_intentos} fallido con Gemini ({modelo}). Motivo: {motivo}")
        if intento < max_intentos:
            espera = TIEMPOS_ESPERA[intento - 1]
            print(f"Esperando {espera // 60} minutos antes del siguiente intento...")
            time.sleep(espera)

    raise RuntimeError("No se pudo generar un mensaje válido con la IA tras agotar los reintentos.")


def aplicar_amend_con_ia() -> None:
    mensaje_original = git("log", "-1", "--pretty=format:%B").strip()
    cabecera_original = mensaje_original.splitlines()[0] if mensaje_original else ""

    # Evita trabajo (y bucles) si el commit ya cumple la norma.
    if es_conventional(cabecera_original):
        print("El commit actual ya cumple con Conventional Commits. Omitiendo proceso.")
        return

    if es_merge_commit():
        print("El último commit es un merge. Omitiendo para no reescribir merges.")
        return

    diff_texto = obtener_diff_actual()
    if not diff_texto.strip():
        print("No se encontraron cambios en el diff para analizar.")
        return

    print("Generando mensaje estructurado mediante IA (esperas de 5m y 10m entre reintentos)...")
    mensaje_nuevo = generar_mensaje_con_ia(construir_prompt(diff_texto, mensaje_original))

    sha_original = git("rev-parse", "HEAD").strip()
    # Solo se cambia el mensaje: --only sin rutas ignora el índice y cualquier
    # fichero del workspace, así que nunca se cuelan ficheros ajenos al commit.
    git("commit", "--amend", "--only", "--allow-empty", "-m", mensaje_nuevo)

    branch = os.getenv("GITHUB_REF_NAME")
    if not branch:
        raise RuntimeError("GITHUB_REF_NAME no está definido; no se sabe a qué rama publicar.")

    # --force-with-lease evita pisar commits que se hayan subido mientras tanto.
    git("push", f"--force-with-lease={branch}:{sha_original}", "origin", f"HEAD:refs/heads/{branch}")
    print("¡Historial normalizado y commit modificado con éxito!")
    print(mensaje_nuevo)


def main() -> int:
    try:
        aplicar_amend_con_ia()
        return 0
    except subprocess.CalledProcessError as e:
        print(f"Error de git ({' '.join(e.cmd)}): {e.stderr.strip()}", file=sys.stderr)
    except Exception as e:
        print(f"Error crítico en la ejecución del agente de IA: {e}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
