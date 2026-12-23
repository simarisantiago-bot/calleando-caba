"""
verificar_integridad.py — Chequeos rápidos de consistencia entre
data/calles.json, data/geo_cache.json y data/fotos.json.

Detecta:
    - calles.json distinto de lo que genera build_data.py a partir de
      calleando.xlsx (se editó a mano, o se cambió el Excel y no se
      regeneró), y filas del Excel que build_data.py no puede usar.
    - ids duplicados en calles.json (dos entradas con el mismo id
      "clave|tipo" — script.js/geo_cache solo puede representar una).
    - Entradas de geo_cache.json cuyo id ya no existe en calles.json
      (huérfanas, típicamente restos de renombres o eliminaciones).
    - Entradas de fotos.json cuya clave (o id, para overrides puntuales
      tipo "clave|tipo") ya no existe en calles.json.
    - Entradas de calles.json sin campos obligatorios.
    - Líneas de geo_cache.json demasiado largas para su tipo: casi siempre
      un tramo de una calle homónima pegado por la descarga de Overpass
      (ver auditar_lineas.py / limpiar_homonimas.py). Se mide la extensión
      (diagonal del bbox de la geometría), que es lo que estira el zoom; el
      largo sumado de las partes no sirve porque cuenta dos veces las avenidas
      de doble mano.
    - data/min/ desactualizado: las versiones livianas que carga el sitio
      no coinciden con lo que generaría hoy generar_min.py a partir de los
      fuentes, o el DATA_VERSION de script.js no es el de esos archivos.
    - ?v= de script.js y styles.css en index.html que no corresponden al
      hash de su contenido actual (editaste uno y no corriste generar_min.py).
    - api/_geometrias.json (lo que marca la vista previa al compartir)
      distinto de lo que generaría hoy generar_min.py.
    - Colores de categoría de api/_calle.js (vista previa al compartir)
      distintos de los de script.js.

No modifica nada — solo informa. Pensado para correrse a mano después
de una tanda grande de ediciones, o antes de un "commitea y pushea".

Uso:
    python verificar_integridad.py

Salida: reporte por consola. Código de salida 0 si no encontró
problemas, 1 si encontró alguno (útil para un hook o CI).
"""

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
CAMPOS_OBLIGATORIOS = ("nombre_original", "nombre_busqueda", "clave", "id", "categoria", "tipo", "descripcion")

# Extensión máxima (diagonal del bbox, en metros) de una línea según su tipo.
# CABA mide ~20 km en diagonal; la calle común más larga ronda los 8,5 km.
EXTENSION_MAX_M = {
    "calle": 9_000,
    "avenida": 10_000,
    "autopista": 10_000,
    "paseo": 3_000,
}
EXTENSION_MAX_OTROS_M = 2_000  # pasajes, senderos, puentes, túneles
# Avenidas que de verdad cruzan media Ciudad: tope propio, no exención total,
# para que un tramo homónimo pegado igual salte.
EXCEPCIONES_EXTENSION_M = {
    "general paz|avenida": 21_000,
    "rivadavia|avenida": 16_000,
    "juan b justo|avenida": 12_500,
    "del libertador|avenida": 12_000,
    # Recorre los cuatro diques de Puerto Madero (~2,5 km).
    "juana manuela gorriti|sendero peatonal": 3_000,
}


def cargar(nombre):
    with open(DATA_DIR / nombre, encoding="utf-8") as f:
        return json.load(f)


def extension_m(geometria):
    """Diagonal en metros del bbox de una LineString/MultiLineString."""
    coords = geometria.get("coordinates") or []
    if geometria.get("type") == "LineString":
        coords = [coords]
    puntos = [c for parte in coords for c in parte]
    if not puntos:
        return 0.0
    lons = [c[0] for c in puntos]
    lats = [c[1] for c in puntos]
    lat_media = (min(lats) + max(lats)) / 2
    dx = (max(lons) - min(lons)) * 111_320 * math.cos(math.radians(lat_media))
    dy = (max(lats) - min(lats)) * 110_950
    return math.hypot(dx, dy)


def paleta(texto, nombre):
    """{categoría: color} de una constante de colores de un .js."""
    bloque = re.search(r"const " + nombre + r" = \{(.*?)\};", texto, re.S)
    return dict(re.findall(r'"([^"]+)":\s*"(#[0-9a-f]{6})"', bloque.group(1))) if bloque else None


