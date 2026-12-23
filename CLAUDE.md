# Calleando CABA

App web estática que muestra un mapa interactivo de calles, plazas y avenidas
de la Ciudad de Buenos Aires con su historia y descripción.

## Arquitectura

- **Frontend estático**: `index.html` + `styles.css` + `script.js` +
  `curiosidades.js`. Sin build step.
- **Funciones de Vercel**: `api/`, solo para la vista previa de los links a una
  calle (ver "Vista previa por calle al compartir").
- **Mapa**: Leaflet 1.9.4 vía CDN, mapas base raster de CARTO (Positron por
  defecto; ver "Mapa base y temas").
- **Datos**: `calleando.xlsx` es la única fuente de nombres, categorías, tipos y
  descripciones. `data/calles.json` se genera desde ahí con `build_data.py` y
  **nunca se edita a mano**.
- **Datos para producción**: el sitio carga `data/min/`, versiones livianas de los
  fuentes de `data/` que arma `generar_min.py`. Los fuentes no se tocan.
- **Geocoding**: Nominatim de OpenStreetMap en vivo, con cache en `localStorage`.

## Flujo de datos

```
calleando.xlsx  ──build_data.py──>  data/calles.json
                                          │
                                          ▼
                                     script.js  ──fetch──>  Nominatim (geometría)
                                          │                      │
                                          └── Cache localStorage ┘
```

## Workflows

### Actualizar los datos (siempre en el Excel)
Altas, bajas y correcciones de odónimos se hacen **solo en `calleando.xlsx`**, y
después se corren los tres scripts en este orden:
```powershell
# Editar calleando.xlsx, guardar y cerrar
python build_data.py
python generar_min.py
python verificar_integridad.py
git add data/calles.json data/min api/_geometrias.json script.js index.html calleando.xlsx
git commit -m "actualizar datos"
git push
```
- **No tocar `data/calles.json`**, ni a mano ni desde un script:
  `build_data.py` lo pisa. `verificar_integridad.py` falla si no es exactamente
  lo que genera el Excel. Claude también edita el Excel (con openpyxl, sobre el
  archivo existente, conservando formato y filtros), no el JSON.
- El `.xlsx` es binario: el diff legible para revisar es el de `calles.json`.
  Dos ramas que toquen el Excel no se pueden mergear solas.
- Cambiar el nombre o el tipo cambia el id (`clave|tipo`), que también es la
  clave de `geo_cache.json`, `calle_barrios.json` y `fotos.json`: hay que
  renombrarla ahí o la entrada queda sin geometría ni foto.
- `build_data.py` avisa de las filas que no puede usar: ids repetidos, filas sin
  nombre y nombres que Excel convirtió en fecha al tipearlos ("17 DE MAYO"; se
  arregla con la celda en formato Texto).
- Las hojas tienen filtros puestos por tipo: si falta una plaza, probablemente
  esté oculta por el filtro.

### Regenerar `data/min/` (después de cualquier cambio en `data/`)
El sitio no lee los fuentes de `data/` sino `data/min/`: coordenadas a 5
decimales, líneas y polígonos simplificados con Douglas-Peucker (0,00002°, ~2 m,
sin que ninguna parte quede en un punto), sin campos que el frontend no usa
(`source`, `ways`, `letra`…) y JSON compacto. **Correrlo cada vez que cambie
`calles.json`, `geo_cache.json`, `barrios.geojson`, `calle_barrios.json`,
`curiosidades.json` o `fotos.json`**, y commitear `data/min/` junto con `script.js`
e `index.html`:
```powershell
python generar_min.py
```
También reescribe la línea `const DATA_VERSION = {...}` de `script.js` con un hash
de cada archivo, que va como `?v=` en las URLs: así la caché larga de
`/data/min/*` (`vercel.json`) se invalida sola cuando cambian los datos.
También arma `api/_geometrias.json`, lo que se marca en el mapa de la vista previa
al compartir: commitearlo junto con lo demás. `verificar_integridad.py` falla si
`data/min/`, `DATA_VERSION` o ese archivo quedaron atrás de los fuentes. Si se agrega un campo nuevo que el frontend tiene que leer, sumarlo a
`CAMPOS_CALLE` / `CAMPOS_GEO` / `PROPS_BARRIO` en `generar_min.py`.

