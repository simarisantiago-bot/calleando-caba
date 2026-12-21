"""
limpiar_homonimas.py — Saca de geo_cache.json los tramos de calles homónimas.

Paso aparte y acotado: NO regenera el caché (geocode_all.py desde cero pisaría
los ~1200 arreglos manual / fix-* / override). Solo toca entradas de tipo
"line" con source exactamente "overpass-bulk" que auditar_lineas.py marca con
accion "limpiar", y en cada una:

  1. Recorta las partes al contorno de CABA (barrios.geojson + 50 m).
  2. Agrupa las partes a menos de 300 m entre sí.
  3. Descarta los grupos secundarios lejanos y desalineados del principal
     (homónimos). Los tramos alineados se quedan aunque estén separados:
     muchas calles reales del sur están cortadas por parques o autopistas.
  4. Recalcula el bbox ([lat_min, lat_max, lon_min, lon_max]).

Las partes que no hubo que recortar conservan sus coordenadas originales.
Las entradas curadas que aparecen como sospechosas solo se listan.

Uso:
    python limpiar_homonimas.py            # informe, no escribe
    python limpiar_homonimas.py --aplicar  # escribe geo_cache.json
Después de aplicar: python asignar_barrios.py
"""

import json
import sys

from auditar_lineas import (
    GEO_CACHE, a_grados, accion_para, analizar, cargar_contorno_caba,
)

MARCA = "homonimas-recortadas"


def coords_de(linea_grados):
    return [[round(x, 7), round(y, 7)] for x, y in linea_grados.coords]


def bbox_de(partes):
    lons = [c[0] for p in partes for c in p]
    lats = [c[1] for p in partes for c in p]
    return [min(lats), max(lats), min(lons), max(lons)]


def limpiar(entry, a):
    """Nueva entrada con solo las partes que se quedan."""
    descartados = set(a["lejanos"])
    nuevas = []
    for gi, grupo in enumerate(a["grupos"]):
        if gi in descartados:
            continue
        for k in sorted(grupo):
            original, linea_m_ = a["partes"][a["origen"][k]]
            if a["dentro"][k] is linea_m_:
                nuevas.append(original)          # entera adentro: intacta
            else:
                nuevas.append(coords_de(a_grados(a["dentro"][k])))
    nueva = dict(entry)
    nueva["geometry"] = {"type": "MultiLineString", "coordinates": nuevas}
    nueva["bbox"] = bbox_de(nuevas)
    nueva["recorte"] = MARCA
    return nueva


def main():
    aplicar = "--aplicar" in sys.argv
    with GEO_CACHE.open(encoding="utf-8") as f:
        cache = json.load(f)
    contorno = cargar_contorno_caba()

    limpiadas, revisar = [], []
    for clave, entry in cache.items():
        if entry.get("tipo") != "line":
            continue
        a = analizar(dict(entry, _tipo_odonimo=clave.split("|")[-1]), contorno)
        accion = accion_para(entry, a)
        if accion == "revisar":
            revisar.append((clave, entry.get("source"), round(a["fuera_m"]),
                            len(a["lejanos"])))
        elif accion == "limpiar":
            nueva = limpiar(entry, a)
            limpiadas.append((clave, entry, nueva))

    print(f"Para limpiar (overpass-bulk): {len(limpiadas)}\n")
    for clave, vieja, nueva in limpiadas:
        nv = len(nueva["geometry"]["coordinates"])
        vv = len(vieja["geometry"]["coordinates"]) if vieja["geometry"]["type"] == "MultiLineString" else 1
        print(f"  {clave}")
        print(f"    partes {vv} -> {nv}")
        print(f"    bbox antes   {vieja['bbox']}")
        print(f"    bbox después {nueva['bbox']}")

    print(f"\nCuradas sospechosas, NO se tocan ({len(revisar)}):")
    for clave, source, fuera, lejanos in revisar:
        print(f"  {clave}  [{source}]  fuera de CABA: {fuera} m, grupos lejanos: {lejanos}")

    if not aplicar:
        print("\nModo informe. Para escribir: python limpiar_homonimas.py --aplicar")
        return
    for clave, _, nueva in limpiadas:
        cache[clave] = nueva
    tmp = GEO_CACHE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=True, indent=2), encoding="utf-8")
    tmp.replace(GEO_CACHE)
    print(f"\nEscrito {GEO_CACHE.name}: {len(limpiadas)} entradas limpiadas.")
    print("Ahora: python asignar_barrios.py")


if __name__ == "__main__":
    main()
