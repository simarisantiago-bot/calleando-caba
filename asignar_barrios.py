"""
asignar_barrios.py — Asigna cada odónimo con geometría a un barrio de CABA.

Para cada entrada de geo_cache.json cuyo id siga existiendo en calles.json:
  - Si es un barrio ('barrio_oficial'), usa ese nombre directamente.
  - Si tiene 'geometry', testea el punto DE LA GEOMETRÍA más cercano al centro
    del bbox. El centro del bbox a secas no alcanza: en una calle curva o en L
    cae en un barrio por el que la calle no pasa (Av. Corrientes daba Recoleta).
  - Si no, testea 'center' ([lat, lon]) o el centro del bbox
    ([latMin, latMax, lonMin, lonMax]).
Hace point-in-polygon contra los 48 polígonos de barrios.geojson. Si el punto
cae apenas afuera (bbox de una calle curva, borde del Riachuelo), toma el barrio
más cercano siempre que esté a menos de ~500 m.

Salida:
  data/calle_barrios.json  { "san martin|avenida": "San Nicolás", ... }

La clave es el id "clave|tipo", igual que en geo_cache.json: dos odónimos con
la misma clave y distinto tipo (la calle y la avenida San Martín) pueden estar
en barrios distintos.

Los nombres de barrio se cruzan SIN tildes (barrios.geojson viene sin ellas:
"Agronomia", "Velez Sarsfield") pero se guardan con el nombre para mostrar
(NOMBRES_PARA_MOSTRAR: tildes, "La Paternal", "Villa General Mitre").
script.js cruza contra los polígonos normalizando, y para los que no son solo
una cuestión de tildes tiene su propia tabla (ALIAS_BARRIOS): si se agrega uno
de esos acá, hay que agregarlo también allá.

Uso:
    python asignar_barrios.py
"""

import json
import unicodedata
from collections import Counter
from pathlib import Path

from shapely.geometry import Point, shape
from shapely.ops import nearest_points

BASE = Path(__file__).parent
CALLES_JSON = BASE / "data" / "calles.json"
GEO_CACHE = BASE / "data" / "geo_cache.json"
BARRIOS_GEOJSON = BASE / "data" / "barrios.geojson"
OUTPUT = BASE / "data" / "calle_barrios.json"

# Distancia máxima (en grados, ~555 m) para aceptar el barrio más cercano
# cuando el punto cae fuera de todos los polígonos.
DIST_MAX = 0.005

# Nombre para mostrar de los barrios cuyo nombre en barrios.geojson no sirve
# tal cual. Se indexa por el nombre del geojson normalizado; los que no están
# acá se muestran como vienen.
NOMBRES_PARA_MOSTRAR = {
    # tildes
    "agronomia": "Agronomía",
    "constitucion": "Constitución",
    "nunez": "Núñez",
    "san cristobal": "San Cristóbal",
    "san nicolas": "San Nicolás",
    "velez sarsfield": "Vélez Sársfield",
    "villa ortuzar": "Villa Ortúzar",
    "villa pueyrredon": "Villa Pueyrredón",
    # mayúsculas
    "villa del parque": "Villa del Parque",
    # nombre distinto: script.js los cruza con ALIAS_BARRIOS
    "paternal": "La Paternal",
    "villa gral. mitre": "Villa General Mitre",
}


def normalizar(texto):
    """Clave de cruce: sin tildes, minúsculas, espacios colapsados."""
    s = unicodedata.normalize("NFKD", texto)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.lower().split())


def centro_entrada(entry):
    """Devuelve (lon, lat) del punto a testear, o None si no hay coordenadas."""
    if entry.get("geometry") and "bbox" in entry and len(entry["bbox"]) == 4:
        lat_min, lat_max, lon_min, lon_max = entry["bbox"]
        medio = Point((lon_min + lon_max) / 2, (lat_min + lat_max) / 2)
        pt = nearest_points(shape(entry["geometry"]), medio)[0]
        return pt.x, pt.y
    if "center" in entry and len(entry["center"]) == 2:
        lat, lon = entry["center"]
        return lon, lat
    if "bbox" in entry and len(entry["bbox"]) == 4:
        lat_min, lat_max, lon_min, lon_max = entry["bbox"]
        return (lon_min + lon_max) / 2, (lat_min + lat_max) / 2
    return None


def main():
    with CALLES_JSON.open(encoding="utf-8") as f:
        ids_vigentes = {c["id"] for c in json.load(f)}
    with GEO_CACHE.open(encoding="utf-8") as f:
        cache = json.load(f)
    with BARRIOS_GEOJSON.open(encoding="utf-8") as f:
        barrios = json.load(f)


    # (nombre para mostrar, polígono), y normalizado -> nombre para mostrar
    polys = []
    mostrar = {}
    for feat in barrios["features"]:
        crudo = feat["properties"]["nombre"].strip()
        nombre = NOMBRES_PARA_MOSTRAR.get(normalizar(crudo), crudo)
        polys.append((nombre, shape(feat["geometry"])))
        mostrar[normalizar(crudo)] = nombre
    print(f"Barrios cargados: {len(polys)}")

    asignaciones = {}
    sin_barrio = {}           # id -> motivo
    por_barrio = Counter()
    huerfanas = 0
    por_cercania = 0

    for id_, entry in cache.items():
        if id_ not in ids_vigentes:
            huerfanas += 1
            continue

        matched = None
        oficial = entry.get("barrio_oficial")
        if oficial:
            matched = mostrar.get(normalizar(oficial))

        if matched is None:
            cen = centro_entrada(entry)
            if cen is None:
                sin_barrio[id_] = "sin coordenadas en el cache"
                continue
            pt = Point(cen)
            for nombre, poly in polys:
                if poly.contains(pt):
                    matched = nombre
                    break
            if matched is None:
                nombre, poly = min(polys, key=lambda np_: np_[1].distance(pt))
                dist = poly.distance(pt)
                if dist <= DIST_MAX:
                    matched = nombre
                    por_cercania += 1
                else:
                    sin_barrio[id_] = (
                        f"centro a ~{dist * 111:.1f} km del barrio más cercano "
                        f"({nombre}), fuera de CABA"
                    )
                    continue

        asignaciones[id_] = matched
        por_barrio[matched] += 1

    OUTPUT.write_text(
        json.dumps(dict(sorted(asignaciones.items())), ensure_ascii=False, indent=1)
        + "\n",
        encoding="utf-8",
    )

    print(f"Asignadas: {len(asignaciones)} ({por_cercania} por cercanía)")
    print(f"Ignoradas (id que ya no está en calles.json): {huerfanas}")
    print(f"Con geometría pero sin barrio: {len(sin_barrio)}")
    for id_, motivo in sorted(sin_barrio.items()):
        print(f"  {id_}: {motivo}")
    print()
    print("Top 10 barrios con más odónimos:")
    for n, c in por_barrio.most_common(10):
        print(f"  {n:25s} {c}")
    vacios = sorted({n for n, _ in polys} - set(por_barrio))
    if vacios:
        print()
        print("Barrios sin odónimos:", ", ".join(vacios))


if __name__ == "__main__":
    main()