### Versionado de `script.js`, `curiosidades.js` y `styles.css` (`?v=` en `index.html`)
`index.html` carga cada uno con `?v=<hash>`, con un hash
corto del contenido de cada archivo. Los pone `generar_min.py` al final, después
de escribir `DATA_VERSION` (el hash de `script.js` la incluye: si cambian los
datos, cambia también el `?v=` del script). **Correrlo también después de
editar `script.js`, `curiosidades.js` o `styles.css`**, aunque no se hayan tocado datos, y commitear
`index.html` junto con ellos; si `data/` no cambió, `data/min/` queda igual.
El hash se calcula con finales de línea LF (como están en el repo y como los
sirve Vercel), así da lo mismo en cualquier checkout aunque en disco sean CRLF.
`verificar_integridad.py` falla si algún `?v=` no corresponde al contenido actual.

En `vercel.json`, `/` e `/index.html` van con `Cache-Control: no-cache`: el
navegador revalida el HTML en cada visita (un 304 si no cambió) y así siempre
ve los `?v=` nuevos después de un deploy. Si se agrega otro estático cargado
desde `index.html` que convenga versionar, sumarlo a `ASSETS` en `generar_min.py`.

### Desarrollo local
```powershell
python -m http.server 8080
# Abrir http://localhost:8080
```

### Deploy
Push a `main` redeploya automáticamente en Vercel.

### Revisar las fotos sin verificar

Las entradas que no están en `data/fotos.json` resuelven su foto buscando en
Wikipedia en vivo, y nadie verificó que esa foto sea la correcta. El flujo para
revisarlas, de punta a punta:

```powershell
python medir_fotos.py       # qué foto resuelve hoy cada odónimo (~20 min)
python auditar_fotos.py     # marca las sospechosas (instantáneo con caché)
python -m http.server 8080  # abrir http://localhost:8080/revisar_fotos.html
# revisar, y exportar revision_fotos.json desde la página
python aplicar_revision.py revision_fotos.json            # informe
python aplicar_revision.py revision_fotos.json --aplicar  # escribe
```

`medir_fotos.py` replica exactamente la lógica de búsqueda de `script.js`, así
que su salida es lo que la app muestra de verdad. **Ojo con la concurrencia**:
la cuota de Wikimedia es por IP y la comparten es.wikipedia y Wikidata, así que
no conviene subir `WORKERS` ni correr dos de estos scripts a la vez. Están
hechos para distinguir "no hay imagen" de "no pude preguntar" y abortar antes
que escribir datos a medias.

`auditar_fotos.py` chequea coherencia entre la entrada y el artículo del que
sale la foto: que una PERSONA sea una persona (`P31 = Q5`), que sea *esa*
persona (nombre esperado contra título del artículo) y que una entrada de LUGAR
dé un lugar y una que no lo es, no. Cachea Wikidata en
`data/_wikidata_cache.json` (ignorado por git, regenerable).

`revisar_fotos.html` es una hoja de contactos: todo arranca pendiente, se
marcan solo las que están mal y al confirmar un bloque de 24 las pendientes
pasan a correctas. Las marcas se guardan en `localStorage`.

Confirmar una foto como correcta la **congela** en `fotos.json` con su
atribución de Commons. Vale la pena aunque ya se vea bien: la búsqueda en vivo
no es determinista —dos corridas del mismo día dan artículos distintos para un
puñado de entradas— y además cada visitante la repite contra Wikipedia.

