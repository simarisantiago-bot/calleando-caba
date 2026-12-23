"""
Genera las versiones livianas de los datos que carga el sitio (data/min/).

Los fuentes de data/ NO se tocan: calles.json se edita a mano y geo_cache.json
tiene arreglos manuales. Este script los lee y escribe copias para producción:

  - coordenadas redondeadas a 5 decimales (~1 m),
  - líneas y polígonos simplificados con Douglas-Peucker (tolerancia 0,00002°,
    ~2 m), sin que ninguna parte quede reducida a un punto,
  - sin los campos que el frontend no usa (source, ways, match_osm, letra…),
  - JSON compacto, sin espacios ni saltos de línea.

También arma api/_geometrias.json, que no es para el sitio sino para la imagen
de vista previa de cada calle (api/og.js): qué marcar en el mapa del fondo, con
4 decimales y muy pocos puntos, porque ahí un píxel son unos 40 m.

Además escribe en script.js la constante DATA_VERSION con un hash corto de
cada archivo, que va como ?v= en las URLs para invalidar la caché, y después
pone en index.html el ?v=<hash> de script.js y styles.css (en ese orden: el
hash de script.js incluye la línea DATA_VERSION recién escrita).

Correrlo después de cualquier cambio en data/:
    python generar_min.py
verificar_integridad.py avisa si data/min/ o los ?v= de index.html quedaron
desactualizados. Para refrescar solo los ?v= después de editar script.js o
styles.css sin tocar datos, alcanza con correrlo igual (data/min/ no cambia).
"""

import hashlib
import json
import math
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
DATA = RAIZ / "data"
MIN = DATA / "min"
SCRIPT_JS = RAIZ / "script.js"
INDEX_HTML = RAIZ / "index.html"

# Archivos estáticos que index.html carga con ?v=<hash del contenido>.
ASSETS = ("styles.css", "curiosidades.js", "script.js")

DECIMALES = 5
TOLERANCIA = 0.00002  # grados (~2 m en CABA)

# Campos de cada entrada de geo_cache.json que usa script.js.
CAMPOS_GEO = ("tipo", "geometry", "center", "bbox")
# Campos de cada entrada de calles.json que usa script.js. nombre_original
# solo hace de respaldo si falta nombre_busqueda (ver más abajo).
CAMPOS_CALLE = ("id", "clave", "nombre_busqueda", "categoria", "tipo", "descripcion")
# Propiedades de los barrios que usa script.js (nombreBarrioFeature).
PROPS_BARRIO = ("nombre", "nombre_oficial")

# Archivo fuente -> nombre de salida (también es la clave de DATA_VERSION).
ARCHIVOS = {
    "calles": "calles.json",
    "geo": "geo_cache.json",
    "barrios": "barrios.geojson",
    "calle_barrios": "calle_barrios.json",
    "curiosidades": "curiosidades.json",
    "fotos": "fotos.json",
}

# --- Geometrías de la vista previa (api/_geometrias.json) ---
GEO_API = RAIZ / "api" / "_geometrias.json"
DECIMALES_API = 4
TOLERANCIA_API = 0.0002  # grados (~20 m, medio píxel de la imagen)
# Lo que mide menos que esto en la imagen (~500 m) va como punto: de otro modo
# sería una mancha que no se ve en un celular.
MINIMO_PX = 12

# Lienzo del SVG del mapa que dibuja generar_og.py (la plantilla lo usa igual).
MAPA_ANCHO, MAPA_ALTO, MAPA_MARGEN = 720, 710, 20
# Dónde y a qué escala va ese lienzo en api/_fondo.png. Después de cambiarlo
# hay que correr generar_min.py y generar_og.py: si no, los trazos se corren.
FONDO_IZQUIERDA, FONDO_ARRIBA, FONDO_ESCALA = 690, 46, 0.745

RE_VERSION = re.compile(r"const DATA_VERSION = \{[^\n]*?\};")


def _re_asset(nombre):
    """El atributo href/src que carga `nombre` en index.html, con o sin ?v=."""
    return re.compile(r'((?:href|src)=")' + re.escape(nombre) + r'(?:\?v=[0-9a-f]*)?(")')


# ---------------------------------------------------------------------------
# Geometría
# ---------------------------------------------------------------------------

