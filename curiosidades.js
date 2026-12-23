/* =============================================================
   Calleando CABA — curiosidades calculadas
   Cuentas puras sobre los datos ya cargados (sin DOM ni mapa): las usa
   script.js para la pestaña "Curiosidades" y para "¿Sabías que…?".
   Lo único escrito a mano es el título y la descripción de cada sección.
   Las secciones curadas siguen en data/curiosidades.json.
   ============================================================= */

window.CuriosidadesCABA = (() => {
    "use strict";

    // ---------- Texto ----------

    const normal = (s) => (s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "")
        .toLowerCase().replace(/[^a-z0-9]/g, "");
    const mayuscula = (s) => s.charAt(0).toUpperCase() + s.slice(1);
    const numero = (n) => n.toLocaleString("es-AR");
    const porNombre = (a, b) => a.nombre_busqueda.localeCompare(b.nombre_busqueda, "es");
    const categoria = (c) => (c.categoria || "").trim().toUpperCase();

    /** ["calle", "plaza", "puente"] -> "calle, plaza y puente" */
    function unir(lista) {
        if (lista.length < 2) return lista.join("");
        return lista.slice(0, -1).join(", ") + " y " + lista[lista.length - 1];
    }

    /** 15 -> "15 m", 25114 -> "25,1 km" */
    function textoLargo(metros) {
        if (metros < 1000) return `${Math.round(metros)} m`;
        return `${(metros / 1000).toLocaleString("es-AR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} km`;
    }

    // ---------- Quién es el homenajeado ----------

    /** Lo que va antes del primer paréntesis o de los dos puntos: el nombre completo. */
    const nombreEnDescripcion = (c) => (c.descripcion || "").split(/[(:]/)[0].trim();
    const primerParentesis = (c) => {
        const m = /^[^(]*\(([^)]*)\)/.exec(c.descripcion || "");
        return m ? m[1].trim() : "";
    };

    /**
     * Identifica al homenajeado y no al nombre de la calle: la avenida
     * Avellaneda es por Marco y el parque por Nicolás, aunque compartan clave.
     */
    const claveHomenaje = (c) => `${normal(nombreEnDescripcion(c))}|${normal(primerParentesis(c))}`;

    /**
     * Años de nacimiento y muerte, solo si el primer paréntesis de la
     * descripción es exactamente "(1791-1850)". Con un signo de pregunta, una
     * fecha faltante, "a.C." o cualquier otra cosa devuelve null: una fecha
     * dudosa no puede decidir un récord ni contarse como cierta.
     */
    function aniosDeVida(c) {
        const m = /^(\d{2,4})\s*[-–—]\s*(\d{2,4})$/.exec(primerParentesis(c));
        if (!m) return null;
        const nace = Number(m[1]);
        const muere = Number(m[2]);
        return muere >= nace ? { nace, muere } : null;
    }

    /** Agrupa entradas por homenajeado, en el orden en que aparecen. */
    function agrupar(entradas, clave) {
        const grupos = new Map();
        for (const c of entradas) {
            const k = clave(c);
            if (!grupos.has(k)) grupos.set(k, []);
            grupos.get(k).push(c);
        }
        return grupos;
    }

    const tiposDe = (entradas) => [...new Set(entradas.map((c) => c.tipo))];

    /** Personas con tres o más tipos de odónimo: [[entrada, ...], ...] */
    function homenajesMultiples(calles) {
        const personas = calles.filter((c) => categoria(c) === "PERSONA");
        return [...agrupar(personas, claveHomenaje).values()]
            .filter((g) => tiposDe(g).length >= 3)
            .sort((a, b) => tiposDe(b).length - tiposDe(a).length || porNombre(a[0], b[0]));
    }

    // ---------- Largo de las calles ----------

    const PASO_M = 20;         // cada cuánto se toma una muestra del trazado
    const M_LAT = 110950;      // metros por grado a la latitud de CABA
    const M_LON = 91620;

    const partesDe = (geo) => !geo || !geo.geometry ? []
        : geo.geometry.type === "LineString" ? [geo.geometry.coordinates]
        : geo.geometry.type === "MultiLineString" ? geo.geometry.coordinates : [];

    /**
     * Largo en metros por el eje. Una avenida con dos manos (o con colectoras)
     * está dibujada como varios trazos paralelos, y sumarlos da el doble o el
     * triple: la General Paz pasaría de 25 a 82 km. Cada muestra pesa menos
     * cuantos más trazos paralelos tenga a menos de `separacion` metros.
     */
    function largoPorEje(geo, separacion) {
        const muestras = [];
        const celdas = new Map();
        const celda = (i, j) => i * 100003 + j;
        for (const parte of partesDe(geo)) {
            for (let i = 1; i < parte.length; i++) {
                const ax = parte[i - 1][0] * M_LON, ay = parte[i - 1][1] * M_LAT;
                const dx = parte[i][0] * M_LON - ax, dy = parte[i][1] * M_LAT - ay;
                const l = Math.hypot(dx, dy);
                if (l === 0) continue;
                const n = Math.max(1, Math.round(l / PASO_M));
                for (let k = 0; k < n; k++) {
                    const t = (k + 0.5) / n;
                    const s = { x: ax + dx * t, y: ay + dy * t, ux: dx / l, uy: dy / l, l: l / n };
                    muestras.push(s);
                    const id = celda(Math.floor(s.x / separacion), Math.floor(s.y / separacion));
                    if (!celdas.has(id)) celdas.set(id, []);
                    celdas.get(id).push(s);
                }
            }
        }
        let total = 0;
        for (const s of muestras) {
            const ci = Math.floor(s.x / separacion), cj = Math.floor(s.y / separacion);
            let vecinos = 0; // metros de trazado al lado de esta muestra (incluida ella)
            for (let i = ci - 1; i <= ci + 1; i++) {
                for (let j = cj - 1; j <= cj + 1; j++) {
                    for (const o of celdas.get(celda(i, j)) || []) {
                        const dx = o.x - s.x, dy = o.y - s.y;
                        if (Math.abs(s.ux * o.ux + s.uy * o.uy) > 0.85
                            && Math.abs(dx * s.ux + dy * s.uy) <= PASO_M * 1.5
                            && Math.abs(dx * s.uy - dy * s.ux) <= separacion) vecinos += o.l;
                    }
                }
            }
            // Un solo trazo tiene hasta 3 muestras en esa ventana.
            total += vecinos > PASO_M * 3.6 ? s.l * (PASO_M * 3) / vecinos : s.l;
        }
        return total;
    }

    /** Largo de cada calle y avenida con línea, de mayor a menor: [{c, metros}].
     *  Se calcula una sola vez por carga de datos. */
    let medidasGuardadas = null;
    function largos(calles, geoCache) {
        if (medidasGuardadas && medidasGuardadas.geoCache === geoCache) return medidasGuardadas.lista;
        const lista = [];
        for (const c of calles) {
            if (c.tipo !== "calle" && c.tipo !== "avenida") continue;
            const geo = geoCache[c.id];
            if (!geo || geo.tipo !== "line" || partesDe(geo).length === 0) continue;
            // Las avenidas pueden tener las manos muy separadas (General Paz).
            lista.push({ c, metros: largoPorEje(geo, c.tipo === "avenida" ? 120 : 45) });
        }
        lista.sort((a, b) => b.metros - a.metros);
        medidasGuardadas = { geoCache, lista };
        return lista;
    }

    // ---------- Tarjetas ----------
    // {nombre, tipo, identidad, curiosidad, entradas}: mismos campos que los
    // items de curiosidades.json, más las entradas a las que lleva la tarjeta.

    /** La descripción sin el nombre del comienzo ("Yatay: batalla…" -> "Batalla…"). */
    function historia(c) {
        const d = (c.descripcion || "").trim();
        const m = /^[^:(]{1,80}:\s+([^(].*)$/s.exec(d);
        return m ? mayuscula(m[1]) : d;
    }

    const tarjeta = (c, identidad = "", curiosidad = historia(c)) =>
        ({ nombre: c.nombre_busqueda, tipo: c.tipo, identidad, curiosidad, entradas: [c] });

    const tarjetaGrupo = (grupo, identidad, curiosidad) =>
        ({ nombre: nombreCorto(grupo), tipo: "", identidad, curiosidad, entradas: grupo });

    /** El nombre más corto del grupo: "Saavedra" antes que "Brigadier General…". */
    const nombreCorto = (grupo) => grupo.map((c) => c.nombre_busqueda)
        .reduce((a, n) => (n.length < a.length ? n : a));

    /** Año de una entrada de categoría FECHA: el del nombre o, si no, el del
     *  encabezado de la descripción ("14 de julio de 1789: …"). */
    function anioDeFecha(c) {
        const anio = /\b(1\d{3}|20\d{2})\b/;
        const m = anio.exec(c.nombre_busqueda) || anio.exec((c.descripcion || "").split(":")[0]);
        return m && (c.descripcion || "").includes(":") ? Number(m[1]) : null;
    }

    /** A quién o qué homenajea cada tipo: "Avenida: Marco… · Parque y puente: Nicolás…" */
    function detalleHomonimos(grupo) {
        return [...agrupar(grupo, (c) => normal(nombreEnDescripcion(c))).values()].map((g) => {
            const nombre = nombreEnDescripcion(g[0]);
            const quien = normal(nombre) === normal(g[0].nombre_busqueda)
                ? historia(g[0]).split(/[.;,]| que /)[0].replace(/^./, (l) => l.toLowerCase())
                : nombre;
            return `${mayuscula(unir(tiposDe(g)))}: ${quien}`;
        }).join(" · ");
    }

    // ---------- Secciones ----------

    const RE_NOBEL = /[Pp]remio Nobel/;
    const RE_TUCUMAN = /diputado por ([^;.]*?) en el Congreso de Tucumán/;

    function secciones(calles, geoCache) {
        const deCategoria = (cat) => calles.filter((c) => categoria(c) === cat).sort(porNombre);
        const queDicen = (re) => calles.filter((c) => re.test(c.descripcion || "")).sort(porNombre);
        const medidas = largos(calles, geoCache);
        const conLargo = ({ c, metros }) => tarjeta(c, textoLargo(metros));

        const fechas = deCategoria("FECHA")
            .map((c) => ({ c, anio: anioDeFecha(c) }))
            .sort((a, b) => (a.anio || Infinity) - (b.anio || Infinity) || porNombre(a.c, b.c));

        const homonimos = [...agrupar(calles, (c) => c.clave).values()]
            .filter((g) => g.some((c) => categoria(c) === "PERSONA")
                && new Set(g.map((c) => normal(nombreEnDescripcion(c)))).size > 1);

        const diputados = [...agrupar(queDicen(RE_TUCUMAN), claveHomenaje).values()];

        return [
            {
                id: "barcos",
                titulo: "Calles con nombre de barco",
                descripcion: "Goletas, fragatas, bergantines y corbetas que quedaron anclados en el mapa.",
                items: deCategoria("BARCO").map((c) => tarjeta(c)),
            },
            {
                id: "calendario",
                titulo: "La historia en el calendario",
                descripcion: "Las fechas que son calle o plaza, ordenadas por año.",
                items: fechas.map(({ c, anio }) => tarjeta(c, anio ? String(anio) : "")),
            },
            {
                id: "pueblos-originarios",
                titulo: "Pueblos originarios y su cultura",
                descripcion: "Pueblos, lenguas y costumbres de América en el callejero.",
                items: deCategoria("PUEBLOS ORIGINARIOS").map((c) => tarjeta(c)),
            },
            {
                id: "mas-largas",
                titulo: "Las 5 más largas",
                descripcion: "Calles y avenidas de mayor recorrido, medidas por el eje.",
                items: medidas.slice(0, 5).map(conLargo),
            },
            {
                id: "mas-cortas",
                titulo: "Las 5 más cortas",
                descripcion: "Calles que se terminan apenas empiezan.",
                items: medidas.slice(-5).reverse().map(conLargo),
            },
            {
                id: "mas-barrios",
                titulo: "Las que cruzan más barrios",
                descripcion: "Las que atraviesan siete barrios o más.",
                items: calles.filter((c) => (c.barrios || []).length >= 7
                        && (geoCache[c.id] || {}).tipo === "line")
                    .sort((a, b) => b.barrios.length - a.barrios.length || porNombre(a, b))
                    .map((c) => tarjeta(c, `${c.barrios.length} barrios`, `${unir(c.barrios)}.`)),
            },
            {
                id: "triplicado",
                titulo: "Homenajes por triplicado",
                descripcion: "Personas que dan nombre a tres o más tipos de lugares distintos.",
                items: homenajesMultiples(calles)
                    .map((g) => tarjetaGrupo(g, mayuscula(unir(tiposDe(g))), historia(g[0]))),
            },
            {
                id: "homonimos",
                titulo: "Mismo nombre, distinto homenaje",
                descripcion: "Se llaman igual, pero no recuerdan a lo mismo.",
                items: homonimos.map((g) => tarjetaGrupo(g, "", detalleHomonimos(g))),
            },
            {
                id: "nobel",
                titulo: "Premios Nobel",
                descripcion: "Personas premiadas que tienen su lugar en la ciudad.",
                items: queDicen(RE_NOBEL).map((c) => tarjeta(c)),
            },
            {
                id: "fiebre-amarilla",
                titulo: "La fiebre amarilla",
                descripcion: "Médicos, víctimas y testigos de la enfermedad que marcó a Buenos Aires en 1871.",
                items: queDicen(/fiebre amarilla/i).map((c) => tarjeta(c)),
            },
            {
                id: "congreso-tucuman",
                titulo: "Diputados del Congreso de Tucumán",
                descripcion: "Representantes en el Congreso que declaró la Independencia en 1816.",
                items: diputados.map((g) => {
                    // "Chuquisaca en la Asamblea de 1813 y por Charcas" -> "Charcas"
                    const provincia = RE_TUCUMAN.exec(g[0].descripcion)[1].split(/\bpor /).pop().split(" en ")[0];
                    const identidad = `Diputado por ${provincia}`;
                    return g.length > 1 ? tarjetaGrupo(g, identidad, historia(g[0])) : tarjeta(g[0], identidad);
                }),
            },
        ].filter((s) => s.items.length > 0);
    }

    // ---------- ¿Sabías que…? ----------

    /** El valor más repetido de un Map de conteos: [valor, veces] */
    const masRepetido = (conteo) => [...conteo.entries()].sort((a, b) => b[1] - a[1])[0];

    function contar(lista, valor) {
        const conteo = new Map();
        for (const x of lista) {
            for (const v of [].concat(valor(x))) conteo.set(v, (conteo.get(v) || 0) + 1);
        }
        return conteo;
    }

    const FEMENINOS = new Set(["avenida", "plaza", "plazoleta", "autopista", "esquina", "vereda"]);

    /** Todos los datos sueltos, como HTML. `esc` es el escapeHtml de script.js. */
    function datosSueltos(calles, geoCache, esc) {
        const datos = [];
        const b = (texto) => `<strong>${esc(String(texto))}</strong>`;

        // Personas, no entradas: quien tiene calle y plaza cuenta una vez.
        const personas = [...agrupar(calles.filter((c) => categoria(c) === "PERSONA"), claveHomenaje).values()]
            .map((g) => g[0]);
        const conFechas = personas.map((c) => ({ c, ...aniosDeVida(c) })).filter((p) => p.nace);
        const primero = (puntaje) => conFechas.reduce((a, p) => (puntaje(p) > puntaje(a) ? p : a));

        if (conFechas.length > 0) {
            const longevo = primero((p) => p.muere - p.nace);
            // Restando años no se sabe si llegó a cumplir el último: "al menos".
            datos.push(`Entre los homenajeados con fechas conocidas, la vida más larga es la de ${b(longevo.c.nombre_busqueda)} ` +
                `(${longevo.nace}-${longevo.muere}): al menos ${b(longevo.muere - longevo.nace - 1)} años.`);

            const reciente = primero((p) => p.muere);
            const nombreReal = nombreEnDescripcion(reciente.c);
            const aclara = normal(nombreReal) !== normal(reciente.c.nombre_busqueda) ? ` (${esc(nombreReal)})` : "";
            datos.push(`El homenaje a quien murió hace menos tiempo es el de ${b(reciente.c.nombre_busqueda)}${aclara}, ` +
                `en ${b(reciente.muere)}.`);

            const [anioMuerte, muertes] = masRepetido(contar(conFechas, (p) => p.muere));
            datos.push(`${b(anioMuerte)} es el año en que murieron más homenajeados: ${b(muertes)}.`);

            const [anioNac, nacidos] = masRepetido(contar(conFechas, (p) => p.nace));
            datos.push(`El año en que nacieron más homenajeados es ${b(anioNac)}: fueron ${b(nacidos)}.`);

            const [decada, enDecada] = masRepetido(contar(conFechas, (p) => Math.floor(p.nace / 10) * 10));
            datos.push(`La década de ${b(decada)} es la que vio nacer a más homenajeados: ${b(enDecada)}.`);
        }

        // No "el más antiguo": de Homero o Euclides no hay fecha, y no se puede
        // ordenar lo que no se sabe. Por eso también "al menos".
        const antesDeCristo = personas.filter((c) => /a\.\s?C\./.test(primerParentesis(c))).sort(porNombre);
        if (antesDeCristo.length > 1) {
            datos.push(`Al menos ${b(antesDeCristo.length)} homenajeados vivieron antes de Cristo: ` +
                `${unir(antesDeCristo.map((c) => b(c.nombre_busqueda)))}.`);
        }

        // "(1951- act.)": el único formato que afirma que la persona vive.
        const vivos = personas.filter((c) => /act\.?$/.test(primerParentesis(c)));
        if (vivos.length === 1) {
            const c = vivos[0];
            datos.push(`${b(c.nombre_busqueda)} es la única persona homenajeada que figura con vida` +
                (c.tipo === "calle" ? "." : `, y lo suyo no es una calle: es ${FEMENINOS.has(c.tipo) ? "una" : "un"} ${b(c.tipo)}.`));
        }

        // Barrios que concentran una categoría.
        for (const [cat, texto] of [
            ["BARCO", (n, total, barrio) => `De los ${b(total)} nombres de barco del callejero, ${b(n)} están en ${b(barrio)}.`],
            ["NATURALEZA", (n, total, barrio) => `${b(barrio)} concentra ${b(n)} de los ${b(total)} nombres de plantas, animales y naturaleza de la ciudad.`],
        ]) {
            const entradas = calles.filter((c) => categoria(c) === cat);
            const top = masRepetido(contar(entradas, (c) => c.barrios || []));
            if (top) datos.push(texto(top[1], entradas.length, top[0]));
        }

        const medidas = largos(calles, geoCache).filter(({ c }) => c.tipo === "calle");
        if (medidas.length > 0) {
            const deUnBarrio = medidas.filter(({ c }) => (c.barrios || []).length === 1).length;
            datos.push(`El ${b(Math.round((deUnBarrio / medidas.length) * 100) + " %")} de las calles no sale de su barrio: ` +
                `son ${numero(deUnBarrio)} de ${numero(medidas.length)}.`);
            const mediana = medidas[Math.floor(medidas.length / 2)].metros;
            datos.push(`La mitad de las calles mide menos de ${b(Math.ceil(mediana / 10) * 10 + " metros")}.`);
        }

        const multiples = homenajesMultiples(calles);
        if (multiples.length > 0) {
            const g = multiples[Math.floor(Math.random() * multiples.length)];
            datos.push(`Hay ${b(multiples.length)} personas que dan nombre a tres o más tipos de lugares. ` +
                `Por ejemplo, ${b(nombreCorto(g))}: ${esc(unir(tiposDe(g)))}.`);
        }

        // Apellido: la última palabra del nombre visible.
        const PARTICULAS = new Set(["de", "del", "la", "las", "los", "y", "el", "en", "san", "santo", "santa", "don", "doña"]);
        const apellidos = [...contar(personas, (c) => {
            const ultima = (c.nombre_busqueda || "").trim().split(/\s+/).pop().toLowerCase();
            return PARTICULAS.has(ultima) || /^\d/.test(ultima) ? [] : [ultima];
        }).entries()].sort((a, z) => z[1] - a[1]).slice(0, 3);
        if (apellidos.length === 3) {
            datos.push(`Los apellidos con más homenajeados distintos son ` +
                `${unir(apellidos.map(([a, n]) => `${b(mayuscula(a))} (${n})`))}.`);
        }
        return datos;
    }

    /** `n` elementos al azar, sin repetir (Fisher-Yates parcial). */
    function alAzar(lista, n) {
        const copia = [...lista];
        const cantidad = Math.min(n, copia.length);
        for (let i = 0; i < cantidad; i++) {
            const j = i + Math.floor(Math.random() * (copia.length - i));
            [copia[i], copia[j]] = [copia[j], copia[i]];
        }
        return copia.slice(0, cantidad);
    }

    return { secciones, datosSueltos, alAzar };
})();