### Imágenes para compartir (`og-image.png`, `api/_fondo.png`, `apple-touch-icon.png`)
Salen de las plantillas de `og/`, capturadas con Playwright (usa el Chrome o
Edge instalado). El mapa de fondo se arma con `barrios.geojson`,
`geo_cache.json` y `limite_caba.json`, así que conviene regenerarlas después
de cambios grandes en las geometrías. Las metas `og:image`/`twitter:image` de
`index.html` tienen que ser URLs absolutas a PNG: los scrapers no aceptan SVG
ni rutas relativas.
```powershell
pip install playwright pillow   # una vez
python generar_og.py
```

### Verificar integridad de los datos
Chequea ids duplicados en `calles.json` y entradas huérfanas en `geo_cache.json`/
`fotos.json` (restos de renombres o eliminaciones). No modifica nada, solo informa.
Conviene correrlo después de una tanda grande de ediciones manuales.
```powershell
python verificar_integridad.py
```

### Verificar que las geometrías caigan dentro de CABA
Valida cada coordenada de `geo_cache.json` contra el polígono administrativo real
de la Ciudad (`data/limite_caba.json`, bajado de OSM). Existe porque hay calles
homónimas en el Conurbano —cinco "Emilio Castro" distintas en el AMBA— y un bbox
suelto no las distingue: la del partido equivocado cae en el mismo rectángulo.
Correrlo junto con `verificar_integridad.py` antes de pushear.
```powershell
python verificar_caba.py
```
Para regenerar el límite desde OpenStreetMap (rara vez hace falta):
```powershell
python verificar_caba.py --actualizar-limite
```

## Convenciones

- Las 27 hojas del Excel se organizan por letra inicial (A-Z + Ñ).
- Columnas esperadas: `NOMBRE`, `CATEGORÍA`, `TIPO DE ODÓNIMO`, `DESCRIPCIÓN`.
- Columnas opcionales, casi siempre vacías:
  - `NOMBRE BÚSQUEDA`: el nombre a mostrar y geocodificar cuando la normalización
    automática no da bien ("Juan XXIII", "Edmundo D'Amicis").
  - `CLAVE`: la clave interna cuando no sale del nombre. Solo la usan los barrios
    La Paternal, Monserrat y Parque Avellaneda; no cambiarla.
- Los nombres en formato `"APELLIDO, NOMBRE"` se normalizan a `"Nombre Apellido"`
  antes de geocodificar (Nominatim no entiende el formato apellido,nombre).
- Tipos clasificados como línea (polyline azul): `calle, avenida, pasaje peatonal,
  autopista, sendero, paseo, puente, túnel, sendero peatonal, puente peatonal`.
- El resto (plaza, plazoleta, parque, jardín, barrio, cantero, espacio verde…)
  se dibuja como marcador (pin).

### Fotos (`data/fotos.json`)

Archivo **curado a mano**: ~930 fotos elegidas una por una + ~470 marcas
`sinFoto`, sobre un padrón de 3139 entradas. No lo genera ningún script de
forma completa. Los conteos exactos los imprime `verificar_integridad.py`.

- Clave: la `clave` de la entrada, o `clave|tipo` cuando dos odónimos con el
  mismo nombre necesitan fotos distintas (`el pampero|calle` = el viento,
  `el pampero|cantero` = el globo aerostático). `script.js` busca primero por
  id completo y después por clave.
- `{"sinFoto": true}` significa "esta entrada no tiene retrato adecuado y la
  búsqueda en vivo traía una imagen equivocada": en vez de foto va una
  franja fina con el color de la categoría. Borrarlas no es neutro: hace reaparecer fotos de personas que no
  son (el detector `detectar_fotos_no_persona.py` encontró 305 casos así).
- Las entradas que no están en el archivo (~1665) caen en la búsqueda en vivo
  de Wikipedia, con los overrides de `BUSQUEDA_OVERRIDES` en `script.js`.

**Nunca reescribir el archivo entero.** Para agregar o corregir una foto hay
que cargar el JSON, tocar la clave y volver a escribirlo completo — nunca
armar un diccionario nuevo desde cero. En septiembre de 2026 se perdieron
1399 entradas justamente así, al regenerarlo para agregar una sola foto; como
el JSON estaba minificado en una línea, el diff mostró `1 insertion(+),
1 deletion(-)` y nadie lo vio. Por eso ahora va pretty-printed con una clave
por línea: un borrado masivo salta a la vista en el diff.

