// GET /?c=<clave|tipo> (la regla está en `routes` de vercel.json).
// Devuelve index.html con el título, la descripción y la imagen de esa calle en
// las metas que leen WhatsApp, X y Facebook. Si la calle no existe, o algo
// falla, devuelve index.html tal cual, con la imagen general.

import { SITIO, buscarCalle, leer, nombreDe, resumenDe, rutaImagen, tipoDe } from "./_calle.js";

const escapar = (s) => s.replace(/&/g, "&amp;").replace(/"/g, "&quot;")
    .replace(/</g, "&lt;").replace(/>/g, "&gt;");

function conMeta(html, nombre, valor) {
    const patron = new RegExp(`(<meta (?:name|property)="${nombre}" content=")[^"]*(")`);
    return html.replace(patron, (_, antes, despues) => antes + escapar(valor) + despues);
}

function personalizar(html, calle) {
    const nombre = nombreDe(calle);
    const titulo = `${nombre} (${tipoDe(calle)}) · Calleando CABA`;
    const resumen = resumenDe(calle, 200) || `${nombre}, ${tipoDe(calle)} de la Ciudad de Buenos Aires.`;
    // En un deploy de preview la imagen sale del propio preview.
    const base = process.env.VERCEL_ENV === "preview" && process.env.VERCEL_URL
        ? `https://${process.env.VERCEL_URL}` : SITIO;
    const imagen = base + rutaImagen(calle);

    html = html.replace(/<title>[^<]*<\/title>/, () => `<title>${escapar(titulo)}</title>`);
    const metas = {
        "description": resumen,
        "og:url": `${SITIO}/?c=${encodeURIComponent(calle.id)}`,
        "og:title": titulo,
        "og:description": resumen,
        "og:image": imagen,
        "og:image:alt": titulo,
        "twitter:title": titulo,
        "twitter:description": resumen,
        "twitter:image": imagen,
        "twitter:image:alt": titulo,
    };
    for (const [clave, valor] of Object.entries(metas)) html = conMeta(html, clave, valor);
    return html;
}

export function GET(request) {
    let html = leer("index.html", "utf-8");
    try {
        const calle = buscarCalle(new URL(request.url).searchParams.get("c"));
        if (calle) html = personalizar(html, calle);
    } catch (error) {
        console.error("pagina: va la versión general", error);
    }
    return new Response(html, {
        headers: {
            "Content-Type": "text/html; charset=utf-8",
            // El navegador revalida siempre, como en "/". La CDN de Vercel la
            // guarda hasta el próximo deploy (cada deploy tiene su caché).
            "Cache-Control": "no-cache",
            "Vercel-CDN-Cache-Control": "max-age=31536000",
        },
    });
}

// Algunos lectores de links preguntan primero con HEAD; sin esto Vercel da 405.
export const HEAD = GET;
