"""
auditar_lineas.py — Busca en geo_cache.json líneas con tramos de calles homónimas.

La descarga masiva de Overpass (source "overpass-bulk") unió por nombre todos
los ways que se llaman igual, así que una calle corta de Barracas puede traer
pegado un tramo de 80 m de otra "Ituzaingó" en Vicente López. En el mapa eso
se nota al buscarla: el bbox abarca las dos y el zoom se va al Conurbano.

Para cada entrada de tipo "line" calcula:
  - largo_m:          suma del largo de todas las partes.
  - extension_m:      diagonal del bbox (lo que ve el usuario al hacer zoom).
  - partes:           cantidad de LineStrings.
  - partes_fuera / fuera_m: partes (y metros) fuera del contorno de CABA
                      (unión de barrios.geojson con un buffer de BUFFER_CABA_M).
  - grupos:           componentes conexas si se consideran unidas las partes a
                      menos de DIST_GRUPO_M entre sí.
  - pct_principal:    qué fracción del largo (dentro de CABA) está en el grupo
                      más largo.
  - extension_principal_m: diagonal del bbox del grupo principal.
  - sobra_m:          extension_m - extension_principal_m. Es lo que "estira"
                      el zoom la parte que no es el grupo principal.
  - lejanos / lejanos_m: grupos secundarios (y sus metros) que parecen de una
                      calle homónima: a más de HOMONIMO_DIST_M del grupo
                      principal Y a más de HOMONIMO_DESVIO_M de su eje. Las
                      calles reales cortadas por un parque o una autopista
                      (Cafayate, Bolivia, Bacacay) quedan alineadas con el eje
                      aunque el hueco sea grande; los homónimos no.
  - accion:           qué haría limpiar_homonimas.py: "limpiar" (overpass-bulk
                      con tramos fuera de CABA o lejanos), "revisar" (lo mismo
                      pero con source manual/fix/override: no se toca), o "".
  - sospecha:         sobra_m + 5 * fuera_m. El orden del CSV.

No modifica nada. Salida: data/auditoria_lineas.csv, ordenado por sospecha.

Uso:
    python auditar_lineas.py           # CSV + top 20 por consola
    python auditar_lineas.py --top 50
"""

import csv
import json
import math
import sys
from pathlib import Path

import numpy as np

from shapely.geometry import LineString, MultiLineString, shape
from shapely.ops import transform, unary_union
from shapely.strtree import STRtree

BASE = Path(__file__).parent
GEO_CACHE = BASE / "data" / "geo_cache.json"
BARRIOS = BASE / "data" / "barrios.geojson"
SALIDA = BASE / "data" / "auditoria_lineas.csv"

BUFFER_CABA_M = 50    # tolerancia del contorno (calles que corren por el borde)
DIST_GRUPO_M = 300    # partes más cerca que esto se consideran conectadas
HOMONIMO_DIST_M = 4000    # grupo secundario a más de esto del principal...
HOMONIMO_DESVIO_M = 3000  # ...y a más de esto de su eje: calle homónima

SOURCE_LIMPIABLE = "overpass-bulk"   # solo esta se toca; el resto es curado
TIPOS_EXENTOS = {"puente"}           # los puentes del Riachuelo salen de CABA

# Proyección local equirectangular: a esta escala el error es despreciable.
LAT0 = -34.61
M_POR_GRADO_LAT = 110_950
M_POR_GRADO_LON = 111_320 * math.cos(math.radians(LAT0))


def a_metros(geom):
    return transform(lambda x, y, z=None: (x * M_POR_GRADO_LON, y * M_POR_GRADO_LAT), geom)


def a_grados(geom):
    return transform(lambda x, y, z=None: (x / M_POR_GRADO_LON, y / M_POR_GRADO_LAT), geom)


def cargar_contorno_caba():
    """Unión de los barrios con un buffer de BUFFER_CABA_M, en metros."""
    with BARRIOS.open(encoding="utf-8") as f:
        data = json.load(f)
    union = unary_union([a_metros(shape(f["geometry"])) for f in data["features"]])
    return union.buffer(BUFFER_CABA_M)