def main():
    calles = cargar("calles.json")
    cache = cargar("geo_cache.json")
    fotos = cargar("fotos.json")

    problemas = 0

    # ---- 0. calles.json es exactamente lo que genera el Excel ----
    import build_data
    registros, avisos = build_data.generar()
    if avisos:
        problemas += len(avisos)
        print(f"[FALLA] {len(avisos)} fila(s) de calleando.xlsx para corregir:")
        for a in avisos:
            print(f"    - {a}")
    # Los finales de línea no cuentan: dependen del checkout, no de los datos.
    en_disco = (DATA_DIR / "calles.json").read_bytes().replace(b"\r\n", b"\n")
    if en_disco != build_data.serializar(registros).replace(b"\r\n", b"\n"):
        problemas += 1
        print("[FALLA] data/calles.json no coincide con lo que genera calleando.xlsx:")
        del_excel = {r["id"]: r for r in registros}
        del_json = {c["id"]: c for c in calles}
        detalle = [f"solo en el Excel: {i}" for i in del_excel if i not in del_json]
        detalle += [f"solo en calles.json: {i}" for i in del_json if i not in del_excel]
        for i, r in del_excel.items():
            campos = [k for k in r if i in del_json and del_json[i].get(k) != r[k]]
            if campos:
                detalle.append(f"{i}: difiere {', '.join(campos)}")
        for d in detalle[:20] or ["mismos datos, pero cambia el orden o el formato"]:
            print(f"    - {d}")
        if len(detalle) > 20:
            print(f"    … y {len(detalle) - 20} más")
        print("      Los datos se editan solo en calleando.xlsx. Si el cambio está en el")
        print("      Excel, correr: python build_data.py. Si se hizo a mano en calles.json,")
        print("      pasarlo primero al Excel: build_data.py lo pisa.")
    elif not avisos:
        print("[OK] calles.json coincide con lo que genera calleando.xlsx.")

    # ---- 1. ids duplicados en calles.json ----
    conteo_ids = Counter(c["id"] for c in calles)
    duplicados = [id_ for id_, n in conteo_ids.items() if n > 1]
    if duplicados:
        problemas += len(duplicados)
        print(f"[FALLA] {len(duplicados)} id(s) duplicados en calles.json:")
        for id_ in duplicados:
            print(f"    - {id_}  (x{conteo_ids[id_]})")
    else:
        print("[OK] Sin ids duplicados en calles.json.")

    # ---- 2. campos obligatorios faltantes ----
    incompletas = []
    for c in calles:
        faltantes = [campo for campo in CAMPOS_OBLIGATORIOS if not c.get(campo)]
        if faltantes:
            incompletas.append((c.get("id", "<sin id>"), faltantes))
    if incompletas:
        problemas += len(incompletas)
        print(f"[FALLA] {len(incompletas)} entrada(s) con campos vacíos/faltantes:")
        for id_, faltantes in incompletas:
            print(f"    - {id_}: falta {', '.join(faltantes)}")
    else:
        print("[OK] Todas las entradas tienen los campos obligatorios.")

    # ---- 3. huérfanos en geo_cache.json ----
    ids_calles = {c["id"] for c in calles}
    huerfanos_cache = sorted(k for k in cache if k not in ids_calles)
    if huerfanos_cache:
        problemas += len(huerfanos_cache)
        print(f"[FALLA] {len(huerfanos_cache)} entrada(s) huérfanas en geo_cache.json:")
        for k in huerfanos_cache:
            print(f"    - {k}")
    else:
        print("[OK] Sin huérfanos en geo_cache.json.")

    # ---- 4. huérfanos en fotos.json ----
    claves_calles = {c["clave"] for c in calles}
    huerfanos_fotos = []
    for k in fotos:
        if "|" in k:
            # override puntual por id ("clave|tipo")
            if k not in ids_calles:
                huerfanos_fotos.append(k)
        elif k not in claves_calles:
            huerfanos_fotos.append(k)
    huerfanos_fotos.sort()
    if huerfanos_fotos:
        problemas += len(huerfanos_fotos)
        print(f"[FALLA] {len(huerfanos_fotos)} entrada(s) huérfanas en fotos.json:")
        for k in huerfanos_fotos:
            print(f"    - {k}")
    else:
        print("[OK] Sin huérfanos en fotos.json.")

    # ---- 5. líneas demasiado largas para su tipo ----
    largas = []
    for id_, entry in cache.items():
        geo = entry.get("geometry") or {}
        if entry.get("tipo") != "line" or geo.get("type") not in ("LineString", "MultiLineString"):
            continue
        tipo = id_.rsplit("|", 1)[-1]
        tope = EXCEPCIONES_EXTENSION_M.get(id_, EXTENSION_MAX_M.get(tipo, EXTENSION_MAX_OTROS_M))
        ext = extension_m(geo)
        if ext > tope:
            largas.append((id_, ext, tope, entry.get("source", "")))
    if largas:
        problemas += len(largas)
        print(f"[FALLA] {len(largas)} línea(s) más extensas de lo razonable para su tipo "
              f"(¿tramo de una calle homónima?):")
        for id_, ext, tope, source in sorted(largas, key=lambda x: -x[1]):
            print(f"    - {id_}: {ext / 1000:.1f} km (tope {tope / 1000:.1f} km) [{source}]")
        print("      Revisar con: python auditar_lineas.py")
    else:
        print("[OK] Ninguna línea supera la extensión máxima de su tipo.")

    # ---- 6. data/min/ al día con los fuentes ----
    import generar_min
    esperado = generar_min.construir()
    viejos = []
    for clave, contenido in esperado.items():
        ruta = generar_min.MIN / generar_min.ARCHIVOS[clave]
        if not ruta.exists() or ruta.read_bytes() != contenido:
            viejos.append(f"data/min/{generar_min.ARCHIVOS[clave]}")
    versiones = {k: generar_min.hash_corto(v) for k, v in esperado.items()}
    if generar_min.version_en_script() != generar_min.linea_version(versiones):
        viejos.append("script.js (DATA_VERSION)")
    if viejos:
        problemas += len(viejos)
        print(f"[FALLA] data/min/ desactualizado respecto de los fuentes de data/:")
        for v in viejos:
            print(f"    - {v}")
        print("      Regenerar con: python generar_min.py")
    else:
        print("[OK] data/min/ y DATA_VERSION al día con los fuentes.")

    # ---- 7. ?v= de script.js y styles.css en index.html ----
    texto_index = generar_min.INDEX_HTML.read_bytes().decode("utf-8")
    if generar_min.index_con_versiones(texto_index) != texto_index:
        problemas += 1
        print("[FALLA] index.html carga " + " / ".join(generar_min.ASSETS) +
              " con un ?v= que no es el hash de su contenido actual")
        print("      (los navegadores podrían seguir usando la versión vieja).")
        print("      Regenerar con: python generar_min.py")
    else:
        print("[OK] ?v= de " + " y ".join(generar_min.ASSETS) + " en index.html al día.")

    # ---- 8. colores de api/_calle.js iguales a los de script.js ----
    texto_api = (generar_min.RAIZ / "api" / "_calle.js").read_text(encoding="utf-8")
    texto_script = generar_min.SCRIPT_JS.read_text(encoding="utf-8")
    distintas = [p for p in ("COLORES_CATEGORIA", "COLORES_CATEGORIA_TEXTO")
                 if paleta(texto_api, p) != paleta(texto_script, p)]
    if distintas:
        problemas += len(distintas)
        print(f"[FALLA] {' y '.join(distintas)}: api/_calle.js no coincide con script.js.")
    else:
        print("[OK] Colores de api/_calle.js iguales a los de script.js.")

    # ---- 9. api/_geometrias.json al día con geo_cache.json ----
    ruta = generar_min.GEO_API
    if not ruta.exists() or ruta.read_bytes() != generar_min.construir_api():
        problemas += 1
        print("[FALLA] api/_geometrias.json (mapa de la vista previa) desactualizado.")
        print("      Regenerar con: python generar_min.py")
    else:
        print("[OK] api/_geometrias.json al día con los fuentes.")

    print()
    print(f"Total: {len(calles)} calles, {len(cache)} geometrías, {len(fotos)} fotos.")
    if problemas:
        print(f"\n{problemas} problema(s) encontrados.")
        return 1
    print("\nTodo consistente.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