### Tramos de calles homónimas en las líneas
La descarga masiva de Overpass (`source: "overpass-bulk"`) unió por nombre
todos los ways que se llaman igual, y algunas calles cortas traían pegado un
tramo de otra homónima (Ituzaingó con un pedazo en Vicente López, Ombú con uno
en Villa Riachuelo): al buscarlas, el zoom se iba al Conurbano. **No regenerar
`geo_cache.json` con `geocode_all.py` para arreglarlo**: ~1200 entradas son
manual / fix-* / override y se perderían.
```powershell
python auditar_lineas.py                # data/auditoria_lineas.csv, top 20
python limpiar_homonimas.py             # informe
python limpiar_homonimas.py --aplicar   # solo toca overpass-bulk
python asignar_barrios.py
```
Un grupo de partes (unidas si están a menos de 300 m) se descarta como homónimo
solo si está a más de 4 km del grupo principal *y* a más de 3 km de su eje:
muchas calles reales del sur están cortadas por parques o autopistas y sus
tramos quedan alineados aunque el hueco sea grande. Las curadas solo se listan.
`verificar_integridad.py` avisa si una línea supera la extensión razonable de
su tipo (`EXTENSION_MAX_M`, con topes propios para General Paz, Rivadavia…).

### Barrios de cada odónimo (`data/calle_barrios.json`)
`"clave|tipo": ["Barrio", ...]`, ordenado de mayor a menor según cuánto cae
en cada barrio. Líneas: los barrios que atraviesa (se ignoran tramos de menos
de 50 m); puntos: el que lo contiene; áreas: superposición de al menos 10 %.
Los nombres salen de `nombre_oficial` en `barrios.geojson` ("La Paternal"),
el mismo que muestran el ranking y el mapa de calor. Regenerarlo después de
tocar `geo_cache.json`:
```powershell
python asignar_barrios.py
python asignar_barrios.py --mostrar "rivadavia|avenida"   # detalle en metros
```

### Curiosidades y "¿Sabías que…?" (`curiosidades.js`)
Cuentas puras sobre los datos ya cargados, sin DOM: `script.js` las dibuja.
- **Secciones**: tres curadas en `data/curiosidades.json` (cada item apunta a un
  id; si el id no existe, la tarjeta no se muestra) y once calculadas en
  `secciones()`, donde solo se escriben el título y la descripción.
- **Datos sueltos**: `datosSueltos()` los arma todos y se muestran 4 al azar.
- **Fechas**: `aniosDeVida()` solo acepta "(1791-1850)" en el primer paréntesis.
  Las dudosas ("?-1807", "¿1472?-1538") no cuentan para ningún récord.
- **Homenajeado, no nombre**: se agrupa por nombre completo y fechas de la
  descripción; la avenida Avellaneda (Marco) no es el parque (Nicolás).
- **Largos**: se miden por el eje (`largoPorEje()`); sumar los trazos cuenta dos
  veces las avenidas de doble mano (la General Paz daba 82 km en vez de 25).
- "Ver todas en el mapa" usa `seccionActiva`, que reemplaza a `categoriaActiva`:
  nunca hay una sección y una categoría a la vez.

### Mapa base y temas
Los tres temas de `TEMAS` en `script.js` son mapas base raster de CARTO, con
`CARTO_API_KEY` (al principio del archivo) como `?key=`: "Claro" → Positron
(`light_all`), "Estándar" → Voyager (`rastertiles/voyager`, clave interna
`voyager`), "Oscuro" → Dark Matter (`dark_all`). `{r}` pide los `@2x` en pantallas
retina. CARTO sirve raster hasta zoom 18; el 19 se amplía (`maxNativeZoom`).

