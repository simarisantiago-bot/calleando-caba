"""
build_data.py — Pre-procesa calleando.xlsx y genera data/calles.json.

Lee las 27 hojas por letra (A-Z + N), unifica todas las filas,
normaliza los nombres del formato "APELLIDO, NOMBRE" a "Nombre Apellido"
para mejorar la tasa de exito del geocoding, y guarda un JSON
listo para consumir desde el navegador.

La columna opcional "NOMBRE BÚSQUEDA" pisa esa normalización cuando no da
el resultado correcto: números romanos ("Juan XXIII", no "Juan Xxiii"),
apóstrofos ("D'Amicis"), comillas ("Ernesto “Che” Guevara") o nombres
con una coma que no separa apellido de nombre ("Provincia de Tierra del
Fuego, Antártida e Islas del Atlántico Sur"). Si está vacía, se normaliza
como siempre.

La columna opcional "CLAVE" pisa la clave interna (la primera mitad del id,
"clave|tipo") cuando no sale del nombre visible. La usan tres barrios:
La Paternal ("paternal"), Monserrat ("montserrat") y Parque Avellaneda
("presidente nicolas avellaneda"). Cambiarla rompe los links compartidos y
deja huérfanas la geometría y la foto de la entrada.

El Excel es la única fuente de estos datos: data/calles.json no se edita a
mano. verificar_integridad.py falla si no es exactamente lo que sale de acá.

Uso:
    python build_data.py

Salida:
    data/calles.json   (~3139 entradas)
"""

import json
import re
import unicodedata
from pathlib import Path

import pandas as pd

EXCEL_PATH = Path(__file__).parent / "calleando.xlsx"
OUTPUT_DIR = Path(__file__).parent / "data"
OUTPUT_PATH = OUTPUT_DIR / "calles.json"

# Columnas reales del Excel (incluyen tildes)
COL_NOMBRE = "NOMBRE"
COL_CATEGORIA = "CATEGORÍA"
COL_TIPO = "TIPO DE ODÓNIMO"
COL_DESC = "DESCRIPCIÓN"
COL_NOMBRE_BUSQUEDA = "NOMBRE BÚSQUEDA"  # opcional: pisa normalizar_nombre_busqueda()
COL_CLAVE = "CLAVE"  # opcional: pisa la clave que sale del nombre de búsqueda


def normalizar_nombre_busqueda(nombre: str) -> str:
    """
    Convierte "ABDALA, GERMÁN" -> "Germán Abdala" para que Nominatim lo entienda.
    Si no hay coma, deja el texto en title case respetando preposiciones cortas.
    """
    if not isinstance(nombre, str):
        return ""
    s = nombre.strip()
    if not s:
        return ""

    # Caso "APELLIDO, NOMBRE" -> "Nombre Apellido"
    if "," in s:
        partes = [p.strip() for p in s.split(",", 1)]
        if len(partes) == 2 and partes[1]:
            s = f"{partes[1]} {partes[0]}"

    # Pasar a title case respetando minúsculas comunes
    palabras = s.split()
    minusculas = {"de", "del", "la", "las", "los", "y", "el", "en"}
    resultado = []
    for i, w in enumerate(palabras):
        wl = w.lower()
        if i > 0 and wl in minusculas:
            resultado.append(wl)
        else:
            resultado.append(wl.capitalize())
    return " ".join(resultado)


