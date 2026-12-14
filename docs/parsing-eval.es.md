---
title: Benchmark de análisis
description: 126 PDF, desde prosa sencilla hasta escaneos, archivos rotos y dibujos hostiles, analizados por PyMuPDF y LiteParse y puntuados por sus palabras, orden, títulos, listas y tablas, con una línea base que CI exige a cada cambio.
source_sha: "fdb7c346af62"
---

# Benchmark de análisis { #parsing-benchmark }

Una base de conocimiento solo encuentra lo que su analizador leyó. Una palabra
partida en dos, una columna leída de través, una tabla aplanada en un párrafo o
una página perdida por un fallo son invisibles hasta que una búsqueda falla. Por
eso hay un benchmark de PDF con contenido conocido y un harness que analiza cada
uno como lo hace una subida y puntúa lo que vuelve, en `evals/parsing/`. No se
llama a ningún modelo: mide el análisis, no una respuesta, así que cuesta minutos
y no dinero, y se ejecuta en CI.

Nació con el trabajo posterior a la ingesta de PDF
([#3993](https://github.com/vstorm-co/agenticos/issues/3993)). El
[corpus de PDF](testing.md#the-pdf-corpus) comprueba chunks exactos de documentos
que exportaron herramientas reales; este benchmark mide muchos más documentos con
números, de modo que un cambio que lee mejor un tipo de PDF y peor otro muestra
ambas cosas.

## Los documentos { #the-documents }

`evals/parsing/pdf/` contiene 126 PDF, todos inventados para el benchmark. La
mayoría se escribe a partir de una descripción (`spec.py`) con varios productores,
así que las mismas palabras y la misma estructura llegan como las escriben
herramientas distintas:

| Productor | Cómo se hace el PDF |
|---|---|
| `story` | El escritor HTML de PyMuPDF, como lo haría un generador de informes |
| `chrome` | Chrome imprimiendo el mismo HTML (viñetas vectoriales, sus propias fuentes) |
| `writer` | LibreOffice Writer exportando un `.docx` construido a partir de la descripción |
| `scan` | Uno de ellos convertido en píxeles, con ruido, inclinación o una capa de OCR |
| `draw` | Construido a mano con PyMuPDF, para lo que ningún productor dibuja a petición |
| `raw` | Bytes que no son un PDF en absoluto |

| Categoría | Casos | Qué contienen |
|---|---|---|
| `text` | 13 | Prosa, tamaños, tipografía, polaco, alemán, griego y ruso, escrituras CJK y de derecha a izquierda |
| `headings` | 3 | Cuatro niveles de título |
| `lists` | 3 | Viñetas, números y tres niveles de anidamiento |
| `formatting` | 3 | Negrita, cursiva, enlaces, avisos en rojo y resaltados |
| `layout` | 7 | Dos y tres columnas, un informe largo |
| `tables` | 30 | Cuadrícula, solo líneas, sin líneas, cebra, celdas combinadas y vacías, anchas, largas, leyendas |
| `pictures` | 5 | Imágenes con leyenda, una cuadrícula de ellas |
| `vectors` | 4 | Un diagrama de flujo, un gráfico de barras, decoración, cinco mil marcas pequeñas |
| `scans` | 6 | Limpio, con ruido, una tabla, dos columnas, una capa de texto, medio escaneado |
| `robustness` | 17 | Cifrado, truncado, una tabla xref rota, girado, formularios, fuentes Symbol, A0, una tarjeta de visita, no es un PDF |
| `scale` | 1 | Doscientas páginas cortas |
| `hard` | 34 | Lo que la gente sube de verdad, abajo |

Los casos `hard` son los que rompen los analizadores: títulos con letras
espaciadas, líneas cortadas con guion, caracteres de ancho cero dentro de
palabras, subíndices y superíndices, una tabla apaisada, columnas que interrumpe
una tabla, diapositivas, una factura y texto blanco sobre una franja oscura.

También hay un flujo de contenido dibujado al revés, palabras dibujadas en orden
aleatorio, texto dibujado carácter a carácter, una marca de agua y un sello, texto
sobre una foto, texto fuera de la caja de recorte, objetos de formulario
anidados, un flujo que miente sobre su longitud, páginas en blanco, una página
boca abajo, una capa de OCR sobre una página digital, dos mil etiquetas de mapa y
un informe en letra monoespaciada maquetado con espacios.

`cases.py` y `hard.py` guardan la verdad de cada caso: su texto en orden de
lectura, sus títulos, listas y tablas, cuántas imágenes hay que preguntar al
modelo que describe, qué se puede leer u omitir (las etiquetas de un gráfico), qué
nunca debe llegar al índice (una dirección `javascript:`) y si el PDF debe leerse
o rechazarse.

## Los runners { #the-runners }

Cada PDF pasa por `DocumentProcessor.process_file`, el camino de una subida, con
un modelo que describe imágenes que responde `A picture.` y cuenta cuántas veces se
le preguntó. Cada análisis se ejecuta en un proceso hijo propio con un plazo, así
que un fallo en código nativo o un bloqueo es un caso fallido y no una ejecución
muerta, y la memoria medida es solo la de ese análisis.

| Runner | Analizador |
|---|---|
| `pymupdf` | PyMuPDF, OCR desactivado (su OCR es un modelo de visión) |
| `liteparse` | LiteParse, OCR desactivado |
| `liteparse-ocr` | LiteParse con su propio Tesseract |

El runner con OCR lee el modelo inglés de `tessdata_fast` 4.1.0, el que instalan
`tesseract-ocr-eng` de Debian y `tesseract` de Homebrew. El harness lo descarga
una vez de GitHub en `evals/parsing/tessdata/` y comprueba su SHA-256, así que
todas las máquinas puntúan el OCR con el mismo modelo.

## Qué se mide { #what-is-measured }

Cada medida es una proporción entre 0 y 1, salvo el error de imágenes, y se
calcula sobre palabras sin distinguir mayúsculas, así que el markdown que las
rodea nunca cuenta a favor ni en contra de un analizador.

| Medida | Qué dice |
|---|---|
| resultado | `ok` (volvió texto), `refused` (un `ValueError` o `RuntimeError` explicado), `crash` (cualquier otra excepción) o `timeout`. Un fallo o un timeout siempre suspende |
| `content_f1` | Precisión y exhaustividad de las palabras del análisis frente a las del documento. La exhaustividad es texto perdido; la precisión, texto inventado o que se quedó |
| `order` | Uno menos la distancia de edición entre las dos secuencias de palabras, sin las palabras sobrantes del análisis |
| `heading_f1`, `heading_level` | Las palabras de las líneas de título y la proporción encontrada en el nivel correcto |
| `list_f1`, `list_depth` | Las palabras de los elementos de lista y la proporción encontrada a la profundidad correcta |
| `table_cell_f1`, `table_rows` | Las palabras de las celdas y la proporción de filas leídas como una fila con las celdas correctas en sus columnas, una celda vacía en su sitio |
| `picture_error` | Cuántas imágenes de más o de menos se enviaron al modelo que describe |

Las tres F1 se calculan en cada caso que puntúa estructura, también en uno sin
encabezados, listas ni tablas: ahí el conjunto esperado está vacío, así que la
prosa leída como elementos de lista o un bloque de código enmarcado leído como
tabla puntúa 0. El nivel, la profundidad y las filas necesitan algo con qué
compararse y se omiten.

## Ejecutarlo { #running-it }

```bash
make eval-parsing                                   # todos los runners, un informe en results/
make eval-parsing-check                             # lo mismo, falla ante una regresión
EVAL_ARGS="--runner pymupdf --case table" make eval-parsing
```

Una ejecución tarda unos cinco minutos en doce núcleos. Imprime una tabla por
runner y categoría y escribe el informe completo, una fila por análisis, en
`evals/parsing/results/` como Markdown y JSON. `generate.py` vuelve a escribir los
PDF; un caso cuyo productor no está instalado (Chrome, LibreOffice) conserva su
PDF confirmado en el repositorio.

## La barrera { #the-gate }

`evals/parsing/baseline.json` guarda el resultado y las medidas de cada análisis.
`make eval-parsing-check` falla ante un fallo o un timeout, ante un resultado
distinto del que la línea base aprobó, ante una medida que ya no se toma y ante
cualquier medida por debajo de su valor guardado en más de 0,005 (0,03 para el
runner con OCR, cuyos últimos dígitos pueden variar entre máquinas). También falla
una imagen más enviada al modelo que describe. Un caso que la línea base no
contiene falla hasta que se añade, así que un caso nuevo se revisa una vez antes
de proteger nada.

El job `parsing-eval` de CI ejecuta la comprobación en cada pull request que puede
cambiar el backend. Un cambio que mueve un análisis a propósito confirma con él la
nueva línea base, escrita con `EVAL_ARGS=--update-baseline make eval-parsing`, y el
diff de `baseline.json` es la revisión de lo que se movió.

`backend/tests/test_parsing_eval.py` hace cumplir al propio harness su contrato:
la aritmética, la barrera y que cada caso tenga su PDF y su entrada en la línea
base.

## Dónde están los analizadores { #where-the-parsers-stand }

Los 378 análisis dan el resultado que espera su verdad, y ninguno falla. Las
medias sobre todos los casos:

| Runner | contenido | orden | títulos | listas | celdas | filas |
|---|---|---|---|---|---|---|
| `pymupdf` | 0.999 | 0.995 | 0.640 | 0.932 | 0.763 | 0.762 |
| `liteparse` | 0.994 | 0.987 | 0.977 | 0.534 | 0.970 | 0.956 |
| `liteparse-ocr` | 0.993 | 0.980 | 0.977 | 0.534 | 0.970 | 0.956 |

Donde las medias se quedan cortas, la causa se conoce:

- **PyMuPDF** lee los títulos de las etiquetas de un PDF o de su esquema, nunca
  del tamaño de la letra, así que los PDF `story` sin etiquetar no tienen ninguno.
  Encuentra una tabla por sus líneas, así que una tabla dibujada solo con líneas
  horizontales o sin líneas, entre ellas la de una factura, se lee como texto.
- **LiteParse** escribe los elementos de una lista de Chrome como un párrafo, lee
  dos veces una página digital con una capa de OCR invisible encima, pega
  etiquetas de mapa muy cercanas y lee dos columnas que interrumpe una tabla de
  través sobre la tabla.
- **El OCR** conserva las palabras de un escaneo con ruido o a dos columnas, pero
  no siempre su orden.
- **Todos los analizadores** pierden el título de arriba de cada página del caso
  de doscientas páginas, `Entry 1`, `Entry 2` y así sucesivamente: una línea que se
  repite de página en página y solo cambia su número parece un encabezado
  corrido, y la regla del texto corrido la elimina.