def _dist_seg(p, a, b):
    """Distancia (en grados, plano) del punto p al segmento a-b."""
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _dp(pts, tol):
    """Douglas-Peucker iterativo. Conserva siempre el primer y el último punto."""
    n = len(pts)
    if n < 3:
        return list(pts)
    keep = [False] * n
    keep[0] = keep[-1] = True
    pila = [(0, n - 1)]
    while pila:
        i, j = pila.pop()
        dmax, idx = -1.0, -1
        for k in range(i + 1, j):
            d = _dist_seg(pts[k], pts[i], pts[j])
            if d > dmax:
                dmax, idx = d, k
        if idx != -1 and dmax > tol:
            keep[idx] = True
            pila.append((i, idx))
            pila.append((idx, j))
    return [p for p, k in zip(pts, keep) if k]


def _redondear(pts, dec):
    out = []
    for x, y, *_ in pts:
        p = [round(x, dec), round(y, dec)]
        if not out or out[-1] != p:  # sin puntos repetidos consecutivos
            out.append(p)
    return out


def _distintos(pts):
    return len({(p[0], p[1]) for p in pts})


def simplificar_linea(pts):
    """Simplifica una polilínea sin dejarla en un punto.

    Si al redondear a 5 decimales la parte colapsa (calles de menos de ~1 m,
    o un lazo cerrado chico), se conserva con la precisión original."""
    if len(pts) < 2:
        return [list(p[:2]) for p in pts]
    cerrada = list(pts[0][:2]) == list(pts[-1][:2])
    if cerrada and len(pts) > 3:
        # En un lazo cerrado los extremos coinciden y DP no tiene contra qué
        # medir: se parte en el punto más lejano del inicio y se simplifica
        # cada mitad.
        lejos = max(range(len(pts)), key=lambda k: math.hypot(pts[k][0] - pts[0][0], pts[k][1] - pts[0][1]))
        simp = _dp(pts[: lejos + 1], TOLERANCIA)[:-1] + _dp(pts[lejos:], TOLERANCIA)
    else:
        simp = _dp(pts, TOLERANCIA)
    out = _redondear(simp, DECIMALES)
    minimo = 3 if cerrada else 2
    if _distintos(out) < minimo:
        out = _redondear(pts, 7)
    return out


def simplificar_anillo(pts):
    """Anillo de polígono: cerrado y con al menos 4 puntos (3 distintos)."""
    out = simplificar_linea(pts)
    if out and out[0] != out[-1]:
        out.append(list(out[0]))
    if len(out) < 4 or _distintos(out) < 3:
        out = _redondear(pts, 7)
        if out and out[0] != out[-1]:
            out.append(list(out[0]))
    return out


def simplificar_geometria(g):
    if not g:
        return g
    t = g["type"]
    c = g["coordinates"]
    if t == "Point":
        nc = [round(c[0], DECIMALES), round(c[1], DECIMALES)]
    elif t == "LineString":
        nc = simplificar_linea(c)
    elif t == "MultiLineString":
        nc = [simplificar_linea(parte) for parte in c]
    elif t == "Polygon":
        nc = [simplificar_anillo(r) for r in c]
    elif t == "MultiPolygon":
        nc = [[simplificar_anillo(r) for r in poli] for poli in c]
    else:
        raise ValueError(f"Tipo de geometría no contemplado: {t}")
    return {"type": t, "coordinates": nc}


def proyeccion_mapa(anillos):
    """(ax, bx, ay, by): x = ax*lon + bx, y = ay*lat + by. Equirectangular con
    corrección por coseno de la latitud media, escalada para que el límite de
    CABA entre en el lienzo del mapa."""
    lons = [p[0] for a in anillos for p in a]
    lats = [p[1] for a in anillos for p in a]
    kx = math.cos(math.radians((min(lats) + max(lats)) / 2))
    w = (max(lons) - min(lons)) * kx
    h = max(lats) - min(lats)
    esc = min((MAPA_ANCHO - 2 * MAPA_MARGEN) / w, (MAPA_ALTO - 2 * MAPA_MARGEN) / h)
    return (kx * esc, (MAPA_ANCHO - w * esc) / 2 - min(lons) * kx * esc,
            -esc, (MAPA_ALTO - h * esc) / 2 + max(lats) * esc)