def clave_busqueda(texto: str) -> str:
    """
    Genera una clave normalizada para comparar busquedas:
    sin tildes, en minusculas, sin signos de puntuacion.
    """
    if not isinstance(texto, str):
        return ""
    s = unicodedata.normalize("NFKD", texto)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def generar():
    """
    Lee el Excel y devuelve (registros, avisos), sin escribir nada.
    Los avisos son filas que no llegan a calles.json y hay que corregir.
    """
    if not EXCEL_PATH.exists():
        raise SystemExit(f"No se encontró el archivo: {EXCEL_PATH}")

    registros = []
    avisos = []
    nombres_vistos = set()

    with pd.ExcelFile(EXCEL_PATH) as xl:
        hojas = {s: xl.parse(s) for s in xl.sheet_names if s.lower().startswith("letra")}

    for hoja, df in hojas.items():
        # Verificar columnas (algunas hojas podrían tener variaciones)
        cols = {c.strip(): c for c in df.columns if isinstance(c, str)}
        if COL_NOMBRE not in cols:
            avisos.append(f"hoja '{hoja}': no tiene columna '{COL_NOMBRE}', se saltea entera")
            continue

        def texto(fila, columna):
            valor = fila.get(cols.get(columna, columna))
            return str(valor).strip() if pd.notna(valor) else ""

        for n_fila, (_, fila) in enumerate(df.iterrows(), start=2):
            nombre_raw = fila.get(cols[COL_NOMBRE])
            if not isinstance(nombre_raw, str) or not nombre_raw.strip():
                # Excel convierte solo "17 DE MAYO" en una fecha al tipearlo.
                if pd.notna(nombre_raw) and not isinstance(nombre_raw, str):
                    avisos.append(f"{hoja}, fila {n_fila}: el nombre no es texto "
                                  f"({nombre_raw}); poner la celda en formato Texto")
                elif any(texto(fila, c) for c in (COL_CATEGORIA, COL_TIPO, COL_DESC)):
                    avisos.append(f"{hoja}, fila {n_fila}: tiene datos pero no nombre")
                continue

            nombre_raw = nombre_raw.strip()
            tipo = texto(fila, COL_TIPO).lower()
            nombre_geocoding = (texto(fila, COL_NOMBRE_BUSQUEDA)
                                or normalizar_nombre_busqueda(nombre_raw))
            clave = clave_busqueda(texto(fila, COL_CLAVE) or nombre_geocoding)
            # id único = clave + tipo (permite homónimos con tipos distintos:
            # "Almagro|barrio", "Almagro|calle", "Almagro|plaza")
            id_unico = f"{clave}|{tipo}"

            # Dedup por (clave, tipo): queda la primera fila
            if id_unico in nombres_vistos:
                avisos.append(f"{hoja}, fila {n_fila}: '{id_unico}' está repetido, se ignora")
                continue
            nombres_vistos.add(id_unico)

            registros.append({
                "nombre_original": nombre_raw,
                "nombre_busqueda": nombre_geocoding,
                "clave": clave,
                "id": id_unico,
                "categoria": texto(fila, COL_CATEGORIA),
                "tipo": tipo,
                "descripcion": texto(fila, COL_DESC),
                "letra": hoja.replace("Letra ", "").strip(),
            })

    # Ordenar alfabéticamente por nombre normalizado (mejora el autocomplete)
    registros.sort(key=lambda r: r["clave"])
    return registros, avisos


def serializar(registros) -> bytes:
    """El contenido exacto de calles.json: indentado, UTF-8 sin escapes y CRLF."""
    texto = json.dumps(registros, ensure_ascii=False, indent=2)
    return texto.replace("\n", "\r\n").encode("utf-8")


def procesar():
    registros, avisos = generar()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_bytes(serializar(registros))

    print(f"Guardado: {OUTPUT_PATH}")
    print(f"Total entradas únicas: {len(registros)}")

    # Resumen por tipo
    tipos = {}
    for r in registros:
        tipos[r["tipo"]] = tipos.get(r["tipo"], 0) + 1
    print("\nDistribución por tipo:")
    for t, n in sorted(tipos.items(), key=lambda x: -x[1]):
        print(f"  {t or '(sin tipo)':20s} {n}")

    if avisos:
        print(f"\nAVISO: {len(avisos)} fila(s) del Excel para corregir:")
        for a in avisos:
            print(f"  - {a}")


if __name__ == "__main__":
    procesar()
