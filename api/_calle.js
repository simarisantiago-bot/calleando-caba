// Lo que comparten api/pagina.js y api/og.js: buscar la calle, colores y textos.
// El guion bajo evita que Vercel lo publique como una función aparte.

import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";

export const SITIO = "https://calleando-caba.vercel.app";

// Vercel incluye estos archivos en cada función por el includeFiles de vercel.json.
export const leer = (ruta, codificacion) =>
    readFileSync(join(process.cwd(), ruta), codificacion);

// Copia de las dos paletas de script.js (verificar_integridad.py avisa si difieren).
const COLORES_CATEGORIA = {
    "PERSONA":            "#1a73e8",
    "LUGAR":              "#0d9488",
    "NATURALEZA":         "#16a34a",
    "ACCIÓN MILITAR":     "#dc2626",
    "CONCEPTO":           "#7c3aed",
    "OTROS":              "#6b7280",
    "ARTE":               "#ea580c",
    "BARCO":              "#1e3a8a",
    "FECHA":              "#ca8a04",
    "CUERPO MILITAR":     "#991b1b",
    "PUEBLOS ORIGINARIOS":"#a16207",
    "RELIGIÓN":           "#9333ea",
    "RÍO":                "#0891b2",
    "INSTITUCIÓN":        "#475569",
    "LITERATURA":         "#db2777",
};
const COLORES_CATEGORIA_TEXTO = {
    "FECHA":      "#9d6b03",
    "NATURALEZA": "#12883e",
    "ARTE":       "#cd4d0b",
    "RÍO":        "#07819e",
    "LUGAR":      "#0b8177",
};

/** Color de la categoría: el original y el que se lee como texto sobre claro. */
export function coloresDe(calle) {
    const cat = (calle.categoria || "").trim().toUpperCase();
    const color = COLORES_CATEGORIA[cat] || "#1a73e8";
    return { color, texto: COLORES_CATEGORIA_TEXTO[cat] || color };
}

let calles = null;

/** La calle de ?c=, por id o por clave (igual que seleccionarDesdeURL en script.js). */
export function buscarCalle(c) {
    if (!c) return null;
    calles ??= JSON.parse(leer("data/min/calles.json", "utf-8"));
    return calles.find((x) => x.id === c) || calles.find((x) => x.clave === c) || null;
}

let geometrias = null;

/** Qué marcar en el mapa de la vista previa: { l: líneas }, { a: anillos } o
 *  { p: punto }, en lon/lat. Lo arma generar_min.py. */
function geometriasApi() {
    geometrias ??= JSON.parse(leer("api/_geometrias.json", "utf-8"));
    return geometrias;
}
export const marcaDe = (calle) => geometriasApi().marcas[calle.id] || null;
export const proyeccionDelFondo = () => geometriasApi().proyeccion;

const limpiar = (s) => (s || "").normalize("NFC").replace(/\s+/g, " ").trim();

export const nombreDe = (calle) => limpiar(calle.nombre_busqueda || calle.nombre_original);
export const tipoDe = (calle) => limpiar(calle.tipo).toLowerCase();

/** Principio de la descripción, cortado en una palabra entera. Vacío si no hay
 *  texto (algunas entradas dicen solo "¿?"). */
export const resumenDe = (calle, max) => resumir(limpiar(calle.descripcion), max);

const comparable = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();

/** Como resumenDe, sin el nombre del comienzo ("Yatay: batalla…" → "Batalla…"):
 *  en la imagen queda justo debajo del título, que ya lo dice. */
export function resumenSinNombre(calle, max) {
    const texto = limpiar(calle.descripcion);
    const dosPuntos = texto.indexOf(":");
    const resto = texto.slice(dosPuntos + 1).trim();
    if (dosPuntos < 0 || !resto || comparable(texto.slice(0, dosPuntos)) !== comparable(nombreDe(calle))) {
        return resumir(texto, max);
    }
    return resumir(resto.replace(/\p{L}/u, (letra) => letra.toUpperCase()), max);
}

function resumir(texto, max) {
    if (!/\p{L}/u.test(texto)) return "";
    if (texto.length <= max) return texto;
    const corte = texto.slice(0, max);
    return corte.slice(0, corte.lastIndexOf(" ")).replace(/[\s,;:.(–-]+$/, "") + "…";
}

// Subirla al cambiar el diseño de la imagen.
const VERSION_DISENO = 2;

/** Ruta de la imagen. El v= cambia con los datos y el trazado de la calle, así las redes,
 *  que guardan cada imagen por URL, bajan la nueva después de una corrección. */
export function rutaImagen(calle) {
    const v = createHash("sha256")
        .update(JSON.stringify([VERSION_DISENO, calle, marcaDe(calle)]))
        .digest("hex").slice(0, 10);
    return `/api/og?c=${encodeURIComponent(calle.id)}&v=${v}`;
}