- **Hay dos claves**, porque CARTO no permite que una misma liste localhost y
  sitios públicos: `CARTO_API_KEY_PRODUCCION` (solo `calleando-caba.vercel.app`)
  y `CARTO_API_KEY_DESARROLLO` (solo `localhost` y `127.0.0.1`). `CARTO_API_KEY`
  elige según `location.hostname`. Son públicas (viajan en cada URL): las protege
  la lista de sitios autorizados en CARTO. Desde otro dominio o sin Referer
  responde 403 y el mapa queda sin fondo.
- **Los deploys de preview de Vercel muestran los tiles en blanco, y es
  esperado**: usan la clave de producción, pero su dominio
  (`calleando-caba-git-….vercel.app`) no está en la lista. El resto de la app
  funciona igual; el mapa base se revisa en local o en producción. Si algún día
  cambia el dominio del sitio, hay que sumarlo en CARTO antes de publicar.
- **La atribución del pie es obligatoria**: "© OpenStreetMap contributors
  © CARTO", con links. No sacarla ni taparla.
- **Migración de `voyager` a `claro`**: hasta diciembre de 2026 el default era
  `voyager` y `aplicarTema()` lo guardaba en `localStorage` en la primera visita,
  sin que nadie lo eligiera; no hay forma de distinguirlo de una elección. Por
  eso `temaInicial()` lo pasa a Positron una sola vez y deja la marca
  `calleando_tema_migrado_v1`: si después alguien elige Estándar, se respeta.
- **Colores sobre el mapa**: usar `colorSegunTema(categoria)`, no
  `COLORES_CATEGORIA` directo. Los originales no se leen sobre Dark Matter
  (BARCO da 1,9:1) ni todos sobre Positron (FECHA, 2,8:1). `repintarSegunTema()`
  actualiza lo ya dibujado al cambiar de tema.

## Limitaciones conocidas

- Nominatim tiene rate limit (~1 req/seg). Si el sitio tiene mucho tráfico
  conviene migrar a pre-geocoding (Fase 2: ver README).
- Algunos nombres del Excel no existen en OpenStreetMap o están con otro nombre.
  La tasa de aciertos esperada ronda 50-70%.
- El cache de geocoding está por navegador; cada visitante reconstruye el suyo.

## Datos a verificar en el Excel

Errores probables que no se corrigieron porque falta confirmar el dato con una
fuente. Al resolver uno, corregirlo en `calleando.xlsx` y sacarlo de acá.

- **Puerto Madero** (barrio, hoja P): dice que el Dique 2 se habilitó el
  "28-91890". Falta un guion: ¿28-9-1890?
- **Francisco A. Sicardi** (plaza, hoja S): dice "(1865-1927)" y que "actúa en la
  epidemia de cólera de 1866", con un año de edad. ¿Nació en 1856, o está mal el
  año de la epidemia?
- **Alberto Mortz** (calle, hoja M): la descripción es solo "¿?". Falta averiguar
  quién fue.
- **Suizo** (sendero peatonal, hoja S): la descripción es solo "¿?". Falta
  averiguar a qué se refiere el nombre.

## Vista previa por calle al compartir (`api/`)

Los scrapers de WhatsApp, X y Facebook no ejecutan JS: leen el HTML que
devuelve el servidor. Para que cada link `/?c=<clave|tipo>` tenga su vista previa:

- **`routes` en `vercel.json`** manda `/` a `api/pagina` solo si la URL trae `c`;
  sin `c`, el `index.html` sigue siendo estático. **Tiene que ser `routes` y no
  `rewrites`**: los rewrites corren después de los archivos estáticos y, como
  `index.html` existe en `/`, la regla nunca se aplicaría.
  Los headers de caché también van ahí, con `continue: true`, y no en `headers`.
  El orden importa: la regla de `c` primero, y `/data/min` después de `/data`.
- **`api/pagina.js`** devuelve `index.html` con título, descripción, `og:url` y
  `og:image` de la calle. Si `c` no existe o algo falla, `index.html` tal cual.
  Reemplaza las metas por nombre: si se agrega o cambia una en `index.html`,
  mantener el formato `<meta property="…" content="…" />` en una línea.