def partes_de(entry):
    """Lista de partes (listas de [lon, lat]) de una entrada de línea, o None."""
    geo = entry.get("geometry") or {}
    if geo.get("type") == "LineString":
        return [geo["coordinates"]]
    if geo.get("type") == "MultiLineString":
        return list(geo["coordinates"])
    return None


def linea_m(coords):
    if len(coords) < 2:
        return None
    return a_metros(LineString(coords))


def diagonal_m(lineas):
    """Diagonal del bbox de un conjunto de geometrías ya en metros."""
    lineas = [l for l in lineas if l is not None and not l.is_empty]
    if not lineas:
        return 0.0
    minx = min(l.bounds[0] for l in lineas)
    miny = min(l.bounds[1] for l in lineas)
    maxx = max(l.bounds[2] for l in lineas)
    maxy = max(l.bounds[3] for l in lineas)
    return math.hypot(maxx - minx, maxy - miny)


def agrupar(lineas, dist=DIST_GRUPO_M):
    """Componentes conexas (union-find) de líneas a menos de `dist` metros.

    Devuelve una lista de listas de índices, el grupo más largo primero.
    """
    n = len(lineas)
    padre = list(range(n))

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    arbol = STRtree(lineas)
    for i, li in enumerate(lineas):
        for j in arbol.query(li, predicate="dwithin", distance=dist):
            j = int(j)
            if j > i:
                ri, rj = raiz(i), raiz(j)
                if ri != rj:
                    padre[rj] = ri

    grupos = {}
    for i in range(n):
        grupos.setdefault(raiz(i), []).append(i)
    return sorted(grupos.values(), key=lambda g: -sum(lineas[i].length for i in g))


def recortar(linea_m_, contorno):
    """Partes de una línea (en metros) que caen dentro del contorno."""
    if contorno.contains(linea_m_):
        return [linea_m_]
    inter = linea_m_.intersection(contorno)
    if inter.is_empty:
        return []
    geoms = getattr(inter, "geoms", [inter])
    out = []
    for g in geoms:
        if isinstance(g, LineString) and g.length > 0:
            out.append(g)
        elif isinstance(g, MultiLineString):
            out.extend(x for x in g.geoms if x.length > 0)
    return out


def eje_principal(lineas):
    """(centro, versor) de la recta que mejor ajusta los vértices (PCA)."""
    pts = np.array([c[:2] for l in lineas for c in l.coords])
    centro = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - centro, full_matrices=False)
    return centro, vt[0]


def desvio_del_eje(geom, centro, versor):
    """Distancia perpendicular del centroide de geom a la recta del eje."""
    d = np.array(geom.centroid.coords[0]) - centro
    return abs(d[0] * versor[1] - d[1] * versor[0])


def analizar(entry, contorno):
    """Recorta y agrupa una entrada de línea. None si no es una línea medible.

    Devuelve un dict con:
      partes:   [(coords_originales, LineString en metros)] de las partes válidas
      dentro:   [LineString en metros] recortadas al contorno, con
      origen:   origen[k] = índice en `partes` del que sale dentro[k]
      grupos:   listas de índices de `dentro`, el más largo primero
      lejanos:  índices de `grupos` que parecen de una calle homónima
      fuera_m, partes_fuera
    """
    partes = []
    for p in partes_de(entry) or []:
        l = linea_m(p)
        if l is not None:
            partes.append((p, l))
    if not partes:
        return None

    exento = entry.get("_tipo_odonimo") in TIPOS_EXENTOS
    dentro, origen = [], []
    fuera_m, partes_fuera = 0.0, 0
    for idx, (_, l) in enumerate(partes):
        rec = [l] if exento else recortar(l, contorno)
        largo_dentro = sum(r.length for r in rec)
        if largo_dentro < l.length - 0.5:
            partes_fuera += 1
            fuera_m += l.length - largo_dentro
        dentro.extend(rec)
        origen.extend([idx] * len(rec))

    grupos = agrupar(dentro) if dentro else []
    lejanos = []
    if len(grupos) > 1:
        principal = [dentro[i] for i in grupos[0]]
        union_principal = unary_union(principal)
        centro, versor = eje_principal(principal)
        for gi, g in enumerate(grupos[1:], start=1):
            sec = unary_union([dentro[i] for i in g])
            if (sec.distance(union_principal) > HOMONIMO_DIST_M
                    and desvio_del_eje(sec, centro, versor) > HOMONIMO_DESVIO_M):
                lejanos.append(gi)

    return {
        "partes": partes, "dentro": dentro, "origen": origen, "grupos": grupos,
        "lejanos": lejanos, "fuera_m": fuera_m, "partes_fuera": partes_fuera,
    }


