---
source_sha: "4fbc611987a6"
---

# La sandbox { #the-sandbox }

Un contenedor en el que un agent puede escribir archivos y ejecutar comandos.

Es como un run lee la hoja de cálculo que alguien adjuntó, dibuja una gráfica,
clona un repositorio o guarda notas entre mensajes.

!!! info "Entornos gestionados publicados"

    AgenticOS utiliza el cliente publicado `pydantic-ai-backend` y la imagen `ghcr.io/vstorm-co/sandboxd` en la versión `0.3.0`. Compose descarga la imagen publicada; no hace falta compilar desde Git. En hosts externos, ejecuta la versión correspondiente del daemon antes de activar sesiones gestionadas de Browser o Computer. Al actualizar, mantén alineados el archivo lock congelado de Python y la versión de la imagen del servicio.

!!! danger "Esta es la única parte de la plataforma que ejecuta código que nadie de aquí escribió"

    Por eso esta página dedica tanto espacio a lo que *contiene* una sandbox como
    a lo que hay dentro de una.

Esta página es el cuadro completo: qué se ejecuta dónde, qué es una sesión, qué
entornos puede pedir un agent y cómo cambiarlos, qué aísla una organización de
otra, y cuánto sobrevive cada cosa.

[Configuración](configuration.md#the-services-own-settings) es la referencia
variable por variable.

Los despliegues Podman usan la [ruta manual con Docker Compose](deploy.md#podman-support)
y un override adicional para el socket sandbox y los permisos del workspace.
El inicio rápido admite Docker; `podman-compose` 1.6.0 no está soportado.

## Qué se ejecuta dónde { #what-runs-where }

Tres procesos, y la disposición es el modelo de seguridad:

```mermaid
flowchart LR
    B["app - the API<br/><i>no docker.sock</i>"] -->|HTTP + SANDBOXD_TOKEN| S["sandboxd<br/><i>holds /var/run/docker.sock</i>"]
    S -->|start a container| D[["the host's Docker daemon"]]
    D --> C["a session's container<br/><i>a sibling of sandboxd, not a child</i>"]
```

- **El contenedor de la API no tiene ningún socket de Docker.** Esa es toda la
  razón por la que `sandboxd` es un servicio aparte y no una llamada a una
  librería: ejecutar un contenedor requiere el daemon, y alcanzar el daemon
  equivale a ser root en el host.
- **`sandboxd` tiene el socket y le pide al daemon _del host_** que arranque un
  contenedor. Así que una sandbox es un **hermano** de `sandboxd`, no un
  contenedor dentro de él. Aquí no hay Docker-in-Docker, nada es `--privileged`
  y no corre ningún daemon anidado.
- Por eso el directorio del workspace se monta con bind **en la misma ruta en
  ambos lados**: `sandboxd` lo crea, luego pide al daemon que lo monte, y el
  daemon resuelve esa ruta en el host. Un volumen con nombre, o una ruta que solo
  existe dentro del contenedor `sandboxd`, se rechaza con `mounts denied`.

`sandboxd` es el servidor de [`pydantic-ai-backend`](https://github.com/vstorm-co/pydantic-ai-backend),
distribuido como `ghcr.io/vstorm-co/sandboxd`; el backend habla con él por HTTP
con el token que hay en `SANDBOXD_TOKEN`. Los demás backends de sandbox -las
conexiones `daytona`, `e2b` y `boxd`, y `state`- son servicios alojados y un documento en
Postgres, y ninguno implica nada de lo anterior; tampoco el ordenador propio de la
persona (ver [Más allá de sandboxd](#beyond-sandboxd)).

`sandboxd` también puede ejecutarse en una máquina propia, lejos de la API y de
la base de datos, como una segunda conexión junto a la local:
[Ejecutar los sandboxes en una máquina propia](howto/remote-sandbox.md).

### Archivos del proyecto en vivo en el sandbox del agente { #live-project-files-in-the-agent-sandbox }

Un host sandboxd 0.2.40 configurado para ello expone los archivos del proyecto
elegido dentro del contenedor privado del agente de conversación/ejecución en
`/project/<UUID de concesión inmutable>`. Conserva imagen, paquetes y workspace
propios. Cada comando recibe `PROJECT_DIR`; las rutas relativas siguen usando su
workspace normal. El gateway autenticado sirve los datos en vivo, incluidos
proyectos almacenados en la base de datos, sin copiarlos al agente. El ejecutor
explícito del proyecto sigue siendo una opción separada.

El operador activa juntos `SANDBOXD_FILESYSTEM_GATEWAY_URL` y
`SANDBOXD_FILESYSTEM_EXPORT_IMAGE`, con contenedores retenidos y raíz de workspace
duradera. La imagen del exportador tiene la misma versión fijada de sandboxd que el
SDK. La URL termina en `/api/v1/project-filesystem` y debe ser accesible desde
sandboxd y su puente privado auxiliar. Puede usarse una URL HTTPS accesible del API;
nombres internos de Compose como `api` no están disponibles en el puente aislado.
`host.docker.internal:<puerto>` exige un API ligado a una interfaz accesible desde
Docker; un puerto publicado solo en loopback de producción no basta.

En Compose, añade `-f docker-compose.project-filesystem.yml` después de los archivos base y proxy al activar montajes en vivo. `scripts/deploy.sh` genera la misma configuración fuera del checkout cuando ambas opciones están configuradas, conserva la reversión a versiones anteriores y rechaza la configuración parcial. Solo sandboxd recibe un puente de salida separado; se mantienen la red privada de datos, el aislamiento de agentes y la ausencia de puertos publicados del supervisor.

La función permanece desactivada hasta configurarla. Los clientes no eligen rutas
del host, imágenes ni direcciones del gateway. El auxiliar no publica puertos; el
agente no entra en su puente ni recibe FUSE o privilegios adicionales de montaje.
Sesiones antiguas sin montaje requieren recuperación explícita conservando sus
archivos. Scopes y proveedores incompatibles rechazan comandos del proyecto en vez
de usar otros archivos. Reiniciar el auxiliar invalida handles NFS y detiene al
agente hasta recuperar explícitamente el sistema de archivos; no crea un reemplazo
vacío.

El almacenamiento nativo necesita atributos extendidos duraderos y enlaces duros
atómicos; son compatibles el almacenamiento Linux verificado y el proveedor state en
base de datos. Los bind mounts de macOS pueden rechazar los requisitos nativos. No se
admiten enlaces simbólicos ni cambios de propietario.
[Proyectos](projects.md#what-an-agent-gets-in-a-project) describe el acceso por
concesión y el ejecutor explícito opcional del proyecto.

### El servicio y el backend cambian juntos { #the-service-and-the-backend-move-together }

El servicio y el cliente del backend salen de la misma versión de
`pydantic-ai-backend`, y un cliente llama a rutas que solo sirve su propia
versión. Por eso cada archivo compose fija la imagen exactamente en la versión de
`backend/uv.lock`, y una prueba del backend falla cuando los archivos compose o el
inventario de licencias nombran otra. Sube el lock, los archivos compose y el
inventario en un solo cambio. Un pin nuevo es una etiqueta que el host todavía no
tiene, así que `make dev` y `scripts/deploy.sh` la descargan en el siguiente
arranque.

El pin vive en el checkout, no en `AGENTICOS_VERSION`, así que un host que fija
o revierte el backend a mano hace también checkout de la etiqueta de esa release ([Fija una release](deploy.md#the-images)).
Una instalación sin checkout, como la que prepara `scripts/quickstart.sh`, descarga
en su lugar el `docker-compose.yml` de esa release ([Instalación](install.md)).

El actualizador del host lleva la nueva versión fijada junto con su release.
Rechaza una imagen distinta de la del lock de la release, una release que cambia
los volúmenes, los puertos o el usuario del servicio, y un exportador de archivos
de proyecto en vivo que se queda en otra versión
([guía del operador](https://github.com/vstorm-co/agenticos/tree/main/deploy/updater#sandbox-service-versions)).

El estado conservado se queda en el host: pasar entre
0.3.0 y 0.4.0 con contenedores conservados mantuvo los archivos de un workspace
con nombre, su directorio personal persistente y un perfil de Browser conservado
en ambas direcciones. Los tokens de sesión emitidos antes de recrear el servicio
se rechazan después; la plataforma solo guarda identificadores de sesión y se
vuelve a conectar con el token propio de la conexión.

Una etiqueta móvil ya lo rompió una vez (#2484). Un `sandboxd:0.2` en caché
servía una API más antigua que la que hablaba el cliente, y cada comando fallaba
como `sandboxd session '…' is gone`, aunque la sesión seguía viva. La plataforma
ahora distingue los dos casos. Cuando un 404 trae el `{"detail":"Not Found"}`
desnudo de FastAPI en lugar del `No such session` propio del servicio, lee el
índice del servicio en `/`. Si al índice le falta una ruta que el cliente
necesita, la llamada a la herramienta falla y al agente se le dice:

```text
The sandbox service does not serve /sessions/{session_id}/run,
/sessions/{session_id}/runs/{run_id}/stop - its version does not match this
platform (expected <version>). Run ghcr.io/vstorm-co/sandboxd:<version> and
redeploy it
```

La misma comprobación trata un `409` al conectar una referencia de sesión guardada
antes de actualizar: un servicio antiguo puede rechazarla aunque la sesión exista.
Solo un endpoint ausente confirmado convierte el conflicto en un error de versión;
los conflictos normales y los índices inaccesibles conservan el error original.

El mensaje omite la dirección del servicio, que los miembros y el modelo quizá no
puedan ver; el backend la registra como `sandboxd_version_mismatch`. La sesión no
se da por perdida, pero la conversación olvida la referencia que guardaba: un
servicio más antiguo se niega a adjuntarse por referencia a una sesión viva. El
siguiente turno abre la sesión por su nombre, así que tras la actualización la
conversación retoma la misma sesión si el servicio la conservó.

`agenticos cmd doctor` hace la misma comprobación en cada conexión registrada y
nombra la imagen que hay que ejecutar. Vuelve a desplegar la pila que ejecuta el
servicio: `scripts/deploy.sh` en producción (arranca el perfil `sandbox` cuando
`SANDBOXD_TOKEN` está definido), `make dev` en un portátil. `make prod` no toca el
servicio, porque no arranca ese perfil; en una pila arrancada así, descárgalo y
recréalo tú mismo:

```bash
docker compose --env-file backend/.env -f docker-compose-prod.yml --profile sandbox pull sandboxd
docker compose --env-file backend/.env -f docker-compose-prod.yml --profile sandbox up -d sandboxd
```

!!! danger "El token equivale a root"

    Quien lo tenga puede arrancar contenedores en ese host. Trátalo como el
    socket de Docker delante del que está.

`make sandbox-token` genera uno en `backend/.env` una sola vez y luego lo deja en
paz, porque regenerarlo deja huérfano cada workspace que el servicio esté
guardando en ese momento. Esa es también la razón de que el dashboard propio del
servicio esté apagado (`SANDBOXD_UI_ENABLED: 0`): esa página pide a una persona
que pegue el token en un navegador.

## El workspace de un agent nuevo { #a-new-agents-workspace }

Un agent nuevo empieza con un workspace que su organización puede publicar. El
workspace de contenedor de la plantilla inicial se mantiene cuando la organización
tiene una conexión de sandbox por defecto, o cuando este despliegue ejecuta
`sandboxd` y la organización tiene un owner bajo el que registrarla: la primera
publicación crea entonces esa conexión. Si no, el agent empieza en el workspace
almacenado `state`: archivos sin shell, que no necesita nada, así que un agent nuevo
se publica en un despliegue sin servicio de sandbox.

El catálogo de capabilities del que parte el Builder y la instalación de una
plantilla lo preguntan por organización, y la respuesta se guarda durante un
minuto. Un `sandboxd` que debería responder y no lo hace queda en el log como
`sandbox_service_not_answering`, y el agent empieza en `state`. Un agent ya guardado
conserva su spec.

Una publicación rechazada por falta de sandbox ofrece una corrección junto al
motivo. **Switch the workspace to Files** reescribe el borrador sobre el workspace
`state`, lo guarda y lo comprueba de nuevo. **Stop sharing what this agent cannot
share** hace lo mismo con una lista de compartición de la delegación que nombra una
capability que el agent ya no tiene, y quita también `subagents`, que un delegado
nunca hereda. Ninguna publica: eso sigue siendo un clic
aparte. Los códigos llegan en `details.fixes` del rechazo (ver
[arquitectura](architecture.md#a-refusal-that-names-a-field)).

## Una sesión, y qué comparte una { #a-session-and-what-shares-one }

!!! abstract "Un contenedor por sesión, nunca uno para todos"

    Lo que la clave de una sesión agrupa —scope, organización, tipo de backend y
    host— es exactamente lo que decide qué runs comparten un contenedor y un
    directorio.

Una sesión se identifica por una clave que deriva el backend, y esa clave es lo
que decide qué se comparte:

```
xc-4f2a91c8-7b3e5d10-9c1f…      backend · scope · organization · host · subject
^^                              `x` a container service, `d` a document; `c` the conversation scope
```

El **scope** es un campo del spec del agent: `run`, `conversation`, `channel`,
`user` o `agent`. Así que `conversation`, la elección habitual, significa un
contenedor y un directorio por chat; `agent` significa que todos los runs de ese
agent comparten uno.

`user` es de la persona que inició sesión, así que un run que sustituye a alguien
no tiene ninguno: el visitante de un widget y el disparo de un trigger se rechazan
en lugar de recibir el workspace del publicador o del creador — salvo que el
trigger [se ejecute como su creador](concepts.md#unless-its-creator-lets-it-run-as-them).

La clave es también el **nombre** de la sesión en el host —el id de una sesión de
`sandboxd`, el nombre de un sandbox de Daytona—, así que cada run de un scope la
abre por ese nombre: el primero la crea y los demás se conectan a ella, también los
concurrentes, y nada tiene que guardar el id propio de un proveedor antes de que el
segundo run pueda encontrarla.

**Una vez abierta una sesión, un run posterior solo se conecta a ella.** La fila del
workspace la registra cuando termina el run que la abrió, y el siguiente run pide al
host esa sesión y no el nombre. Una sesión cuyos archivos se purgaron —barridos por
`SANDBOXD_WORKSPACE_TTL`, un host reconstruido— se notifica entonces al agente como
perdida, en lugar de sustituirse en silencio por una vacía en la que seguiría
trabajando. La fila la olvida al final de ese run, así que el turno siguiente empieza
una sesión nueva.

También se agrupan en la clave: qué **tipo de backend** y qué **host** alojan el
workspace. Un documento `state` y el volumen de un contenedor no son la misma
cosa con distinto nombre, y tampoco lo son dos instalaciones de `sandboxd`:
registrar un segundo host y marcarlo como el predeterminado de la organización
movía antes cada workspace existente sin que nadie editara un spec.

Lo que separa un tenant de otro:

- un **contenedor propio** y un **directorio propio en el host** por sesión;
- las claves de sesión derivan de `uuid4`, así que son inadivinables: el prefijo
  legible de la organización sirve para leer un dashboard, **no** es la frontera;
- la comprobación de organización en cada fila que produce esas claves, que es lo
  que la frontera realmente es;
- el `tenant` (el id de la organización) enviado al abrir la sesión, que el
  servicio cuenta contra `SANDBOXD_MAX_SESSIONS_PER_TENANT` (10) dentro de un
  pool de `SANDBOXD_MAX_SESSIONS` (20), así que una organización no puede
  quedarse con la instalación. Por encima del techo el servicio rechaza con
  `already holds 10 of 10`.

### Su reloj es el de la persona { #its-clock-is-the-persons }

Una imagen de sandbox mantiene UTC. Para que `date`, el `datetime.now()` de un script
y la hora de modificación de un archivo marquen la hora de la persona para la que es
un run, cada comando que ejecutan allí las herramientas del agent - la shell, la
ejecución de código, el coding agent, el escritorio de computer use - recibe `TZ`
con una zona IANA, elegida al empezar el run:

1. el `time_zone` propio del agent, cuando nombra una zona y no `system` ni `user`;
2. la zona de la persona: la que su navegador informó para este chat, o la guardada
   en su cuenta;
3. el [`TIMEZONE`](configuration.md) del despliegue, `UTC` mientras un operador no lo
   configure.

La zona viaja con cada comando, no con el contenedor: `sandboxd` no acepta ajustes de
contenedor de un cliente, y una sesión puede atender runs de personas en zonas
distintas. Un comando que fija `TZ` por sí mismo conserva el suyo. Solo se usa un
nombre escrito como lo escribe la base de datos tz, porque los archivos de zona del
contenedor distinguen mayúsculas y un `TZ` desconocido se lee como UTC sin aviso. El
propio ordenador de la persona no se toca; ya mantiene su hora.

El [navegador web](reference/capabilities.md#browser-automation) informa la misma zona
cuando su propio `timezone` está vacío. Un navegador o escritorio que sigue abierto
con un chat privado no lo abre el run, así que conserva su propio reloj.

## Qué entornos puede pedir un agent { #which-environments-an-agent-may-ask-for }

**Se distribuyen dos runtimes, y están definidos en este repositorio**:
`backend/app/core/catalog/sandbox_runtimes.json`.

|                     | `workbench` — 1,93 GB, construido en unos 65 s en un host caliente                                                                                        |
| ------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Construido sobre    | `python:3.12-slim`                                                                                                                                        |
| Lenguajes           | Python 3.12; Node 24.19.0 LTS con npm 11 y `tsx` para TypeScript                                                                                          |
| Coding agents       | Claude Code 2.1.288 y Codex 0.160.0, para el [coding agent](reference/capabilities.md#coding-agent)                                                       |
| Herramientas        | `git`, `curl`, `ripgrep`, `fd`, `jq`, `less`, `procps`, `unzip`, `zip`, `uv`, `pdftotext`/`pdfinfo`                                                       |
| Lectura             | **liteparse** (`lit`) — PDFs e imágenes a texto o markdown, OCR incluido; `poppler-utils` para la vía rápida de la capa de texto y un recuento de páginas |
| Documentos          | `pypdf`, `python-docx`, `openpyxl`, `python-pptx`, `reportlab`; **LibreOffice** headless para la conversión y los formatos antiguos                       |
| Datos               | `pandas`, `duckdb`, `tabulate`                                                                                                                            |
| Gráficas e imágenes | `matplotlib` (Agg), `pillow`                                                                                                                              |
| Web                 | `httpx`, `requests`, `beautifulsoup4`, `lxml`, `markdownify`                                                                                              |
| Otros               | `pyyaml`                                                                                                                                                  |
| Memoria             | 2 GiB                                                                                                                                                     |
| Red                 | sí                                                                                                                                                        |

|                  | `desktop` — para [computer use](reference/capabilities.md#computer-use)                          |
| ---------------- | ------------------------------------------------------------------------------------------------ |
| Construido sobre | `python:3.12-slim`                                                                               |
| Escritorio       | Xvfb en el display `:0`, XFCE, Firefox ESR; `xdotool` y `scrot`, que lo manejan y lo fotografían |
| Herramientas     | `git`, `curl`, `jq`, `procps`, `unzip`                                                           |
| Memoria          | 2 GiB                                                                                            |
| Red              | sí, para que el navegador que lleva pueda abrir una página                                       |

Dos en lugar de ocho, y la razón es `prewarm`: el servicio construye **todas** las
entradas de su lista de permitidos al arrancar, así que ocho alias son ocho
`pip install` en un arranque que nadie mira, ocho imágenes cacheadas en el host, y
un agent al que se le pide leer un PDF recibiendo el alias que su spec resultara
nombrar. `workbench` está construido para ser la respuesta a _escribe y ejecuta
algo de código, lee lo que adjuntó el usuario, dibújalo, trae una página_, y es el
primero, así que es lo que recibe un agent que no nombra ningún runtime.

`desktop` es lo único que `workbench` no puede ser: una pantalla que un agent con
`computer_use` mira y en la que hace clic. Su escritorio arranca con la primera
captura del run, no con el contenedor.

Hasta #1040 este catálogo era `BUILTIN_RUNTIMES`, de la librería de la sandbox:
quince recetas, de las cuales un `sandboxd` arrancado por este proyecto permitía
tres. También significaba que añadir un paquete a una imagen era una publicación
de una dependencia, una subida de versión y un pin.

### Qué hay dentro, y qué deliberadamente no { #what-is-in-it-and-what-is-deliberately-not }

Medido sobre `python:3.12-slim` (205 MB), arm64:

- **liteparse viene de `pip`, y esa es toda la respuesta.** El wheel pesa 13,8 MB,
  lleva el binario de Rust y la CLI `lit`, **no tiene dependencias de Python** y
  trae OCR incorporado: medido en 1,3 s para un PDF de una página con OCR y 79 ms
  para un PNG. Así que `cargo install` (un toolchain de Rust), el paquete de npm
  (una segunda copia del mismo binario) y la build WASM (para navegadores) no
  aportan nada aquí.
- **LibreOffice, a +683 MB, y vale la pena.** Compra tres cosas que nada más de
  aquí da: `lit` puede leer los formatos antiguos `.doc`, `.xls` y `.ppt`, que es
  lo que un usuario de negocio adjunta de verdad; `soffice --headless
--convert-to pdf deck.pptx` renderiza una presentación que el agent construyó
  con `python-pptx`, que es como una presentación se convierte en algo que una
  persona puede abrir; y `--convert-to png` convierte una diapositiva en una
  imagen que el agent puede volver a leer y _mirar_, ya que aquí `read_file` es
  multimodal. Alrededor de un segundo por documento después del primero. Writer y
  Calc son +135 MB de esos 683 y están por una razón: una conversión ofimática que
  funcionara para presentaciones y no para documentos sería una excepción en el
  producto y una excepción en el prompt.
- **Solo funciona porque el runtime se _construye_.** LibreOffice crea un perfil
  de usuario en la primera ejecución, así que necesita una cuenta real con un home
  escribible, que es la que hace el constructor cuando `SANDBOXD_SANDBOX_UID` está
  fijado (`useradd --uid 10001 --create-home`). Ejecuta la misma imagen como un
  uid pelado sin entrada en passwd y cada conversión falla con
  `User installation could not be completed`. Esa es también la razón por la que
  un runtime de tipo `image` ya hecha no puede añadir LibreOffice sin más: las dos
  decisiones son una sola decisión.
- **Node desde nodejs.org, no desde apt.** El `nodejs npm` de Debian son +398 MB y
  trae npm 9; el tarball oficial son +239 MB _y_ está al día — y Node 20, que esta
  receta fijó al principio, está al final de su vida desde abril de 2026. La
  arquitectura se detecta en el comando, porque el mismo catálogo se construye en
  amd64 y en arm64.
- **`poppler-utils` (+67 MB) junto a liteparse, no en su lugar.** `lit` es el mejor
  lector —maquetación, tablas, markdown— y `pdftotext` es el más rápido en un PDF
  que ya tiene texto: un libro de 120 páginas en menos de un segundo. `pdfinfo` es
  la razón real de que esté aquí, porque un recuento de páginas en milisegundos es
  lo que convierte «extrae este libro» en un plan.
- **El OCR es el coste que importa, y está medido.** `lit` solo hace OCR de las
  páginas sin capa de texto, así que 120 páginas generadas cuestan una fracción de
  segundo; pero una página _escaneada_ cuesta **8,8 s**, con lo que un escaneo de
  300 páginas son unos 44 minutos contra un techo de 300 segundos por comando:
  matado, sin nada que enseñar. `--target-pages 1-40` lo acota (tres páginas
  escaneadas en 1,6 s), y `--no-ocr` sobre un escaneo **tiene éxito y devuelve 179
  bytes**: una respuesta casi vacía y silenciosa, que es el peor de los dos
  fallos. Ambos están en el briefing de más abajo, porque esta es exactamente la
  petición que hace un usuario: «resume este libro».
- **Sin `build-essential` (+94 MB) y sin `scikit-learn`/`scipy` (~200 MB).** Ambos
  están a un `uv pip install` de distancia en un runtime que tiene red. El coste de
  dejarlos fuera es una instalación la primera vez; el coste de hornearlos dentro
  lo paga cada host en cada arranque.
- **`requests` junto a `httpx`, y `tabulate` junto a `pandas`**, medio megabyte
  entre los dos: un modelo escribe `import requests` y `df.to_markdown()` de
  memoria muscular, y ninguno merece un script fallido y un reintento.
- **`tzdata` y `fonts-dejavu-core`** están en la capa de apt porque `python:slim`
  no tiene ninguno de los dos, así que `zoneinfo` lanza una excepción y
  `PIL.ImageDraw.text` no puede cargar una fuente; ambos verificados antes y
  después.
- **`env_vars` en lugar de una costumbre.** `MPLBACKEND=Agg`, `PYTHONUTF8=1`,
  `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1` son propiedades de la imagen;
  un run que tiene que acordarse de ellas es un run que no lo hará.

### Al modelo se le cuenta todo esto { #the-model-is-told-all-of-this }

Un contenedor no le sirve de nada a un agent que no sabe qué hay dentro.

Antes de #1040, un agent al que se le pedía una gráfica hacía `import plotly`, y
uno al que le daban un PDF escribía su propio extractor junto al `lit` que lo lee,
aprendiendo cada uno por las malas dentro de la petición de alguien.

**Y se le cuenta cómo trabajar, no solo qué hay instalado.**

La instrucción que se gana su sitio es la que nada más puede enseñar: _no leas un
archivo grande para ojearlo_. Extráelo una vez a un archivo de texto, `rg -n` para
encontrar los sitios que importan, `sed -n '400,460p'` para leer uno.

Un libro son miles de líneas y una respuesta necesita decenas de ellas. Un modelo
que se lleva todo eso a su propio contexto gasta el budget del run en páginas por
las que nadie preguntó. El mismo párrafo lleva las dos trampas de OCR de arriba,
porque un libro escaneado es donde caen las dos a la vez.

Así que cada run sobre un runtime que este despliegue distribuye lleva un párrafo
añadido a sus instrucciones: qué runtime le tocó, la lista de paquetes, la línea
de `lit`, qué convierte `soffice`, la única carencia (sin compilador de C) y si
tiene red.

Está **compuesto a partir del catálogo**, no escrito al lado. `runtime_briefing`
lee la lista de paquetes de la definición, así que un paquete añadido al archivo
llega al prompt en la misma edición que llega a la imagen. Solo lo que no se puede
derivar es prosa, en la lista `briefing` de la entrada.

Dos consecuencias que vale la pena conocer:

- Se añade **por run**, igual que el prompt de un binding de canal, porque qué
  runtime recibe un run se resuelve desde el spec, la conexión y el host cuando el
  run arranca. El spec publicado se queda como está.
- Un alias que este despliegue **no** distribuye no recibe párrafo alguno. Un host
  arrancado con una lista de permitidos propia no es uno cuyas imágenes podamos
  describir honestamente, y un prompt que adivina es peor que un prompt callado.

### Cambiarlo { #changing-it }

```bash
$EDITOR backend/app/core/catalog/sandbox_runtimes.json
make sandbox-runtimes          # writes SANDBOXD_RUNTIMES into all three compose files
docker compose up -d sandboxd  # prewarm rebuilds what the list now names
```

Una entrada tiene una de dos formas, nunca las dos:

```json
{
  "alias": "workbench",
  "description": "What it is for - shown in the connection dialog",
  "base_image": "python:3.12-slim",
  "setup_commands": [
    "apt-get update && apt-get install -y --no-install-recommends git"
  ],
  "packages": ["pillow"],
  "mem_limit": "2g",
  "needs_network": true
}
```

| Campo            |                                                                                        |
| ---------------- | -------------------------------------------------------------------------------------- |
| `alias`          | Lo que nombra un spec. Minúsculas, `[a-z][a-z0-9-]*`                                   |
| `description`    | Se muestra en el `Default runtime` del diálogo de conexión. Di para qué _sirve_        |
| `image`          | Una imagen ya hecha. Arranca en lo que tarda un pull, y no instala nada                |
| `base_image`     | Se construye una vez en el primer uso y se cachea después: la forma que puede instalar |
| `setup_commands` | Shell en tiempo de build, antes de los paquetes: una capa de apt, un instalador        |
| `packages`       | `pip`, instalados en tiempo de build. Necesita un `base_image`                         |
| `env_vars`       | Se fijan en cada contenedor de este runtime — `MPLBACKEND`, `PYTHONUTF8`               |
| `briefing`       | Frases que se le cuentan al modelo y que no se pueden derivar de los campos de arriba  |
| `mem_limit`      | La sintaxis propia de Docker (`2g`). Si falta, se aplica `SANDBOXD_MEM_LIMIT`          |
| `needs_network`  | Si una **sesión** sobre él tiene red. Una build siempre la tiene                       |

Cuatro cosas que el archivo no te dejará equivocar, o que te morderán si te saltas
esta sección:

- **`image` y `base_image` son excluyentes**, y una lista `packages` o
  `setup_commands` en una entrada con `image` se rechaza al importar. Aceptada,
  sería un runtime cuyos paquetes están en el catálogo, en el archivo de compose y
  no en el contenedor.
- **La primera entrada es la predeterminada** para un agent cuyo spec no nombra
  ningún runtime, así que el orden del archivo sostiene peso.
- **`network_mode` no se hereda.** `SANDBOXD_NETWORK_MODE` es de todo el servicio y
  cada archivo de compose distribuido lo pone a `none`, así que una entrada que
  instala algo en tiempo de ejecución necesita una red propia. `needs_network` es
  esa decisión, tomada una vez donde están los paquetes en lugar de recordada por
  archivo de compose; si se olvida, el fallo es un agent cuyo `uv pip install`
  agota el tiempo.
- **Una entrada malformada detiene el despliegue**, deliberadamente: el catálogo se
  valida al importar y no en el primer uso, porque un selector con un agujero lo
  descubre un usuario.

### Por qué el valor está además en los archivos de compose { #why-the-value-is-also-in-the-compose-files }

`SANDBOXD_RUNTIMES` es el **único** canal por el que el servicio acepta runtimes.
Un archivo de compose no puede llamar a un comando, así que el valor de ahí es una
copia generada, y la única pregunta que vale la pena responder es si puede
divergir: `backend/tests/test_sandbox_runtime_catalog.py` falla cuando lo ha
hecho, nombrando el archivo y diciéndote que ejecutes `make sandbox-runtimes`.

Generado _dentro de_ un archivo versionado en lugar de leído de un archivo aparte
al arrancar, porque `docker compose up` tiene que funcionar sin generar nada
primero; la alternativa es un despliegue tomando calladamente la lista de
permitidos por defecto de la librería.

Y no es un formulario del producto. `PUT /policy` cambia techos y tiempos de vida
en ejecución y rechaza deliberadamente la _composición_ de esta lista, junto con
`network_mode`, `oci_runtime`, `sandbox_uid`, `work_dir` y `persist_containers`:
nombrar una imagen es una decisión sobre aislamiento, y el token del servicio lo
tiene una aplicación y no quien administre el host. Cambiar la lista es un
reinicio.

### Dos listas en el producto, que responden a preguntas distintas { #two-lists-in-the-product-answering-different-questions }

El `Default runtime` **del diálogo de conexión** ofrece este catálogo —lo que los
archivos de compose le dieron al servicio—, rellenado antes de preguntar a ningún
host y marcado en cuanto uno ha respondido. El `Runtime` **del Builder del agent**
ofrece lo que el servicio de esa conexión permite _de verdad_, leído en vivo de
él, así que un alias que nombre es uno que la siguiente llamada a una tool
aceptará. Donde los dos discrepan, el segundo tiene razón: un host puede haberse
arrancado con otra lista de permitidos, y un despliegue que generó la suya es
justo el caso que no conviene dejar caer.

**Por eso se pregunta al host antes de guardar la conexión, y por eso al servicio
que arranca `make dev` se le puede preguntar sin ninguna clave.**

Añadir ese es el camino más común por el diálogo, y no nombra ninguna clave del
vault hasta el envío, así que no había nada con lo que probar y un servicio local
desactualizado podía registrarse con un runtime predeterminado que su primera
llamada a una tool rechaza.

!!! danger "Un sondeo sin clave recurre a `SANDBOXD_TOKEN` para dos direcciones y solo dos"

    Las dos que usa el propio archivo de compose de este proyecto. Ese token
    arranca contenedores en cualquier host que lo acepte, y un sondeo no debe ser
    nunca una forma de enviarlo a un sitio nuevo.

A cualquier otra dirección se le pregunta con una clave del vault, y solo cuando
un operador pulsa el botón.

## Cuándo aparece un contenedor { #when-a-container-appears }

**En la primera operación sobre el workspace: una tool que el agent llama allí, o
un archivo adjunto que se coloca en él.** Los skills del agent se escriben en el
workspace en ese momento, justo antes de la operación, y no mientras se prepara el
run, así que un turno que nunca usa la sandbox no abre sesión ni arranca un
contenedor. Un turno que sí la usa encuentra los skills ya en disco. Una lista de
sesiones aún puede mostrar una sandbox cuyo registro de actividad solo tiene
escrituras: una a la que se adjuntó un archivo y que luego quedó sin usar.

## Qué se hizo en una, y dónde vive ese registro { #what-was-done-in-one-and-where-that-record-lives }

**En la tabla propia de esta plataforma, `sandbox_operations`, no en el servicio.**

El servicio lleva un registro de actividad propio, y es un búfer circular de 200
entradas en la memoria de ese proceso. Lo que descartaba no se podía consultar,
una conversación trabajada durante todo el día había perdido su mañana, y
reiniciar `sandboxd` perdía todos los registros del host. Nada fuera de ese
proceso vio nunca las entradas (#1061).

Cada llamada al workspace ya pasa por esta aplicación —el run nos llama a
nosotros, nosotros llamamos al servicio—, así que el registro es nuestro.

`RecordingWorkspace` envuelve el workspace en el que trabaja el run, que es por lo
que añadir una novena tool no puede olvidarse de registrar. Registra lo que llegó
al sandbox —`read`, `write`, `ls_info`, `mkdir`, `remove` y `execute`—, así que una
tool que son varias operaciones aparece como cada una de ellas: un `edit_file` es
un `read` y un `write`; un `glob` o un `grep`, el `execute` del `find` o del `grep`
que ejecutó. `exists` y `stat` son preguntas y no operaciones, y un registro lleno
de ellas enterraría las escrituras que alguien vino a leer.

Lleva dos hechos que el servicio nunca podría, y son los dos que una auditoría
pide de verdad: **qué agent y qué run**. Ambos son `SET NULL` al borrar, porque el
registro de lo que ocurrió tiene que sobrevivir al agent que se borró después.

!!! warning "Una ruta, nunca una carga útil"

    `write` registra la ruta y que tuvo éxito. `execute` registra el comando y
    nunca su salida: una salida distinta de cero se registra como un fallo con su
    estado numérico (`exit 2`), el único hecho seguro sobre un comando fallido.
    `read` registra la ruta y un recuento de bytes.

    Estas filas las puede leer todo el que ve la sandbox, así que un registro con
    contenidos sería una forma de *leer* el trabajo de un agent en lugar de una
    auditoría de él: la misma línea que traza el servicio, trazada otra vez aquí.

    La única línea sobre el resultado la escribimos nosotros, nunca se cita de más
    abajo: el mensaje de una shell *es* la salida del comando (#423).

Las filas caen cuando la transacción del run hace commit, porque se escriben en la
sesión del propio run y no en una conexión por llamada a una tool. Así que las
operaciones de un turno aparecen juntas, un segundo después de que el turno
termine.

El marcador en vivo de la fila del dashboard sigue leyendo el búfer del servicio
exactamente por esa razón: responde a mitad de turno, donde el registro responde
una semana después.

`GET /api/v1/sandbox-connections/operations` lo pagina, y sus filtros acotan la
**consulta**: la búsqueda del diálogo, su filtro de operación y su interruptor de
solo fallidas son peticiones, así que un paginador sobre trescientas operaciones
tiene adónde paginar.

## Cuándo se paga una build { #when-a-build-is-paid-for }

`prewarm` está activo, así que la lista de permitidos se descarga y se construye
en segundo plano **mientras el servicio arranca** en lugar de dentro de la primera
petición de alguien: una build son diez segundos para arriba. Las imágenes se
cachean, así que un host paga una vez.

Un despliegue las construye aún antes. `scripts/deploy.sh` ejecuta el
`python -m pydantic_ai_backends.remote.prepare` de la biblioteca en un contenedor
de un solo uso de la nueva imagen de sandboxd, antes de reemplazar el servicio
viejo. Así, una versión que cambia un runtime paga la construcción mientras el
servicio viejo sigue atendiendo. Antes, el 18.10.2026, el primer chat con sandbox
tras una versión así esperó minutos, y cada petición de sesión respondió 409 hasta
que terminó la construcción. Una construcción que falla se reintenta tres veces
ahí y dos al arrancar. Un runtime que siga sin construir se construye bajo
demanda, como antes, y el log del despliegue lo nombra.

Mientras una sesión espera una construcción así, el chat lo dice encima del campo
de escritura: «Preparando el sandbox». Abrirla espera hasta diez minutos, no los 30
segundos de una petición normal.

Lo que queda por esperar: un runtime que el despliegue no pudo preparar, y un
host cuya caché de imágenes se vació. `SANDBOXD_PERSIST_CONTAINERS: true` quita
entonces casi todo lo demás: una sesión cerrada conserva su contenedor, así que la
siguiente sesión sobre ese workspace arranca sin build y con lo que el agent
instalara la última vez todavía instalado.

## El aislamiento, sin rodeos { #isolation-plainly }

Lo que se sostiene:

- la sandbox no puede ver el socket de Docker; solo `sandboxd` puede;
- ninguna red en absoluto salvo que el runtime la pida, y los dos runtimes que
  se distribuyen la piden;
- 2 CPUs, 512 procesos y un `tmpfs` de 64 MiB en `/tmp` por sandbox, más
  `SANDBOXD_EXECUTE_TIMEOUT` (300 s) en cada comando y `SANDBOXD_MAX_READ_BYTES`
  (100 MiB en Compose) en cada lectura;
- `SANDBOXD_SANDBOX_UID: 10001` — una sandbox corre como un usuario sin
  privilegios y no como root, y cada archivo que un agent escribe pertenece a ese
  uid en el host. **Tiene que ser el uid del propio servicio**: abrir una sesión
  hace `chown` del workspace a este usuario, y un `sandboxd` sin privilegios solo
  puede hacerlo para sí mismo, así que un número distinto falla en la primera
  sesión y no al arrancar. Se aplica a un runtime que este despliegue
  _construye_: una imagen ya hecha no tiene esa cuenta ni un virtualenv, así que
  un agent dentro de una no podría instalar nada.

Lo que queda, dicho en lugar de dado por supuesto:

1. **El token del servicio equivale a root.** Ver más arriba.
2. **Escapar del contenedor es escapar al host.** `runc` normal; `oci_runtime`
   puede nombrar uno con sandbox (el `runsc` de gVisor) allí donde un despliegue
   quiera ese trato.
3. **Un runtime con red puede alcanzar los puertos publicados en el host.**
   `docker-compose.yml` publica Postgres y Redis para el desarrollo local, con
   `postgres/postgres`; `docker-compose-prod.yml` no publica ninguno.

!!! warning "Una salvedad de portátil, pero compruébala antes de copiar el archivo de compose local"

    `docker-compose.yml` publica Postgres y Redis con `postgres/postgres`, y
    los dos runtimes que se distribuyen tienen red. En un host compartido eso es
    alcanzable desde dentro de una sandbox; `docker-compose-prod.yml` no publica
    ninguno.

## Qué muestra el navegador de archivos, y qué deja fuera { #what-the-file-browser-shows-and-what-it-leaves-out }

**Documents** (`/documents`) lista lo que un agent guarda **para una persona**, que no es el mismo
conjunto que lo que hay en el volumen. Tres prefijos se descartan de cada listado
que lee una persona —la lista de todos los archivos, los archivos de una carpeta,
el panel de una conversación y los recuentos de archivos—:

- `skills/` — el cuerpo de un skill y sus recursos, escritos al principio de cada
  run que tiene skills y workspace. Ahí hacen falta: un recurso es un script que la
  shell ejecuta, y `collect_changes` compara estos archivos para hacer una
  propuesta que alguien acepta. Se quitaron una vez porque el listado era casi solo
  eso, que era la queja correcta sobre la cosa equivocada (#1064).
- el directorio de desbordamiento, donde se escribió la salida desbordada de una
  tool.
- `.agenticos/` — los eventos de una tarea del coding agent y la sesión que
  continúa la siguiente.

También las carpetas que llena una toolchain, estén donde estén: `.venv`, `venv`,
`node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`,
`.tox`, `.git`, `.next` y `.cache`. Un coding agent que montó una app de FastAPI
puso mil en la página, entre la docena de archivos que escribió.

Un recuento también tiene que descartarlos, o un workspace que informa de cuatro
archivos donde se ve uno es un recuento que nadie puede comprobar.
**Todos los archivos** agrupa lo que queda por el workspace que lo guarda, lo más
reciente primero, bajo la conversación a la que pertenece: archivos sueltos y
adjuntos como filas, cada carpeta de primer nivel como una fila con sus primeros
archivos, y un enlace a la carpeta para el resto. Los archivos más recientes se
muestran en vista previa sobre los grupos, y una búsqueda lista sus resultados
planos.

### De quién es el workspace, y quién más puede verlo { #whose-workspace-it-is-and-who-else-can-see-it }

Dos respuestas, y la tabla lleva las dos.

`access_label` es el **scope** en palabras: «todo el que habla con este agent»,
«quien esté en esa conversación». No nombra a nadie, que es exactamente la
pregunta que un operador tiene sobre un workspace con scope de agent que comparten
seis personas.

Así que la fila lleva además `owner_name`: el correo de una cuenta, o el id de
plataforma de un dueño que llegó por un canal y no tiene cuenta aquí. Se dibuja
como palabras y nunca como un enlace, porque la mitad de ellos no son cuentas a
las que enlazar. Y es nulo para todos los scopes menos `user`, el único que
registra un dueño siquiera: tres de los cuatro honestamente no tienen ninguno, y
la columna lo dice en lugar de repetir el scope.

### Un archivo dice quién lo puso ahí { #a-file-says-who-put-it-there }

`uploads/` es donde cae un adjunto, así que una ruta bajo él es un archivo que
**adjuntó una persona**, y cualquier otra cosa es trabajo propio del agent. Se
ofrece como filtro y se dice en la tarjeta.

Es la única señal disponible: un host no registra autor, y el documento de estado
tampoco. Su límite viene de ahí: un agent que escribe dentro del propio `uploads/`
es indistinguible de una persona, y nada se lo impide.

### Listar un contenedor cuesta viajes de ida y vuelta, así que dos cosas están acotadas { #listing-a-container-costs-round-trips-so-two-things-are-bounded }

El `ls` del archivo lee un directorio, así que el listado pide al host su `tree`:
una petición, recorrida en anchura sobre el propio disco del host, seis niveles de
profundidad como mucho, parando a las 2.000 entradas, porque un host con un
`node_modules` no debe convertir un workspace en diez mil filas.

**Las dos cotas se informan.** La página de un workspace dice claramente que esto
no es todo archivo, porque un árbol que se detiene sin decirlo es uno que alguien
lee como todo lo que el agent guarda.

Un directorio que no responde se salta, y el listado avisa de que está incompleto.
Solo si se niega la _raíz_
el workspace se vuelve ilegible, porque una carpeta a la que el agent quitó los
permisos no es un host que nadie pueda leer.

Y la miniatura de una imagen es un `read_bytes` para ese archivo: el sufijo y el
tamaño se comprueban en la entrada del listado antes de traer nada, y una petición
dibuja 24 como mucho. Pasado eso una tarjeta se queda con el glifo.

Un workspace _almacenado_ no paga ninguna de las dos cosas: sus archivos y sus
bytes son una columna de la fila que el listado ya leyó.

El panel **Files** del chat y el listado propio de un workspace dibujan sus
mosaicos como **All files**: las primeras líneas de un archivo de texto
almacenado, y una imagen como miniatura dentro del mismo límite.

### Descargar una carpeta como zip { #downloading-a-folder-as-a-zip }

El panel **Files** del chat tiene **Descargar como .zip** para el workspace entero,
y un botón de descarga en cada carpeta. Ambos llaman a
`GET /api/v1/conversations/{id}/workspace/archive?path=<folder>` (un `path` vacío
es el workspace entero), que se autoriza igual que `/workspace/raw`: leyendo la
conversación. Así, una persona con la que se compartió el chat puede descargar una
carpeta suya, y nadie más.

El zip contiene lo que muestra el panel. Los prefijos y las carpetas de
herramientas citados arriba (`.git`, `node_modules`, `.venv`, ...) se dejan fuera.
El listado para un zip llega a 64 niveles de profundidad, no a seis, porque un
repositorio es más profundo que una página de mosaicos, y pide al host hasta 100.000
entradas, porque el host lista también las carpetas ocultas. Los archivos quedan
bajo una carpeta superior con el nombre de la carpeta descargada.

Las carpetas son entradas propias, así que una carpeta vacía, como una descomprimida
de un archivo adjunto, también está en el zip. Una carpeta vacía descargada sola es
un zip que contiene solo esa carpeta, no un 404: el panel la muestra, así que la
descarga da lo que se mostró. Una carpeta que el panel no muestra es un 404.

Una barra invertida, un `%` o un carácter de control en el nombre de un archivo se codifica
con porcentajes en el zip (`a\b` pasa a ser `a%5Cb`), porque un descompresor en
Windows lee la barra invertida como separador de carpetas.

Se lista entera antes de enviar el primer byte. Una carpeta con más de
`WORKSPACE_ARCHIVE_MAX_ENTRIES` entradas (archivos y carpetas, la carpeta superior
incluida, contadas como las de un archivo adjunto) o más de
`WORKSPACE_ARCHIVE_MAX_BYTES`, o una que el host no pudo listar entera, se rechaza
con un 413; un zip al que le faltan archivos sin decirlo sería peor. Después los
archivos se leen y se transmiten de uno en uno.

Un archivo que no se puede leer una vez empezada la descarga se deja fuera y se
nombra, con el motivo que da el host, en un `NOT-INCLUDED.txt` en la carpeta
superior del zip (`_NOT-INCLUDED.txt` si la carpeta tiene un archivo con ese
nombre). Es un archivo borrado después del listado, o uno mayor que el propio límite
de lectura del host (`SANDBOXD_MAX_READ_BYTES`, 100 MiB en Compose por defecto). Si el host deja
de responder, o los archivos crecen por encima del límite de bytes después del
listado, la transmisión se detiene, y la descarga queda incompleta y no se abre.

Una carpeta de este ordenador, en la app de escritorio, no tiene ese botón: ya es
una carpeta de este ordenador.

Los archivos comprimidos van también en la otra dirección: un `.zip` o `.tar.gz`
adjuntado a un chat se descomprime en `uploads/`; ver
[Archivos comprimidos](file-processing.md#archives).

## Vistas previas en vivo de aplicaciones { #live-app-previews }

Un agent que construye una aplicación web puede mostrarla en marcha, en una
pestaña **Preview** junto al chat, y la persona puede usarla ahí mientras el
agent sigue editándola. El agent arranca el servidor de desarrollo con
`execute`, en segundo plano, y luego llama a `open_preview` con el puerto. La
pestaña sigue al servidor: un cambio que recarga el servidor de desarrollo
también lo recarga la vista previa.

Está desactivada por partida triple, y las tres cosas tienen que estar activadas:

- El despliegue fija `SANDBOX_PREVIEW_BASE_URL`, un sitio con un host comodín;
  ver [Configuración](configuration.md#agent-workspaces).
- `sandboxd` se ejecuta con `SANDBOXD_PREVIEWS_ENABLED=true`. Allí está
  desactivado por defecto, y `sandboxd` rechaza toda vista previa hasta que se fija.
- El binding Sandbox del agent activa **Live app previews**
  (`dev_server_preview`). La publicación lo rechaza en el backend `state` y en
  un despliegue sin ese ajuste.

!!! warning "El servicio de sandbox también tiene que admitir vistas previas"

    El relé de vistas previas es una función de `sandboxd`, y el `sandboxd` con
    el que se distribuye esta versión todavía no la tiene. Hasta que la tenga,
    `open_preview` le dice al agent que las vistas previas no están disponibles
    en este servicio de sandbox, y el agent le explica a la persona cómo
    ejecutar la aplicación por su cuenta. Las conexiones de Daytona, E2B y boxd
    no son compatibles.

**Dónde funciona una vista previa.** Solo en el chat web, en una conversación
que tiene su propio contenedor: un workspace `service` con ámbito
`conversation`, fuera de un proyecto, que no sea un run aislado. En cualquier
otro sitio, al agent se le dice que las vistas previas solo se muestran en el
chat web. Hay una vista previa abierta por sandbox de conversación. Abrir otra
sustituye a la primera en cuanto `sandboxd` acepta el nuevo puerto; un puerto
que no sirve deja la vista previa abierta como está, y al agent se le dice qué
puertos sirve. Una vista previa sigue abierta durante
`SANDBOX_PREVIEW_TTL_SECONDS`, una hora por defecto, y termina antes cuando la
sandbox se detiene o se suspende, o alguien la cierra desde la pestaña. Un
servidor de desarrollo que deja de escuchar aparece como error, y la pestaña
vuelve a mostrar la aplicación cuando el servidor responde en su puerto.

**Quién la ve.** Las personas que pueden tomar un turno en esa conversación, con
sesión iniciada en la consola. La pestaña nunca guarda la sesión de la consola:
recibe un enlace de un minuto, que el host de la vista previa canjea por una
cookie propia, válida solo en ese host. Cada petición con esa cookie vuelve a
comprobar que la persona sigue siendo miembro con un inicio de sesión vigente y
sigue teniendo la conversación, y que la vista previa sigue abierta. Una
comprobación positiva se reutiliza durante cinco segundos, porque la primera
carga de un servidor de desarrollo son cientos de peticiones. Una petición que
sigue en curso se vuelve a comprobar cada 30 segundos: una que espera una
primera compilación lenta, una respuesta que todavía fluye, como un flujo de
eventos, y un WebSocket abierto. Si el acceso se pierde antes de que la
aplicación responda, se muestra una página; después, la respuesta se corta.
Una clave API no puede abrir una vista previa, y una sesión de suplantación no
puede abrirla, listarla ni cerrarla.

**Qué recibe la aplicación y qué no.** Cada vista previa tiene un host propio en
el sitio de vistas previas, y ese sitio está en un dominio registrable distinto
del de la consola, así que ninguna cookie de la consola llega a una vista
previa. La cookie de acceso propia de la vista previa solo vale en su único
host. Pero las vistas previas comparten un sitio: el script de una página puede
fijar una cookie para todo el sitio de vistas previas, y las demás vistas
previas la reciben, así que una aplicación no debería guardar secretos en sus
cookies.

Antes de que una petición llegue al servidor de desarrollo, la API saca su
propia cookie de `Cookie`, así que la aplicación recibe solo las cookies que
fijó ella. Quita `Authorization`, la cabecera de la clave API y todo lo
dirigido a `sandboxd`, y envía `Origin` como `http://localhost:<port>`, la
dirección que la aplicación recibe como su host, para que un framework que
compara ambas acepte el envío de un formulario. Un WebSocket recibe las mismas
cookies y el mismo `Origin`.

La API rechaza una petición o un WebSocket que inició la
página de otro sitio. Una página que no envía referrer envía `Origin: null` con
sus formularios; la cabecera `Sec-Fetch-Site` del navegador, que ninguna página
puede fijar, distingue los formularios de la propia vista previa, que pasan, de
los de otro sitio.

De la respuesta quita las cookies fijadas para un dominio más amplio, rechaza
una redirección a otro sitio, marca la respuesta como `private` y quita las
cabeceras de caché pensadas solo para una CDN, como `CDN-Cache-Control` y
`Surrogate-Control`, para que una caché compartida no guarde nada de ella. Solo
la consola puede enmarcar la aplicación.

**Límites.** El cuerpo de una petición o un mensaje WebSocket tiene como mucho
8 MiB, y las cabeceras de la petición 16 KiB. Un proceso de la API retransmite
16 peticiones y WebSockets de una vista previa a la vez; los demás esperan su
turno hasta 15 segundos y luego reciben un 429 con `Retry-After`, o un cierre
del WebSocket con el código 1013. Una vez enviado el cuerpo de la petición, la
aplicación tiene 120 segundos para empezar a responder. Una respuesta o una subida que se corta se
aborta, no se termina, así que ningún lado toma medio archivo por uno entero.

## Cuánto sobrevive cada cosa { #how-long-anything-survives }

Los archivos viven en el host, en
`{SANDBOXD_WORKSPACE_ROOT}/{session_id}/workspace` —
`/tmp/agenticos-sandbox-workspaces` en local,
`/var/lib/agenticos/sandbox-workspaces` en el servidor de desarrollo y en
producción. Ese bind mount es también lo que hace posible el panel de Files del
producto: leer un workspace nunca arranca un contenedor.

|                               | Ajuste                                 | Qué ocurre                                                                                             |
| ----------------------------- | -------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Una sesión inactiva           | `SANDBOXD_IDLE_TIMEOUT` 1800 s         | El contenedor se cierra y se recoge. **Los archivos se quedan**                                        |
| Un contenedor parado          | `SANDBOXD_CONTAINER_TTL` 86400 s       | Lo que la sesión instaló —la build, los wheels, `node_modules`— se reclama. El workspace queda intacto |
| El directorio del workspace   | `SANDBOXD_WORKSPACE_TTL` **sin fijar** | Se conserva **indefinidamente**                                                                        |
| El registro de lo que se hizo | `OPERATION_RETENTION_DAYS` 30          | El `sandbox-log-sweep` diario borra las filas. Los archivos quedan intactos                            |

La última fila es el valor por defecto de la librería y es deliberado: las notas y
los scripts son el trabajo, y el usuario de un agent espera tenerlos la semana que
viene.

!!! info "El uso de disco solo crece"

    Nada barre un workspace cuya conversación nadie volverá a abrir. Pon
    `SANDBOXD_WORKSPACE_TTL` a lo que diga tu política de retención y los archivos
    más viejos que eso se van.

`/tmp` lo limpia un reinicio en un portátil; `/var/lib` no.

Borrar una conversación purga su workspace a través del producto, así que esto va
sobre lo que nadie borra y no sobre lo que sí borran.

Esa purga no depende de que el proveedor responda en ese momento. El borrado
escribe, en la misma transacción, una lápida por cada sandbox remoto, y un destroy
la quita cuando el proveedor lo confirma. Si el host del sandbox está caído, una
clave de Daytona se rechaza o el worker se reinicia entre medias, el sweep
`sandbox-destroy-retry` del worker lo vuelve a intentar. La pausa se duplica cada
vez, de 2 minutos a 6 horas, hasta que el destroy sale bien. Un sandbox de Daytona
no tiene TTL detrás, así que solo esto lo termina.

A una conexión apagada se le siguen eliminando sus sandboxes, porque apagarla
detiene el trabajo nuevo y no la factura. Una conexión a la que le quedan
tombstones no se puede borrar: se irían con ella, y son el único registro de lo
que sigue en marcha en el proveedor. Cuando el barrido no puede tener éxito
nunca, porque la credencial de la conexión se borró o se revocó, borra los
sandboxes en la consola del proveedor. Después vuelve a borrar la conexión y
confirma que lo hiciste: sus tombstones se olvidan, y cuántos eran queda en el
registro de auditoría.

## Más allá de sandboxd { #beyond-sandboxd }

Dos sitios más donde pueden trabajar las herramientas de sandbox de un run, con
las mismas herramientas y sin nada del aislamiento de arriba.

**Una conexión E2B.** Una conexión de sandbox de tipo `e2b` ejecuta sandboxes en la
cuenta propia de [E2B](https://e2b.dev) de la organización: su clave de API es el
secreto del vault de la conexión, y el runtime por defecto de la conexión nombra
una plantilla de E2B - vacío para la plantilla por defecto de E2B, `desktop` para
la que maneja computer use. Cada creación, conexión y destrucción se hace con esa
clave, nunca con un `E2B_API_KEY` que tenga el proceso del despliegue, así que las
sandboxes de cada organización corren, y se facturan, en su propia cuenta. Una
sandbox se pausa al final de su hora en lugar de terminarse, para que un workspace
de alcance más largo conserve sus archivos, y el barrido de destrucción la termina
como a una de Daytona.

**Una conexión OpenSandbox.** Selecciona `opensandbox` en **Ajustes → Sandboxes → Conexiones**, introduce la URL del servidor accesible desde el backend, elige su clave API en la bóveda, [guardada para esa URL](secrets.md#where-a-key-may-be-sent), y una imagen como `python:3.12-slim`. La imagen requiere una shell POSIX y herramientas básicas de archivos. El servidor se opera por separado; se admiten Docker y Kubernetes. Consulta la [configuración del servidor OpenSandbox](https://open-sandbox.ai/getting-started/configuration). Usa server/execd `release-1.2.0` o versiones posteriores compatibles; execd requiere al menos 1.1.1 para la salida de comandos. AgenticOS usa SDK 1.2 sin reintentos de comandos ni creación.

**Probar servidor e imagen** crea un sandbox temporal, comprueba la shell y lo elimina. Esta prueba explícita puede descargar la imagen y consumir capacidad; abrir el formulario no crea nada. Publica un agente con la capacidad sandbox existente en esta conexión. Conserva las herramientas de archivos y shell y los ámbitos compartidos. La imagen predeterminada de la conexión admite 512 caracteres; la sustitución opcional de runtime del agente mantiene el límite de 64.

**Secure Access** es opcional y requiere el gateway ingress de OpenSandbox en Kubernetes. Docker rechaza este modo. Solo afecta a espacios nuevos; cambiarlo nunca recrea archivos existentes. Restablece o mueve el espacio explícitamente para cambiar de modo. AgenticOS siempre utiliza el proxy autenticado del servidor API. Protege el acceso a endpoints, no el aislamiento de procesos ni el tráfico saliente. La clave API controla todos los sandboxes del servidor: conexiones AgenticOS separadas no crean claves de servidor distintas ni aislamiento de ejecución entre organizaciones. El operador debe aislar servidor, socket Docker, cargas y redes; usa servidores separados cuando compartirlos quede fuera del límite de confianza. Mantén la API privada o tras TLS autenticado y no publiques endpoints de sandboxes.

Un turno posterior se conecta al espacio guardado. Si falta o no está disponible, se rechaza y se conserva su referencia en vez de crear archivos vacíos silenciosamente. Restablécelo explícitamente tras recuperar los archivos necesarios. Terminar el turno cierra clientes HTTP; el espacio permanece según su ámbito. La cola duradera de eliminación existente hace la limpieza. Conserva conexión y clave hasta completar las eliminaciones pendientes. AgenticOS no enumera todos los sandboxes del servidor; los paneles de sesiones y límites específicos de sandboxd no describen este proveedor.

Se validaron ciclo de vida Docker, persistencia de archivos, reconexión, rechazo de espacios ausentes y limpieza en server/execd 1.2.0.

La validación local de OpenShift 5.0.0 también probó Kubernetes BatchSandbox, Secure Access, comprobación de shell y persistencia de archivos en server/controller/execd/gateway 1.2.1. Borrar conversaciones requiere la corrección del orden de limpieza descrita en la [guía Kubernetes](kubernetes.md#oidc-and-sandbox-configuration); la versión publicada 1.80.0 deja workspaces remotos activos. Las herramientas del agente leen/escriben archivos, pero la API de archivo del workspace de la consola no explora ni descarga archivos OpenSandbox.

 Se rechaza revertir `0317_opensandbox_connections.py` mientras existan conexiones OpenSandbox o nombres de runtime de más de 64 caracteres.

**Una conexión boxd.** Una conexión de sandbox de tipo `boxd` ejecuta cada espacio
de trabajo en su propia máquina [boxd](https://boxd.sh/?ref=agenticos), una
máquina virtual Linux con su propio disco, en la cuenta propia de boxd de la
organización. Crea una clave de API para la organización de boxd, guárdala en la
bóveda y selecciona `boxd` en **Ajustes → Sandboxes → Conexiones**. El runtime
por defecto de la conexión nombra un snapshot de boxd desde el que arrancan las
máquinas nuevas; vacío arranca desde la imagen por defecto de boxd. Cada
creación, conexión y borrado se hace con esa clave, nunca con un `BOXD_API_KEY`
que tenga el proceso del despliegue ni con la credencial de una máquina boxd en
la que corra el propio despliegue, así que las máquinas de cada organización
corren, y se facturan, en su propia organización de boxd.

Cada máquina se crea aislada: no tiene ruta hacia las demás máquinas boxd de la
organización y no guarda ninguna credencial de boxd. AgenticOS se niega a
conectarse a una máquina que no esté aislada y a borrarla, así que una
referencia manipulada no puede llevar a un agente a otra máquina. Las máquinas
se llaman `agenticos-` con un sufijo aleatorio. Guarda el snapshot por defecto
desde una máquina que no esté en ninguna red de boxd con nombre: una máquina
creada desde un snapshot conserva las redes de la máquina desde la que se
guardó, y AgenticOS rechaza una máquina en una red, así que cada turno en esa
conexión falla.

Una máquina conserva sus archivos entre turnos; cuando está inactiva, los
ajustes de la organización de boxd la suspenden o la hibernan, y el siguiente
comando la despierta. Un turno posterior se conecta a la máquina registrada.
Como con OpenSandbox, una máquina que falta se rechaza y su referencia se
conserva en lugar de sustituirla por una máquina vacía; una máquina detenida se
vuelve a arrancar. La máquina de un espacio con alcance `run` se borra al
terminar la ejecución, y borrar una conversación borra su máquina mediante la
cola de borrado descrita arriba.

El escritorio de sandbox de computer use no se ofrece en esta conexión, porque
su runtime nombra un snapshot y no el runtime `desktop`. Las herramientas del
agente leen y escriben los archivos; el panel Archivos de la consola y los
paneles de sesiones de sandboxd no describen este proveedor.

**El ordenador propio de la persona.** En la
[app de escritorio](desktop.md#work-on-this-computer) un chat puede trabajar en una
carpeta del ordenador donde corre. Las herramientas llegan a él por la conexión de
la app con el servidor, y es la app - no este servidor - la que rechaza cualquier
carpeta o modo que la persona no concedió; las escrituras corren bajo Seatbelt en
macOS o bubblewrap en Linux. Solo los chats propios de una persona, y los triggers
que actúan como su creador, llegan a su ordenador; un run espera hasta diez minutos
a que se conecte. Aquí no se guarda nada de ello: no hay fila de workspace ni
sesión que limpiar.

## Resumen { #recap }

- El contenedor de la API **no tiene ningún socket de Docker**. `sandboxd` sí, y
  una sandbox es su hermano en lugar de un contenedor dentro de él.
- Una **clave de sesión** agrupa scope, organización, tipo de backend y host, que
  es precisamente lo que decide quién comparte un contenedor.
- **Se distribuyen dos runtimes**, `workbench` y `desktop`, y al modelo se le cuenta
  qué hay en aquel en el que corre, compuesto a partir del mismo catálogo que lo
  construyó.

- Un **agent nuevo empieza en un workspace que su organización puede publicar**:
  el de contenedor donde hay una conexión o se puede crear, `state` si no.
- **Se distribuye un runtime**, `workbench`, y al modelo se le cuenta qué hay
  dentro, compuesto a partir del mismo catálogo que lo construyó.
- El registro de lo que hizo un agent vive en **la tabla de esta plataforma**,
  lleva una ruta y nunca una carga útil, y sobrevive al agent.
- **Los archivos se conservan indefinidamente** salvo que fijes
  `SANDBOXD_WORKSPACE_TTL`. El uso de disco solo crece.
- **E2B y el ordenador propio de la persona** también son sandboxes: una con la
  clave propia de la organización, el otro sujeto a lo que la persona concedió en él.

El backend `state` incluye en el límite de almacenamiento sus archivos, directorios y el hash SHA-256 que se guarda de cada archivo, también al fusionar cambios simultáneos. Reducir el límite por debajo del tamaño de un documento existente permite seguir reduciendo ese documento.

Si los documentos aceptados por separado no caben juntos, el documento compartido no cambia y el estado posterior se confirma como copia de recuperación en **Documents**. La ejecución registra un error con el identificador de la copia; una modificación del proyecto devuelve un conflicto en lugar de éxito. Las copias de proyectos requieren permisos de visualización y uso. Una clave foránea elimina la copia junto con su origen, incluso durante una eliminación de datos simultánea.

Las instrucciones de workbench explican que los comandos usan POSIX `/bin/sh`, no Bash. Por ejemplo, `mkdir -p sources inbox notes` crea tres carpetas; esta shell no expande `{sources,inbox,notes}`. El ejecutor activo conserva su carpeta de trabajo. Con acceso en vivo, `PROJECT_DIR` apunta a `/project/<UUID de concesión>`; usa esa ruta para archivos compartidos. El directorio personal (`~`) queda fuera. Cada comando inicia un proceso nuevo: las variables y los cambios de directorio no pasan a la siguiente llamada. Se indica al agente que revise los fallos y verifique los archivos antes de anunciar el éxito.

## Duración de navegador y escritorio por conversación { #conversation-environments }

`browser_use` y `computer_use` configuran `session_lifetime` (`run` o `conversation`) y `session_idle_seconds` (60–86400). Los campos ausentes en bindings existentes conservan `run`; publicar una especificación antigua no prolonga la facturación de forma implícita. Los nuevos bindings de la consola eligen expresamente `conversation` con 900 segundos, que el autor puede cambiar. `CONVERSATION_ENVIRONMENT_MAX_IDLE_SECONDS` limita el período efectivo mostrado. `CONVERSATION_ENVIRONMENTS_PER_USER` incluye los recursos conocidos pendientes de limpieza.

La retención se aplica al chat web privado autenticado ordinario. API, canales, evals y dispositivos emparejados mantienen su contrato. Ningún recurso se inicia antes de **Open** o del primer uso real de una herramienta. La adopción comprueba propietario, membresía, permiso de ejecución del agente y conexión actuales. Poder escribir en un chat compartido no concede el navegador privado de otra persona. Republicar solo instrucciones puede reutilizar el mismo destino de un binding sin cambios; otra conexión, clave, generación de proyecto o destino exige un entorno nuevo. El escritorio de proyecto utiliza el executor autorizado seleccionado y su directorio real, nunca un run inventado ni una concesión de archivos caducada.

Un propietario CDP permanece conectado y aplica la política de solicitudes incluso sin observadores del panel o del agente. El contexto aislado usa `disposeOnDetach` de Chromium: perder el proceso API/worker propietario o su transporte termina el navegador, sin dejar JavaScript ejecutándose sin protección de salida. Tras reiniciar, el destino original consta como caducado; no se sustituye a partir de URLs o cookies guardadas. El escritorio también verifica la referencia original del proveedor y su directorio. Un escritorio E2B separado sigue siendo una pantalla independiente, no se presenta como el workspace de shell.

Las concesiones físicas serializan entradas manuales y del agente, incluidas vistas privadas del mismo executor o equipo. Los heartbeats protegen el trabajo activo; perder permisos o el token bloquea nuevas entradas. End revoca la admisión antes del trabajo duradero de limpieza. Los barridos y trabajos conservan referencias cifradas tras borrar objetos superiores y reintentan eliminaciones fallidas. Antes de revertir `0376_conversation_environments.py`, termina los entornos y completa la limpieza; la migración no descarta un registro de recursos activos.

Los contextos del navegador se aíslan por propietario y conversación. El escritorio sigue el alcance configurado del workspace o proyecto: un executor con alcance de agente o compartido tiene una interfaz física común. La concesión serializa el control; no convierte ese escritorio compartido en privado. El menú exclusivo del propietario protege el acceso a la vista del chat, no el contenido de pantalla de un executor compartido deliberadamente.

Tomar el control, introducir datos manualmente y devolver el control cuentan como actividad. Los frames pasivos y los heartbeats del control humano no amplían la inactividad; un controlador agente activo protege el trabajo en curso. La navegación heredada por run sin destino preparado manualmente conserva su navegador por turno y los checkpoints de URL/cookies. Un destino por run preparado manualmente mantiene en cambio su DOM vivo exacto hasta que termina un run que lo utiliza.

Un observador autorizado del navegador adapta una página inactiva al ancho, alto y densidad de píxeles reales del panel. Un arrendamiento físico exclusivo y breve protege cada ajuste, sin conceder entrada humana ni ampliar la inactividad. Mientras controla un agente u otro observador, el ajuste espera un estado inactivo confirmado; la imagen conserva sus proporciones. Las pantallas físicas de escritorio no cambian de tamaño. La barra identifica quién controla y muestra botones con texto para tomar y devolver el control.

Un escritorio de sandbox conservado requiere un ejecutor en contenedor con ámbito de conversación, usuario, agente o proyecto. Los escritorios existentes con duración por ejecución que usan ejecutores efímeros run/channel conservan su fábrica original por ejecución y no pueden abrirse manualmente entre ejecuciones. End y el vencimiento por inactividad cierran la vista propia y la sesión de control; no destruyen un daemon compartido ni el contenedor del espacio de trabajo, cuyo ciclo de vida depende de su propia configuración. Los contextos de navegador propios y los escritorios E2B separados se eliminan.

Un escritorio privado de Docker puede conservar su [ruta de archivos del proyecto](projects.es.md#what-an-agent-gets-in-a-project)
al terminar la ejecución del agente. Un comando en el espacio del agente puede preparar
el escritorio. Las herramientas de archivos del proyecto funcionan sin abrirlo.
El acceso a archivos no amplía el plazo de inactividad. Al terminar la sesión del
escritorio se revoca el acceso a la ruta.

## Estado tras suspender el navegador y el escritorio { #state-after-browser-and-desktop-sleep }

Compose asigna a cada proyecto su propio puente para navegadores administrados: `${COMPOSE_PROJECT_NAME}_browser_sessions`. `AGENTICOS_BROWSER_NETWORK` cambia el nombre tanto en la definición de red como en los runtimes de sandboxd. Use un puente distinto para cada despliegue.

Antes de revertir `0387_private_browser_profiles.py`, olvide todos los perfiles de navegador guardados y espere a que sus trabajos de limpieza borren los datos remotos. La reversión se rechaza mientras quede algún registro de perfil, incluidos los pendientes de borrado remoto.

La persistencia requiere activar `SANDBOXD_PERSIST_BROWSER_PROFILES` en sandboxd con un `SANDBOXD_WORKSPACE_ROOT` duradero. Los archivos compose incluidos activan esa opción; AgenticOS sigue requiriendo `BROWSER_SANDBOX_ENABLED`. Los modos persistentes requieren un único proceso sandboxd propietario del directorio de trabajo.

El navegador administrado conserva un perfil privado y cifrado de Chromium tras suspender la GUI: cookies, local storage e IndexedDB. Su clave se sella en el ámbito personal de Vault. El ámbito user sigue siendo por persona **y agente**, igual que los archivos del ejecutor; no comparte un navegador global entre todos los agentes. La identidad lógica sigue el ámbito de conversación, usuario o agente del ejecutor, separado además por persona y conexión. Sin la capacidad Sandbox, el ámbito predeterminado es la conversación. Los ámbitos run/channel y los proyectos compartidos o conversaciones compartidas para editar usan perfiles efímeros sin inicios de sesión personales guardados.

Leer un destino caducado no despierta el navegador. Abra explícitamente el entorno para iniciar una nueva generación desde el perfil guardado. No presuponga que los formularios sin guardar, la memoria JavaScript o los procesos activos sobrevivan a la suspensión de la GUI. Finalizar el entorno de una conversación cierra sus propias pestañas; otra conversación que use el mismo perfil privado sigue disponible. Cerrar el panel solo desconecta la vista.

Los inicios de sesión recordados explícitamente solo se importan al primer perfil privado nuevo y vacío. Los siguientes inicios conservan el estado de cierre de sesión actual, sin volver a importar cookies antiguas. Si la preparación inicial falla antes de importar, inicie sesión manualmente al reintentar. Olvidar un inicio de sesión guardado revoca todos sus perfiles administrados de esa organización para impedir que el archivo antiguo lo restaure. Los registros de limpieza sobreviven al borrado del propietario y a fallos del proveedor hasta eliminar los datos remotos.

En los entornos de escritorio, `SANDBOXD_PERSIST_DESKTOP_HOME=true` conserva HOME y los ajustes de aplicaciones aparte de `/workspace`. El catálogo define el `home_path` escribible; el escritorio incluido usa `/home/agent`. Los datos siguen el ámbito compartido existente del ejecutor: un escritorio de agente o proyecto es compartido, incluidos los ajustes de aplicaciones. Los archivos del proyecto mantienen autorización y montaje separados.

El HOME del escritorio queda fuera del espacio Files y de sus descargas o archivos, para que la configuración de aplicaciones no se publique silenciosamente como archivo del agente.

El navegador y el escritorio administrados pueden ejecutarse en un host sandboxd remoto. Registra su URL de servicio y token de Vault en Conexiones → Sandboxes. Ambos usan la conexión de servicio Sandbox seleccionada por el agente; sin ella, el navegador usa el host predeterminado de la organización. La detección local del servicio es una ayuda opcional de configuración.

El Builder lee la política autenticada del host seleccionado sin crear contenedores. Distingue un host no disponible de un runtime de navegador o escritorio ausente. Un runtime permitido puede iniciarse bajo demanda; no significa que ya haya una interfaz gráfica en ejecución. El modo Built in administrado no necesita URL DevTools ni clave separada. Un endpoint CDP explícito y aprobado sigue siendo editable en los ajustes avanzados y selecciona la ruta anterior del navegador.

### Probar una compilación local sin publicar { #testing-an-unpublished-local-build }

Compila el wheel del SDK en su repositorio con `uv build --wheel`. Establece `BACKEND_WHEEL` con su ruta absoluta y `SDK_CHECKOUT` con el repositorio del SDK. Ejecuta lo siguiente desde `backend/` de AgenticOS tras sincronizar normalmente las dependencias. El entorno separado de sandboxd instala los extras `server` y `docker` del lockfile del SDK, incluido el cifrado de perfiles mediante `cryptography`. Superpón el wheel exacto con `--no-deps` en ambos entornos: no debe volver a resolver ni actualizar las dependencias Pydantic AI de la aplicación. Conserva la configuración y las credenciales existentes de sandboxd en su entorno.

```bash
uv pip install --python .venv/bin/python --reinstall --no-deps "$BACKEND_WHEEL"
UV_PROJECT_ENVIRONMENT=/tmp/agenticos-local-sandboxd \
  uv sync --project "$SDK_CHECKOUT" --locked --no-dev --extra server --extra docker
uv pip install --python /tmp/agenticos-local-sandboxd/bin/python --reinstall --no-deps "$BACKEND_WHEEL"
/tmp/agenticos-local-sandboxd/bin/python -c "import cryptography, docker; print(cryptography.__version__)"
/tmp/agenticos-local-sandboxd/bin/python -m pydantic_ai_backends.remote.server
```

Inicia la API y el worker con sus comandos habituales mediante `.venv/bin/python`, o establece `UV_NO_SYNC=1` para `uv run`. Una sincronización normal sustituye la compilación local por la dependencia publicada de `uv.lock` (actualmente 0.2.40). No introduzcas una versión sin publicar en el lockfile. Reinicia sandboxd con el Python de su entorno tras instalar el mismo wheel; no ejecutes dos servidores persistentes sobre el mismo directorio de trabajo.
