"""
asignar_barrios.py — Asigna cada odónimo del cache a los barrios de CABA que ocupa.

Para cada entrada de geo_cache.json (clave "clave|tipo"):
  - Líneas: todos los barrios que atraviesa. Se mide cuánto de la calle cae en
    cada barrio y se descartan los barrios donde cae menos de MIN_TRAMO_M
    metros (las que solo tocan el borde o lo cruzan en la esquina).
  - Puntos: el barrio que contiene el punto.
  - Áreas (plazas o parques con polígono, los propios barrios): los barrios
    con los que se superpone al menos MIN_SUPERPOSICION de su superficie.
Cada lista va ordenada de mayor a menor según cuánto cae en cada barrio.

La medición de líneas se hace sobre la calle engrosada BUFFER_M metros a cada
lado y no sobre la línea pura: las avenidas que hacen de límite entre dos
barrios (Rivadavia, Juan B. Justo...) corren por el borde mismo de los
polígonos, y con la línea pura un desfase de un par de metros entre OSM y el
polígono oficial las tiraría al azar de un lado u otro. Engrosada, el ancho se
reparte entre los dos barrios y cuenta en ambos, que es lo que corresponde.

Los nombres salen de `nombre_oficial` en barrios.geojson (con tildes y el
nombre completo: "La Paternal", "Villa General Mitre"), el mismo que muestra
el ranking de script.js.

Salida:
  data/calle_barrios.json   { "clave|tipo": ["Barrio con más", "otro", ...], ... }

Uso:
  python asignar_barrios.py
  python asignar_barrios.py --mostrar "san martin|avenida" "rivadavia|avenida"
"""

import json
import math
import sys
from pathlib import Path

from shapely.geometry import Point, shape
from shapely.ops import transform
from shapely.strtree import STRtree

BASE = Path(__file__).parent
GEO_CACHE = BASE / "data" / "geo_cache.json"
BARRIOS_GEOJSON = BASE / "data" / "barrios.geojson"
OUTPUT = BASE / "data" / "calle_barrios.json"

MIN_TRAMO_M = 50          # tramo mínimo de una línea dentro de un barrio
BUFFER_M = 15             # engrosado de las líneas a cada lado
MIN_SUPERPOSICION = 0.10  # fracción mínima de un área dentro de un barrio
MAX_DIST_PUNTO_M = 500    # punto fuera de todo barrio: el más cercano hasta acá

# Proyección local equirectangular centrada en CABA: grados -> metros.
# En una ciudad de ~20 km el error es despreciable frente a los umbrales.
LAT0 = -34.61
M_POR_GRADO_LAT = 110_950
M_POR_GRADO_LON = 111_320 * math.cos(math.radians(LAT0))


def a_metros(geom):
    return transform(lambda x, y, z=None: (x * M_POR_GRADO_LON, y * M_POR_GRADO_LAT), geom)


def geometria_entrada(entry):
    """Devuelve (modo, geometría en metros) con modo 'linea', 'area' o 'punto'."""
    geo = entry.get("geometry")
    if geo and geo.get("type") in ("LineString", "MultiLineString"):
        return "linea", a_metros(shape(geo))
    if geo and geo.get("type") in ("Polygon", "MultiPolygon"):
        g = shape(geo)
        if not g.is_valid:
            g = g.buffer(0)
        return "area", a_metros(g)
    if geo and geo.get("type") == "Point":
        return "punto", a_metros(shape(geo))
    if "center" in entry:
        lat, lon = entry["center"]  # center está como [lat, lon]
        return "punto", a_metros(Point(lon, lat))
    if len(entry.get("bbox") or []) == 4:
        latMin, latMax, lonMin, lonMax = entry["bbox"]
        return "punto", a_metros(Point((lonMin + lonMax) / 2, (latMin + latMax) / 2))
    return None, None