def accion_para(entry, a):
    if a is None or (a["fuera_m"] <= 0 and not a["lejanos"]):
        return ""
    return "limpiar" if entry.get("source") == SOURCE_LIMPIABLE else "revisar"


def auditar_entrada(clave, entry, contorno):
    entry = dict(entry, _tipo_odonimo=clave.split("|")[-1])
    a = analizar(entry, contorno)
    if a is None:
        return None
    lineas = [l for _, l in a["partes"]]
    dentro, grupos = a["dentro"], a["grupos"]

    largo = sum(l.length for l in lineas)
    extension = diagonal_m(lineas)
    if grupos:
        principal = [dentro[i] for i in grupos[0]]
        largo_dentro = sum(l.length for l in dentro)
        pct_principal = sum(l.length for l in principal) / largo_dentro if largo_dentro else 0.0
        ext_principal = diagonal_m(principal)
    else:
        pct_principal, ext_principal = 0.0, 0.0
    lejanos_m = sum(dentro[i].length for gi in a["lejanos"] for i in grupos[gi])

    sobra = max(0.0, extension - ext_principal)
    return {
        "clave": clave,
        "source": entry.get("source", ""),
        "largo_m": round(largo),
        "extension_m": round(extension),
        "partes": len(lineas),
        "partes_fuera": a["partes_fuera"],
        "fuera_m": round(a["fuera_m"]),
        "grupos": len(grupos),
        "pct_principal": round(pct_principal, 3),
        "extension_principal_m": round(ext_principal),
        "lejanos": len(a["lejanos"]),
        "lejanos_m": round(lejanos_m),
        "accion": accion_para(entry, a),
        "sobra_m": round(sobra),
        "sospecha": round(sobra + 5 * a["fuera_m"]),
    }


def auditar(cache, contorno):
    filas = []
    for clave, entry in cache.items():
        if entry.get("tipo") != "line":
            continue
        fila = auditar_entrada(clave, entry, contorno)
        if fila:
            filas.append(fila)
    filas.sort(key=lambda f: -f["sospecha"])
    return filas


def main():
    top = 20
    if "--top" in sys.argv:
        top = int(sys.argv[sys.argv.index("--top") + 1])

    with GEO_CACHE.open(encoding="utf-8") as f:
        cache = json.load(f)
    contorno = cargar_contorno_caba()
    filas = auditar(cache, contorno)

    with SALIDA.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0].keys()))
        w.writeheader()
        w.writerows(filas)

    sospechosas = [f for f in filas if f["sospecha"] > 0]
    acciones = {a: sum(1 for f in filas if f["accion"] == a) for a in ("limpiar", "revisar")}
    print(f"{len(filas)} líneas auditadas, {len(sospechosas)} con sospecha > 0.")
    print(f"Para limpiar (overpass-bulk): {acciones['limpiar']}.  "
          f"Para revisar a mano (curadas): {acciones['revisar']}.")
    print(f"CSV: {SALIDA.relative_to(BASE)}\n")
    cols = ("clave", "source", "largo_m", "extension_m", "partes", "fuera_m",
            "grupos", "pct_principal", "lejanos_m", "accion", "sospecha")
    print("  ".join(cols))
    for fila in filas[:top]:
        print("  ".join(str(fila[c]) for c in cols))


if __name__ == "__main__":
    main()
