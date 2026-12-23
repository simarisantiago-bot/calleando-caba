// GET /api/og?c=<clave|tipo>: vista previa de una calle, PNG de 1200x630.
// El fondo (mapa y franja) es api/_fondo.png, que arma generar_og.py; acá se
// dibuja encima la calle (api/_geometrias.json, de generar_min.py) y el texto. Satori solo entiende flexbox y fuentes TTF/OTF/WOFF.

import { ImageResponse } from "@vercel/og";
import {
    buscarCalle, coloresDe, leer, marcaDe, nombreDe, proyeccionDelFondo, resumenSinNombre, tipoDe,
} from "./_calle.js";

const el = (type, style, children, props = {}) => ({ type, props: { style, children, ...props } });

/** Texto con cada palabra como elemento: el espacio de Narnoor es muy ancho y
 *  Satori no tiene word-spacing (el sitio lo achica así en los títulos). */
const texto = (contenido, estilo, espacio = 0.24) => el("div", {
    display: "flex", flexWrap: "wrap", columnGap: Math.round(estilo.fontSize * espacio), ...estilo,
}, contenido.split(" ").map((palabra) => el("div", { display: "flex" }, palabra)));

let recursos = null;
function cargarRecursos() {
    recursos ??= {
        fondo: "data:image/png;base64," + leer("api/_fondo.png", "base64"),
        fuentes: [
            { name: "Narnoor", weight: 400, style: "normal", data: leer("api/_fuentes/Narnoor-Regular.ttf") },
            { name: "Narnoor", weight: 700, style: "normal", data: leer("api/_fuentes/Narnoor-Bold.ttf") },
        ],
    };
    return recursos;
}

/** Los nombres van de 3 a 66 letras: cuanto más largo, más chico. */
function cuerpoNombre(nombre) {
    if (nombre.length <= 12) return 104;
    if (nombre.length <= 22) return 84;
    if (nombre.length <= 36) return 68;
    return 54;
}

/** La calle marcada sobre el mapa: línea, área o punto en el color de su
 *  categoría, con un borde blanco que la separa de las avenidas del fondo. */
function marcaEnMapa(calle, color) {
    const marca = marcaDe(calle);
    if (!marca) return null;
    const [ax, bx, ay, by] = proyeccionDelFondo();
    const punto = ([lon, lat]) => [(ax * lon + bx).toFixed(1), (ay * lat + by).toFixed(1)];
    const camino = (partes, fin = "") =>
        partes.map((p) => "M" + p.map((c) => punto(c).join(" ")).join("L") + fin).join("");

    let formas;
    if (marca.p) {
        const [cx, cy] = punto(marca.p);
        formas = [
            el("circle", undefined, undefined, { cx, cy, r: 17, fill: "#ffffff" }),
            el("circle", undefined, undefined, { cx, cy, r: 13, fill: color }),
        ];
    } else {
        const comun = { strokeLinecap: "round", strokeLinejoin: "round" };
        const d = marca.a ? camino(marca.a, "Z") : camino(marca.l);
        const relleno = marca.a
            ? { fill: color, fillOpacity: 0.35, fillRule: "evenodd" } : { fill: "none" };
        formas = [
            el("path", undefined, undefined, { d, fill: "none", stroke: "#ffffff", strokeWidth: marca.a ? 9 : 15, ...comun }),
            el("path", undefined, undefined, { d, stroke: color, strokeWidth: marca.a ? 5 : 8, ...relleno, ...comun }),
        ];
    }
    return el("svg", { position: "absolute", left: 0, top: 0 }, formas,
        { width: 1200, height: 630, viewBox: "0 0 1200 630" });
}

function dibujar(calle, fondo) {
    const nombre = nombreDe(calle);
    const colores = coloresDe(calle);
    const resumen = resumenSinNombre(calle, 170);
    const cuerpo = cuerpoNombre(nombre);

    return el("div", {
        display: "flex", width: "100%", height: "100%", position: "relative",
        backgroundColor: "#f3f5f8", fontFamily: "Narnoor", color: "#111827",
    }, [
        el("img", { position: "absolute", left: 0, top: 0 }, undefined,
            { src: fondo, width: 1200, height: 630 }),
        marcaEnMapa(calle, colores.color),
        el("div", {
            position: "absolute", left: 80, top: 0, width: 640, height: 620,
            display: "flex", flexDirection: "column", justifyContent: "center",
        }, [
            el("div", { display: "flex", alignItems: "center" }, [
                texto(tipoDe(calle), { fontSize: 32, lineHeight: 1, marginRight: 18, color: "#3c4043" }),
                texto((calle.categoria || "").trim().toLowerCase(), {
                    fontSize: 28, lineHeight: 1, fontWeight: 700, padding: "6px 20px 12px",
                    borderRadius: 999, marginTop: 7, backgroundColor: colores.color + "1a", color: colores.texto,
                }),
            ]),
            texto(nombre, {
                marginTop: 14, fontWeight: 700, fontSize: cuerpo,
                lineHeight: 1.02, letterSpacing: cuerpo > 60 ? -2 : -1,
            }),
            resumen && texto(resumen, { marginTop: 20, fontSize: 31, lineHeight: 1.3, color: "#3c4043" }),
            el("div", { display: "flex", marginTop: 32, fontSize: 28, fontWeight: 700 }, [
                el("div", { display: "flex", marginRight: 7 }, "Calleando"),
                el("div", { display: "flex", color: "#1a73e8" }, "CABA"),
            ]),
        ].filter(Boolean)),
    ].filter(Boolean));
}

export async function GET(request) {
    const calle = buscarCalle(new URL(request.url).searchParams.get("c"));
    if (!calle) {
        return new Response(null, { status: 302, headers: { Location: "/og-image.png" } });
    }
    const { fondo, fuentes } = cargarRecursos();
    const imagen = new ImageResponse(dibujar(calle, fondo), { width: 1200, height: 630, fonts: fuentes });
    // Se espera el PNG entero: si el dibujo falla, que sea un 500 y no una
    // respuesta vacía guardada un año en la caché.
    return new Response(await imagen.arrayBuffer(), {
        headers: {
            "Content-Type": "image/png",
            "Cache-Control": "public, max-age=31536000, s-maxage=31536000, immutable",
        },
    });
}

// Algunos lectores de links preguntan primero con HEAD; sin esto Vercel da 405.
export const HEAD = GET;