def asignar(modo, geom, polys, arbol):
    """Lista de (barrio, medida) ordenada de mayor a menor."""
    if modo == "punto":
        for i in arbol.query(geom):
            nombre, poly = polys[i]
            if poly.contains(geom):
                return [(nombre, 1.0)]
        # Fuera de todo polígono (costanera, borde con la Provincia): el más cercano.
        i = arbol.nearest(geom)
        nombre, poly = polys[i]
        if poly.distance(geom) <= MAX_DIST_PUNTO_M:
            return [(nombre, 1.0)]
        return []

    if modo == "linea":
        figura = geom.buffer(BUFFER_M, cap_style="flat")
        minimo = MIN_TRAMO_M * 2 * BUFFER_M  # área equivalente a 50 m de calle
        medida = lambda inter: inter.area / (2 * BUFFER_M)  # en metros de calle
    else:  # area
        figura = geom
        minimo = MIN_SUPERPOSICION * geom.area
        medida = lambda inter: inter.area / geom.area if geom.area else 0

    partes = []
    for i in arbol.query(figura):
        nombre, poly = polys[i]
        inter = figura.intersection(poly)
        if inter.is_empty:
            continue
        a = inter.area
        if a > 0:
            partes.append((nombre, a, medida(inter)))
    if not partes:
        return []
    partes.sort(key=lambda p: -p[1])
    elegidas = [(n, m) for n, a, m in partes if a >= minimo]
    # Una calle de menos de 50 m (o una plaza repartida en muchos barrios)
    # no pasa el umbral en ninguno: queda en el que más tiene.
    return elegidas or [(partes[0][0], partes[0][2])]


def main():
    with GEO_CACHE.open(encoding="utf-8") as f:
        cache = json.load(f)
    with BARRIOS_GEOJSON.open(encoding="utf-8") as f:
        barrios = json.load(f)

    polys = []
    for feat in barrios["features"]:
        props = feat["properties"]
        nombre = (props.get("nombre_oficial") or props["nombre"]).strip()
        polys.append((nombre, a_metros(shape(feat["geometry"]))))
    arbol = STRtree([p for _, p in polys])
    print(f"Barrios cargados: {len(polys)}")

    mostrar = sys.argv[sys.argv.index("--mostrar") + 1:] if "--mostrar" in sys.argv else None

    asignaciones = {}
    detalle = {}
    sin_barrio = []
    for clave, entry in cache.items():
        modo, geom = geometria_entrada(entry)
        lista = asignar(modo, geom, polys, arbol) if geom is not None else []
        if lista:
            asignaciones[clave] = [n for n, _ in lista]
            detalle[clave] = (modo, lista)
        else:
            sin_barrio.append(clave)

    if mostrar:
        for k in mostrar:
            modo, lista = detalle.get(k, ("?", []))
            unidad = "m" if modo == "linea" else ("%" if modo == "area" else "")
            partes = ", ".join(
                f"{n} ({m:.0f} m)" if unidad == "m" else f"{n} ({m:.0%})" if unidad == "%" else n
                for n, m in lista
            )
            print(f"{k} [{modo}]: {partes or 'sin barrio'}")
        return

    # Una clave por línea: un borrado masivo salta a la vista en el diff.
    lineas = [
        f"  {json.dumps(k, ensure_ascii=False)}: {json.dumps(v, ensure_ascii=False)}"
        for k, v in sorted(asignaciones.items())
    ]
    OUTPUT.write_text("{\n" + ",\n".join(lineas) + "\n}\n", encoding="utf-8")

    por_barrio = {}
    for lista in asignaciones.values():
        for n in lista:
            por_barrio[n] = por_barrio.get(n, 0) + 1
    multi = sum(1 for v in asignaciones.values() if len(v) > 1)

    print(f"Entradas asignadas: {len(asignaciones)} ({multi} en más de un barrio)")
    print(f"Pertenencias en total: {sum(por_barrio.values())}")
    print(f"Sin barrio: {len(sin_barrio)}")
    for k in sin_barrio:
        print(f"  {k}")
    print()
    print("Top 10 barrios con más entradas:")
    for n, c in sorted(por_barrio.items(), key=lambda x: -x[1])[:10]:
        print(f"  {n:25s} {c}")
    vacios = sorted({n for n, _ in polys} - set(por_barrio))
    if vacios:
        print("\nBarrios sin entradas:", ", ".join(vacios))


if __name__ == "__main__":
    main()