def _unir_partes(partes):
    """Encadena las partes que se tocan por una punta. OSM corta las calles en
    muchos tramos, y Douglas-Peucker no puede sacar los puntos de los cortes."""
    pendientes = [p for p in partes if len(p) > 1]
    out = []
    while pendientes:
        linea = pendientes.pop(0)
        i = 0
        while i < len(pendientes):
            p = pendientes[i]
            if p[0] == linea[-1]:
                linea = linea + p[1:]
            elif p[-1] == linea[-1]:
                linea = linea + p[-2::-1]
            elif p[-1] == linea[0]:
                linea = p[:-1] + linea
            elif p[0] == linea[0]:
                linea = p[:0:-1] + linea
            else:
                i += 1
                continue
            pendientes.pop(i)
            i = 0
        out.append(linea)
    return out


def _simplificar_api(pts):
    if pts[0] == pts[-1]:  # lazo: se parte en el punto más lejano del inicio
        lejos = max(range(len(pts)), key=lambda k: math.dist(pts[k], pts[0]))
        pts = _dp(pts[: lejos + 1], TOLERANCIA_API)[:-1] + _dp(pts[lejos:], TOLERANCIA_API)
    else:
        pts = _dp(pts, TOLERANCIA_API)
    return _redondear(pts, DECIMALES_API)


def marca_api(v, grados_por_px):
    """Qué dibujar en la vista previa: {"l": [líneas]}, {"a": [anillos]} o
    {"p": [lon, lat]}. None si la entrada no tiene ubicación."""
    g = v.get("geometry") or {}
    tipo, c = g.get("type"), g.get("coordinates")
    lineas = {"LineString": lambda: [c], "MultiLineString": lambda: c}.get(tipo, list)()
    anillos = {"Polygon": lambda: c, "MultiPolygon": lambda: [r for p in c for r in p]}.get(tipo, list)()
    partes = [[list(p[:2]) for p in parte] for parte in lineas or anillos]
    if partes:
        xs = [p[0] for parte in partes for p in parte]
        ys = [p[1] for parte in partes for p in parte]
        gx, gy = grados_por_px
        if math.hypot((max(xs) - min(xs)) / gx, (max(ys) - min(ys)) / gy) >= MINIMO_PX:
            simples = [_simplificar_api(p) for p in (_unir_partes(partes) if lineas else partes)]
            simples = [p for p in simples if _distintos(p) >= (2 if lineas else 3)]
            if simples:
                return {"l" if lineas else "a": simples}
    if v.get("center"):
        lat, lon = v["center"]
    elif partes:
        lon, lat = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    elif tipo == "Point":
        lon, lat = c[:2]
    else:
        return None
    return {"p": [round(lon, DECIMALES_API), round(lat, DECIMALES_API)]}


def construir_api():
    """Contenido esperado de api/_geometrias.json. "proyeccion" pasa de lon/lat
    a píxeles de la imagen: así api/og.js no repite las cuentas del fondo."""
    ax, bx, ay, by = proyeccion_mapa(_leer("limite_caba.json")["anillos"])
    e = FONDO_ESCALA
    ax, bx, ay, by = ax * e, bx * e + FONDO_IZQUIERDA, ay * e, by * e + FONDO_ARRIBA
    marcas = {k: marca_api(v, (1 / abs(ax), 1 / abs(ay)))
              for k, v in _leer(ARCHIVOS["geo"]).items()}
    return _serializar({
        "proyeccion": [round(n, 3) for n in (ax, bx, ay, by)],
        "marcas": {k: m for k, m in marcas.items() if m},
    })


def _r(v):
    return round(float(v), DECIMALES)


# ---------------------------------------------------------------------------
# Archivos
# ---------------------------------------------------------------------------

def _leer(nombre):
    with open(DATA / nombre, encoding="utf-8") as f:
        return json.load(f)


def min_calles(calles):
    out = []
    for c in calles:
        e = {k: c[k] for k in CAMPOS_CALLE if k in c}
        if not (c.get("nombre_busqueda") or "").strip() and c.get("nombre_original"):
            e["nombre_original"] = c["nombre_original"]
        out.append(e)
    return out


def min_geo(geo):
    out = {}
    for k, v in geo.items():
        e = {}
        for campo in CAMPOS_GEO:
            if campo not in v or v[campo] is None:
                continue
            if campo == "geometry":
                e[campo] = simplificar_geometria(v[campo])
            elif campo in ("center", "bbox"):
                e[campo] = [_r(x) for x in v[campo]]
            else:
                e[campo] = v[campo]
        out[k] = e
    return out


