"""Genera las imágenes estáticas para compartir el sitio.

    og-image.png          1200x630  vista previa en WhatsApp, X, Facebook...
    api/_fondo.png        1200x630  fondo de las vistas previas por calle (api/og.js)
    apple-touch-icon.png   180x180  ícono al agregar el sitio a la pantalla de inicio

Salen de plantillas HTML en og/, capturadas con Playwright. El mapa de
fondo de la og-image se arma acá con los datos del propio sitio: los barrios
de data/barrios.geojson, todas las calles de data/geo_cache.json en gris y
las avenidas en azul, y el límite de data/limite_caba.json.

La captura sale en color completo (~470 KB) y se reduce a una paleta de 256
colores (median cut, sin tramado) antes de guardarla: queda en ~190 KB sin
diferencia visible, porque la imagen es casi toda fondo liso y líneas de pocos
tonos. WhatsApp no muestra vistas previas de más de ~300 KB.

Requisitos (una vez):
    pip install playwright pillow
    playwright install chromium     # solo si no hay Chrome ni Edge instalados

Uso:
    python generar_og.py
"""

import json
import math
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parent
DATA = RAIZ / "data"
OG = RAIZ / "og"

# Lienzo del SVG del mapa: el mismo tamaño que .mapa en plantilla_og.html.
ANCHO, ALTO = 720, 710
MARGEN = 20

# Tipos que se dibujan como avenida (azules); el resto de las líneas va en gris.
TIPOS_AVENIDA = {"avenida", "autopista"}

# Fondo de las vistas previas por calle: la misma plantilla sin el texto (lo
# escribe api/og.js), con el mapa más a la derecha y sin las calles grises.
# Vercel no reduce la paleta del PNG final, y con ellas pasaría de 300 KB.
CSS_FONDO = """<style>
    .texto, .calle { display: none; }
    .mapa { right: -250px; }
    .fundido { background: linear-gradient(90deg, #f3f5f8 0%, #f3f5f8 58%, rgba(243,245,248,0) 82%); }
</style></head>"""


def proyector(anillos):
    """Equirectangular con corrección por coseno de la latitud media,
    escalado para que el límite de CABA entre en el lienzo."""
    lons = [p[0] for a in anillos for p in a]
    lats = [p[1] for a in anillos for p in a]
    lat0 = math.radians((min(lats) + max(lats)) / 2)
    kx = math.cos(lat0)
    w = (max(lons) - min(lons)) * kx
    h = max(lats) - min(lats)
    esc = min((ANCHO - 2 * MARGEN) / w, (ALTO - 2 * MARGEN) / h)
    ox = (ANCHO - w * esc) / 2
    oy = (ALTO - h * esc) / 2
    lon_min, lat_max = min(lons), max(lats)

    def proy(lon, lat):
        return (ox + (lon - lon_min) * kx * esc, oy + (lat_max - lat) * esc)

    return proy


def trazo(puntos, proy, cerrar=False):
    """Path SVG con coordenadas redondeadas a 0,1 px y sin puntos repetidos."""
    partes, ultimo = [], None
    for lon, lat in puntos:
        x, y = proy(lon, lat)
        p = f"{x:.1f} {y:.1f}"
        if p != ultimo:
            partes.append(p)
            ultimo = p
    if len(partes) < 2:
        return ""
    return "M" + "L".join(partes) + ("Z" if cerrar else "")


def lineas(geom):
    if geom["type"] == "LineString":
        return [geom["coordinates"]]
    if geom["type"] == "MultiLineString":
        return geom["coordinates"]
    return []


def poligonos(geom):
    if geom["type"] == "Polygon":
        return [geom["coordinates"]]
    if geom["type"] == "MultiPolygon":
        return geom["coordinates"]
    return []


def svg_mapa():
    limite = json.loads((DATA / "limite_caba.json").read_text(encoding="utf-8"))["anillos"]
    barrios = json.loads((DATA / "barrios.geojson").read_text(encoding="utf-8"))
    geo = json.loads((DATA / "geo_cache.json").read_text(encoding="utf-8"))
    proy = proyector(limite)

    d_barrios = []
    for f in barrios["features"]:
        for poli in poligonos(f["geometry"]):
            d_barrios.extend(trazo(anillo, proy, cerrar=True) for anillo in poli)

    d_calles, d_avenidas = [], []
    for clave, v in sorted(geo.items()):
        if not v or v.get("tipo") != "line" or not v.get("geometry"):
            continue
        destino = d_avenidas if clave.rsplit("|", 1)[-1] in TIPOS_AVENIDA else d_calles
        destino.extend(trazo(l, proy) for l in lineas(v["geometry"]))

    d_limite = [trazo(a, proy, cerrar=True) for a in limite]

    def path(clase, ds):
        return f'<path class="{clase}" d="{"".join(d for d in ds if d)}"/>'

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ANCHO} {ALTO}">'
        + path("barrio", d_barrios)
        + path("calle", d_calles)
        + path("avenida", d_avenidas)
        + path("limite", d_limite)
        + "</svg>"
    )


def abrir_navegador(pw):
    # Primero el Chrome o Edge instalado, para no tener que bajar Chromium.
    for canal in ("chrome", "msedge", None):
        try:
            return pw.chromium.launch(channel=canal) if canal else pw.chromium.launch()
        except Exception:
            continue
    raise SystemExit("No encontré Chrome, Edge ni Chromium: correr `playwright install chromium`.")


def reducir_paleta(ruta, colores=256):
    """Reescribe el PNG con paleta indexada. Median cut conserva exactos los
    colores que más se repiten (fondo, azul de marca); sin tramado, para no
    meter ruido en el fondo liso."""
    img = Image.open(ruta).convert("RGB")
    img.quantize(colors=colores, method=Image.Quantize.MEDIANCUT,
                 dither=Image.Dither.NONE).save(ruta, optimize=True)


def capturar(navegador, html, ancho, alto, salida, paleta=False):
    pagina = navegador.new_page(viewport={"width": ancho, "height": alto}, device_scale_factor=1)
    pagina.set_content(html, wait_until="networkidle")
    pagina.evaluate("document.fonts.ready")
    pagina.screenshot(path=str(salida), clip={"x": 0, "y": 0, "width": ancho, "height": alto})
    pagina.close()
    if paleta:
        reducir_paleta(salida)
    print(f"  {salida.name}  {ancho}x{alto}  {salida.stat().st_size // 1024} KB")


def main():
    plantilla_og = (OG / "plantilla_og.html").read_text(encoding="utf-8")
    plantilla_icono = (OG / "plantilla_icono.html").read_text(encoding="utf-8")
    html_og = plantilla_og.replace("<!--MAPA-->", svg_mapa())

    with sync_playwright() as pw:
        nav = abrir_navegador(pw)
        capturar(nav, html_og, 1200, 630, RAIZ / "og-image.png", paleta=True)
        capturar(nav, html_og.replace("</head>", CSS_FONDO), 1200, 630, RAIZ / "api" / "_fondo.png", paleta=True)
        capturar(nav, plantilla_icono, 180, 180, RAIZ / "apple-touch-icon.png", paleta=True)
        nav.close()


if __name__ == "__main__":
    main()