- **`api/og.js`** dibuja el PNG de 1200x630 con `@vercel/og` sobre
  `api/_fondo.png` (lo arma `generar_og.py`), y marca la calle en el mapa con el
  color de su categoría. Lo que marca sale de `api/_geometrias.json` (~310 KB, lo
  arma `generar_min.py`): línea, área, o punto si mide menos de ~500 m
  (`MINIMO_PX`). La posición del mapa está en `FONDO_*` de `generar_min.py`: si
  se cambia, correr los dos scripts o los trazos quedan corridos. En la imagen,
  la descripción va sin el nombre del comienzo ("Yatay: batalla…"). WhatsApp no muestra imágenes de más
  de ~300 KB y Vercel no reduce la paleta: por eso el fondo va sin las calles
  grises, y quedan en ~150 KB. Satori solo entiende flexbox y fuentes
  TTF/OTF/WOFF; Narnoor está en `api/_fuentes/` (licencia OFL).
- **`api/_calle.js`**: lo compartido. Los colores son copia de los de `script.js`;
  `verificar_integridad.py` avisa si difieren.

**Caché**: la CDN guarda página e imagen hasta un año, por región y por deploy
(cada push arranca con la caché vacía). La URL de la imagen lleva `v=<hash>` de
los datos de la calle; **si cambia el diseño, subir `VERSION_DISENO`** en
`_calle.js`. WhatsApp y Facebook guardan además su propia copia: para refrescar
un link ya compartido, usar el Sharing Debugger de Facebook.

El sitio sigue sin build step: `package.json` es solo para `api/`. Con
`python -m http.server` estas funciones no corren (la app anda igual); se
prueban en un deploy de preview o importando los `GET` desde Node.

Plan Hobby (dic. 2026): 1.000.000 de invocaciones, 4 h de CPU y 100 GB de
transferencia por mes, uso personal no comercial. Al pasarse no cobra: pausa.

## Pendiente: carga en dos etapas (buscador antes que las geometrías)

Hoy `cargarDatos()` espera los seis archivos de `data/min/` antes de que
funcione nada. Propuesta (no implementada):

1. **Primera etapa, bloquea el arranque**: `calles`, `calle_barrios` y
   `barrios` (~337 KB con gzip). Con eso andan el buscador, incluida la
   búsqueda por descripción, y el ranking de barrios.
2. **Segunda etapa, en segundo plano**: `geo_cache` (~329 KB), `fotos` y
   `curiosidades`. `cargarDatos()` deja una promesa `geoListo` que se
   resuelve cuando llega `geo_cache`.

No conviene un índice aparte (id, nombre, tipo, categoría): el buscador
también busca en la descripción, y sin ella esas búsquedas fallarían hasta
que llegue el archivo completo.

Puntos de `script.js` que leen `geoCache` de forma síncrona y habría que
hacer esperar (o redibujar) cuando llegue `geoListo`:

1. `obtenerGeometria()`: **el riesgo principal.** Si se la llama antes de
   que llegue `geo_cache`, no encuentra la entrada y cae a Nominatim en vivo
   (rate limit de ~1 req/seg, y resultados peores que los curados). Tiene
   que hacer `await geoListo` antes de mirar el caché.
2. `dibujarCapaBase()`: se llama en `main()` justo después de `cargarDatos()`.
3. `dibujarOverlayCategoria()`: el filtro de categoría (también `?cat=`).
4. `manejarUbicacionUsuario()`: "Cerca mío" busca centroides en `geoCache`.
5. `calleDelDia()`: el pool son las entradas con geometría, así que
   `inicializarTarjetaDia()` tiene que esperar o elegiría de un pool vacío.
6. `construirEstadisticas()`: el porcentaje de entradas con geometría.
7. `seleccionarDesdeURL()` (`?c=`): abre la ficha vía `obtenerGeometria()`;
   la ficha puede mostrarse enseguida y la línea dibujarse al llegar.

Ganancia esperada: el buscador queda listo con más o menos la mitad de lo
que se baja hoy (~337 KB contra ~725 KB con gzip).