def min_barrios(fc):
    feats = []
    for f in fc["features"]:
        props = {k: f["properties"][k] for k in PROPS_BARRIO if k in f["properties"]}
        feats.append({"type": "Feature", "properties": props,
                      "geometry": simplificar_geometria(f["geometry"])})
    return {"type": "FeatureCollection", "features": feats}


TRANSFORMACIONES = {
    "calles": min_calles,
    "geo": min_geo,
    "barrios": min_barrios,
    "calle_barrios": lambda d: d,
    "curiosidades": lambda d: d,
    "fotos": lambda d: d,
}


def _serializar(datos):
    return json.dumps(datos, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def construir():
    """Devuelve {clave: bytes} con el contenido esperado de data/min/."""
    return {clave: _serializar(TRANSFORMACIONES[clave](_leer(nombre)))
            for clave, nombre in ARCHIVOS.items()}


def hash_corto(b):
    return hashlib.sha256(b).hexdigest()[:10]


def linea_version(versiones):
    return "const DATA_VERSION = " + json.dumps(versiones, separators=(",", ":")) + ";"


def version_en_script():
    """La línea DATA_VERSION que tiene script.js hoy (o None)."""
    m = RE_VERSION.search(SCRIPT_JS.read_text(encoding="utf-8"))
    return m.group(0) if m else None


def hash_asset(nombre):
    """Hash del contenido de un estático, con finales de línea LF.

    En el repo se guardan con LF y en disco con CRLF (.gitattributes); Vercel
    sirve lo del repo. Normalizar da el mismo hash en cualquier checkout."""
    return hash_corto((RAIZ / nombre).read_bytes().replace(b"\r\n", b"\n"))


def index_con_versiones(texto):
    """index.html con el ?v= de cada estático al día con su contenido actual."""
    for nombre in ASSETS:
        patron = _re_asset(nombre)
        n = len(patron.findall(texto))
        if n != 1:
            sys.exit(f"ERROR: esperaba una referencia a {nombre} en index.html y hay {n}")
        v = hash_asset(nombre)
        texto = patron.sub(lambda m: f"{m.group(1)}{nombre}?v={v}{m.group(2)}", texto)
    return texto


def actualizar_index():
    texto = INDEX_HTML.read_bytes().decode("utf-8")
    nuevo = index_con_versiones(texto)
    if nuevo != texto:
        INDEX_HTML.write_bytes(nuevo.encode("utf-8"))
        print("  index.html: ?v= de " + " y ".join(ASSETS) + " actualizado")
    else:
        print("  index.html: ?v= ya estaba al día")


def main():
    salidas = construir()
    MIN.mkdir(exist_ok=True)
    versiones = {}
    for clave, contenido in salidas.items():
        destino = MIN / ARCHIVOS[clave]
        destino.write_bytes(contenido)
        versiones[clave] = hash_corto(contenido)
        fuente = (DATA / ARCHIVOS[clave]).stat().st_size
        print(f"  {ARCHIVOS[clave]:<20} {fuente:>10,} -> {len(contenido):>10,} bytes")

    contenido = construir_api()
    GEO_API.write_bytes(contenido)
    print(f"  {'api/' + GEO_API.name:<20} {'':>10}    {len(contenido):>10,} bytes")

    # Se reescribe solo la línea de DATA_VERSION, en binario, para no tocar
    # los finales de línea CRLF del resto del archivo.
    crudo = SCRIPT_JS.read_bytes()
    texto = crudo.decode("utf-8")
    if not RE_VERSION.search(texto):
        sys.exit("ERROR: no encontré 'const DATA_VERSION = {...};' en script.js")
    nuevo = RE_VERSION.sub(lambda _: linea_version(versiones), texto, count=1)
    if nuevo != texto:
        SCRIPT_JS.write_bytes(nuevo.encode("utf-8"))
        print("  script.js: DATA_VERSION actualizado")
    else:
        print("  script.js: DATA_VERSION ya estaba al día")

    # Después de DATA_VERSION: el hash de script.js tiene que incluirla.
    actualizar_index()


if __name__ == "__main__":
    main()
