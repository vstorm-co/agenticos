---
source_sha: "6fe7c27ccc4c"
---

# El despliegue en sí { #the-deployment-itself }

La mayor parte de este producto trata sobre agents. Esta página trata sobre
aquello dentro de lo que se ejecutan.

**Una instalación, con un nombre, una marca, una regla sobre quién puede unirse y
un interruptor que la cierra.** Todo ello vive en una única fila de la base de
datos y se edita desde `/admin/settings` por quien tenga `is_app_admin`: sin
redespliegue, sin variable de entorno, sin reconstrucción.

!!! info "Por qué esa autoridad y no un permiso"

    Un permiso está acotado a una organización. Esta fila no está en ninguna.

    Es la misma autoridad que ya administra usuarios y tenants en toda la
    instalación.

La consola agrupa los ajustes en Identidad, Acceso y cuentas, Límites de archivos, Anuncios y modo de mantenimiento, Servicios y costes, y Actualizaciones y diagnóstico. Cada sección tiene una URL que puedes compartir con `?section=`. Abrir otro enlace de sección conserva los cambios sin guardar. Mientras haya algo sin guardar, una barra de guardado al pie de la columna de ajustes ofrece **Save**, que aplica los campos editados de todas las secciones, y **Discard**, que restaura sus valores guardados. Las imágenes y las credenciales de notificaciones móviles mantienen su guardado independiente; los anuncios y el modo de mantenimiento son tarjetas separadas.

Servicios y costes también contiene tipos manuales y la preferencia monetaria predeterminada de la organización. Los tipos son unidades de moneda por USD; USD debe ser exactamente 1. Borrar la sustitución restaura `DEFAULT_ORG_CURRENCY` y `CURRENCY_RATES`. No se reinterpretan precios guardados ni límites USD existentes.

Los costes de informes, las estimaciones y los formularios de límites comparten una cotización fijada por organización. Cambiar los tipos manuales afecta a futuras conversiones de precios, no a esa cotización. Cambiar explícitamente la moneda de organización o la predeterminada del despliegue fija otra cotización sin reescribir recibos ni límites USD. Se conservan las declaraciones originales; consulta [moneda del límite](governance.es.md#limit-currency).

## Identidad { #identity }

| Campo | Dónde aparece |
|---|---|
| Name | La barra lateral, la cabecera de inicio de sesión, la pestaña del navegador, la tarjeta OpenGraph y cada correo que envía este despliegue |
| Tagline | Junto al nombre en el título de la pestaña y en un enlace compartido |
| Description | La descripción de la página y las vistas previas de enlaces |
| Logo | Dondequiera que aparezca el nombre: el enlace de marca, la cabecera de inicio de sesión, las páginas legales |
| Favicon | La pestaña del navegador |
| Footer text | Debajo del formulario de inicio de sesión |
| Terms URL, Privacy URL | Cada enlace que si no ofrecería las páginas `/legal/*` integradas |

!!! note "Una columna nula significa *lo integrado*, no *vacío*"

    Un operador que borra un campo pide que vuelva el valor por defecto, no una
    cabecera de inicio de sesión sin nombre. La API responde *overrides* y cada
    renderizador resuelve un nulo contra su propio valor integrado.

Un operador que nunca ha abierto la página no tiene fila alguna. La consola
resuelve un nulo contra `APP_NAME` y `SITE` en `frontend/src/lib/`; el backend lo
resuelve contra `settings.PROJECT_NAME` para el correo que envía él mismo.

El nombre llega también a lo que el backend nombra según el producto. Cada uno
conserva el nombre del producto, `AgenticOS`, hasta que se fija otro:

| Dónde | Cuándo llega allí un cambio de nombre |
|---|---|
| El agente inicial que recibe cada organización nueva, y su entrada en el catálogo de plantillas. Su identificador sigue siendo `@agenticos` | Las organizaciones creadas después. Un agente ya instalado conserva su nombre; cámbialo en el Builder |
| La solicitud de aprobación de un canal para una herramienta de la plataforma («create routine in …») | La siguiente solicitud |
| Una pregunta que las herramientas propias de la plataforma hacen a través de un entorno de programación | La siguiente pregunta |
| El servidor MCP de la plataforma, tal como lo muestran Claude o Cursor | El siguiente reinicio de la API y del worker |
| `{{platform_name}}` en las instrucciones de un agente, y la consola web tal como la nombra `{{channel}}` | La siguiente ejecución |

Dos constantes para un mismo nombre de producto pueden divergir, así que
`backend/tests/test_deployment_settings.py` las fija iguales. Lee el
`constants.ts` del frontend y lo compara con el valor por defecto de clase de
`Settings.PROJECT_NAME`: el mismo trato que `TestFrontendToolCatalog` hace con el
catálogo de tools.

### Las dos imágenes { #the-two-images }

Se suben mediante `POST /api/v1/admin/settings/{logo,favicon}` y se guardan como
cualquier otra imagen de esta plataforma: los bytes van al almacenamiento de
archivos configurado y la clave va a una columna. **La clave nunca se toma del
cuerpo de una petición** —quien pudiera nombrarla podría apuntar el logo público
de este despliegue a lo que sea que guarde el backend de almacenamiento— y el
nombre de archivo almacenado se acuña a partir del tipo de contenido validado y
no del nombre de la subida, porque estos archivos se sirven desde el mismo origen
en el que corren las páginas de la app y ahí `logo.html` es un script.

JPEG, PNG, WebP y GIF, hasta 2MB, que es la única definición de «una imagen que
esta plataforma acepta».

!!! danger "SVG está deliberadamente ausente"

    Es un documento que puede llevar script, y estos archivos se sirven desde el
    mismo origen en el que corren las páginas de la app. ICO no aporta nada que
    un favicon PNG no dé.

La respuesta de branding lleva una **versión**, no una URL. La dirección es
constante (`GET /api/v1/branding/{logo,favicon}`) y los bytes se sirven como
`immutable` durante un año, así que lo que un cliente necesita de la fila es si
existe una imagen y cuándo cambió por última vez; el `?v=` construido a partir de
eso es la única razón por la que aparece un reemplazo. Una URL sería además algo
que cada cliente tendría que reescribir, porque en cualquier despliegue real la
API no está en el mismo origen que las páginas.

## Un despliegue dentro de un entorno conforme { #a-deployment-inside-a-compliant-environment }

`deploy/profiles/hipaa/` es una configuración con criterio para ejecutar esto
donde rigen las salvaguardas técnicas de HIPAA —una superposición de compose que
se niega a arrancar sin los ajustes que no puede poner por defecto, y un archivo
env comentado— más `agenticos cmd doctor --profile hipaa`, que comprueba un
despliegue en marcha contra ella y termina distinto de cero ante cualquier control
no satisfecho.

Es evidencia, no una certificación, y responde solo a §164.312: las salvaguardas
administrativas y físicas son de la operadora. Véase
[El perfil HIPAA](security.md#the-hipaa-profile-and-what-it-does-not-claim) para
la hoja y para la frase sobre quién es la business associate.

## Cabeceras de seguridad { #security-headers }

Cada página de la consola lleva una Content-Security-Policy y las cabeceras de
endurecimiento habituales, definidas en `frontend/src/lib/csp.ts` y
`frontend/src/lib/security-headers.ts`, ambas verificadas por tests. La política
es `default-src 'self'` con un `connect-src` que nombra exactamente este origen,
`PUBLIC_API_URL` y `PUBLIC_WS_URL`, un `img-src` que permite `data:` para los
glifos de marca y los avatares, un `frame-src` que permite `'self'` y `blob:` para
las vistas previas de documentos, además de la ruta de contenido de los artefactos
(`{ARTIFACT_ORIGIN or PUBLIC_API_URL}/api/v1/artifact-content/`), `object-src
'none'`, `base-uri 'self'` y `frame-ancestors 'none'`.

La ruta de contenido se nombra por su ruta, no por su origen, de modo que un
frame puede cargar una página publicada y nada más de lo que sirve la API;
consulta [Cómo se aísla la página](artifacts.md#how-the-page-is-isolated).

`script-src` no lleva `'unsafe-inline'`. El middleware genera un nonce por
petición, escribe `'nonce-…' 'strict-dynamic'` en la directiva, y Next estampa
ese nonce en sus propios scripts inline — así un script inyectado en la página no
tiene nonce y no se ejecuta. `'unsafe-eval'` permanece, porque el runtime de
desarrollo de Next lo necesita.

La política se estampa por petición desde el middleware del frontend, porque las
dos URLs públicas se leen del entorno del servidor en tiempo de ejecución y una
cabecera fijada en el build solo podría nombrar `localhost`. Las demás cabeceras
son constantes y las fija la configuración de Next. Cambia las URLs públicas y la
política las sigue en la siguiente petición; no se reconstruye nada.

Junto a ella están `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: strict-origin-when-cross-origin` y una `Permissions-Policy` que
deniega la cámara y la geolocalización y permite el micrófono solo en este
origen, para el dictado por voz del chat.

!!! warning "Un proxy inverso no debe añadir sus propias copias de estas"

    Nginx, Traefik o un ALB delante de la app las pasan sin cambios en lugar de
    fijar las suyas. Dos cabeceras `Content-Security-Policy` en una misma
    respuesta las combina el navegador en su intersección, así que un proxy que
    añade una segunda —incluso una más laxa— solo endurece la política hasta
    convertirla en algo que bloquea un panel que nadie quería bloquear; y con un
    segundo `X-Frame-Options` el navegador se queda con cualquiera de los dos
    valores. El `nginx/nginx.conf` incluido fija únicamente
    `Strict-Transport-Security`, que pertenece a lo que termine TLS; una
    configuración de proxy ya existente que añada las demás debería quitarlas.

## Acceso solo mediante el proveedor de identidad { #provider-only-sign-in }

En **Admin → Despliegue →
Acceso y cuentas**, desactive el acceso local después de configurar un proveedor.
Esto desactiva las contraseñas locales, el registro local, el restablecimiento de
contraseñas y los enlaces de acceso por correo tanto en las páginas como en la
API. Las sesiones existentes siguen siendo válidas. LDAP verifica las contraseñas
del directorio como método independiente. La creación de cuentas por SSO sigue
sujeta a las reglas de registro e invitaciones del despliegue.

La respuesta pública de marca enumera solo los proveedores configurados. La
consola los filtra mediante `OAUTH_PROVIDERS`; el valor predeterminado permite
`google,oidc,ldap,kerberos`. Nunca aparece un botón de Google sin configurar.
Si establece un filtro explícito, incluya el proveedor deseado antes de desactivar
el acceso local. La consola impide desactivar el último método visible; la API
exige al menos un proveedor configurado.

**Recuperación por el operador:** establezca
`AUTH_PASSWORD_SIGN_IN_FORCE_ENABLED=true` en el entorno de la API y reinicie
todas sus réplicas. El acceso local vuelve a funcionar, la política guardada no
cambia y la administración muestra la anulación. Use una contraseña local de
administrador existente o el formulario habitual para restablecerla tras activar
la anulación. Repare el
proveedor, retire la anulación y reinicie las réplicas. La variable por sí sola
no concede ninguna cuenta, rol ni sesión.

## Verificación en dos pasos para cuentas locales { #local-two-step-verification }

Ve a **Ajustes personales → Cuenta y seguridad → Verificación en dos pasos** e introduce tu contraseña actual. Escanea el código QR con la aplicación de autenticación o introduce la clave manualmente. Introduce el primer código de seis dígitos y guarda los diez códigos de recuperación en un lugar seguro. Cada código funciona una sola vez.

Usa **Descargar .txt** para guardarlos en un archivo de texto o **Copiar todos los códigos** para copiarlos al portapapeles. Ambas acciones se realizan localmente en el navegador, sin otra petición a la API. Guarda el archivo o los códigos en un lugar seguro antes de elegir **Listo**; no se podrán volver a mostrar.

Después de activarla, tanto la contraseña como el enlace de correo requieren el segundo paso. Para desactivarla, introduce tu contraseña actual y un código de autenticación o de recuperación. Cambiar o restablecer la contraseña conserva la verificación. Activarla o desactivarla cierra la sesión de los demás dispositivos e invalida los códigos de emparejamiento emitidos.

Cada cuenta tiene dos límites duraderos e independientes: 100 intentos fallidos del autenticador y 100 intentos fallidos de códigos de recuperación. Al agotarse un límite, ese método se bloquea antes de comprobar otro código. Un enlace nuevo, otra ventana de tiempo, otra dirección IP o sustituir el autenticador no reinician el contador. Una verificación correcta con el otro método desbloqueado reinicia ambos límites. Las contraseñas incorrectas no consumen intentos del segundo factor.

Si ambos métodos están bloqueados, el operador del despliegue debe verificar al titular mediante un proceso de recuperación adecuado y ejecutar desde el directorio backend `uv run agenticos cmd mfa-unlock --user ACCOUNT_UUID --reason "Owner identity verified"`. El motivo no debe incluir credenciales. El comando registra la recuperación en la auditoría y solo reinicia los contadores: no elimina el autenticador, no sustituye los códigos de recuperación ni relaja la política de MFA.

Una cuenta con autenticador local también puede iniciar sesión por OIDC si el despliegue comprueba un contexto de MFA aceptado. Los demás proveedores remiten esa cuenta al acceso local. Guarda un código de recuperación por si pierdes el autenticador.

Los administradores de la instalación pueden exigir la verificación en dos pasos en **Administración → Despliegue → Acceso y cuentas**. Los propietarios y administradores de una organización pueden exigirla en **Seguridad**. Inicia sesión con un segundo factor verificado antes de cambiar cualquiera de las políticas. La política del despliegue se aplica en todas partes. La de la organización se aplica solo a esa organización.

La administración y las acciones de compartir desde una sesión personal siguen la política de la organización propietaria del recurso, aunque esté seleccionada otra. Sigue siendo posible rechazar una invitación propia cuando solo la organización exige MFA; el requisito de MFA para todo el despliegue sigue aplicándose. La exportación de datos propios que incluya cualquier contenido de una organización protegida requiere una sesión verificada y se rechaza por completo si no la hay. Sigue disponible una exportación que contenga únicamente metadatos de la cuenta, la mera pertenencia o contenido de organizaciones sin ese requisito.

Una sesión existente sin MFA verificada permite configurar la aplicación de autenticación. El acceso se recupera al configurarla o al volver a iniciar sesión con MFA verificada. Con OIDC, AgenticOS comprueba el contexto aceptado en el token de ID. Las claves de API y las identidades de servicio conservan sus permisos. Los enlaces públicos diseñados para el acceso anónimo siguen siendo públicos.

La lista de usuarios del despliegue y la lista de miembros para los administradores de la organización muestran la aplicación local y la verificación previa de MFA mediante OIDC. La insignia de OIDC indica la última verificación. El control de acceso se basa en la sesión actual.

La conversación de configuración del administrador y el inicio de un miembro no piden una aplicación de autenticación; en su lugar, la lista **Finish setup** del dashboard ofrece **Require two-step verification**. Las etapas de configuración del despliegue y de la organización conservan sus pasos de política: los administradores del despliegue pueden establecer el requisito en el paso de acceso y los de la organización en los ajustes del espacio de trabajo. Ambos pueden configurar su aplicación de autenticación en ese mismo paso antes de aplicar el requisito.

## Quién puede registrarse { #who-may-register }

`signup_mode`, aplicado en `app/services/signup_policy.py` —el único lugar— y
controla **todos** los caminos que acuñan una cuenta: el formulario de registro y
un inicio de sesión a través de un proveedor de identidad. Nada en un callback
OAuth u OIDC se parece a un registro, y un despliegue con inicio de sesión único
y el formulario de registro cerrado no estaría cerrado en absoluto si esa rama no
estuviera controlada, así que `get_or_create_oauth_user` consulta la misma
política antes de crear la cuenta. Un inicio de sesión SSO rechazado vuelve a la
página de acceso llevando la frase de la propia política, la misma que muestra el
formulario de registro.

| Modo | Efecto |
|---|---|
| `open` | Cualquiera puede registrarse. El valor por defecto, y lo que era todo despliegue antes de esta funcionalidad. |
| `invite_only` | Solo una dirección que alguna organización haya invitado de verdad. |
| `closed` | Nadie se registra, por ninguna vía: una invitación no lo anula. |

La conversación de configuración del administrador de la aplicación cambia `open`
a `invite_only` cuando se abre su última intervención mientras la etapa de
despliegue sigue sin terminar, de modo que un despliegue configurado así no acepta
desconocidos por defecto. **Decide who can join** en la lista **Finish setup** del
dashboard lleva a **Administración → Despliegue → Acceso y cuentas**, donde se
vuelve a cambiar el modo. Un despliegue cuyo administrador terminó antes la etapa
de despliegue conserva su modo.

Con `closed`, la página de registro indica a quien tiene una invitación que inicie
sesión, porque solo una cuenta existente puede aceptarla, y el diálogo de
invitación avisa al administrador de que alguien sin cuenta no podrá unirse hasta
que el registro se abra a las personas invitadas.

En los tres, un `allowed_email_domains` no vacío restringe quién puede
registrarse siquiera. **Una invitación anula esa lista**: alguien con
`members:invite` nombró la dirección a propósito, y una lista de dominios es
política del despliegue frente a desconocidos, no un veto sobre un acto
deliberado. A `closed` no lo anula nada, porque un «cerrado» que deja pasar
algunos registros no está cerrado.

**Un mapeo de grupo del directorio cuenta como una invitación.** `invite_only` y
la lista de dominios admiten un primer inicio de sesión a través del directorio
(LDAP o Kerberos), o a través de OIDC con un claim de grupos, cuyos grupos
coincidan con el mapeo de alguna organización: quien escribió el mapeo tenía
`members:manage` y `roles:manage` y decidió que todos los de ese grupo tienen su
sitio allí. `closed` lo sigue rechazando. Véase
[Mapeos de grupos del directorio](directory.md#directory-group-mappings).

**`closed` significa cerrado, y no hay ningún camino en el que un administrador
cree una cuenta.** Deliberadamente: una cuenta necesita una contraseña elegida
por su dueño, así que añadir a alguien significa abrirle el registro *a esa
persona*, que es para lo que está `invite_only`. Un modo que permitiera a un
administrador acuñar cuentas sería un tercer camino que acuña una, y los dos que
ya existen son toda la razón por la que `signup_policy` es un módulo y no una
comprobación dentro de `register`. Así que un despliegue que tiene que admitir a
una persona más cambia a `invite_only` y la invita.

Tres cosas más sobre esto que es fácil equivocar, y que se equivocaron:

**El primer usuario siempre se admite.** Una instalación nueva no tiene cuentas.
La primera cuenta confirmada obtiene la autoridad de administrador (`is_app_admin`),
tanto con contraseña como por OAuth. Un bloqueo transaccional concede esta excepción
a un solo registro concurrente. Los demás deben cumplir la política configurada;
si el primero se revierte, otro puede obtener la autoridad inicial.

**`invite_only` existe porque cerrar el registro rompería si no las
invitaciones.** `InvitationService.accept` exige un usuario ya autenticado, así
que una persona invitada tiene que registrarse primero. La política pregunta a
`invitation_repo.first_pending_admitting`, que es cross-tenant por construcción:
el registro ocurre antes de que se elija una organización. Lo que mantiene eso
seguro es adónde va la respuesta: la política la convierte en un rechazo
booleano, así que un desconocido que sondee el formulario de registro aprende que
alguien invitó a esa dirección y nunca qué organización lo hizo.

**Cómo se reconoce una invitación depende de si el registro lleva su token**, y
las dos respuestas cubren formas distintas:

| Llega con | Reconocida por | Qué formas admite |
|---|---|---|
| Un token (resuelto desde la invitación preparada, nunca en el cuerpo del registro) | `invitation_admission.admits` | Cualquier invitación viva que admita la dirección, incluido un enlace que no restringe **ninguna** dirección, que es la forma que nada más puede ver |
| Sin token | `invitation_repo.first_pending_admitting` | Una invitación por correo para esa dirección, o un enlace acotado a su dominio |

El token es la única prueba disponible para un enlace compartible que no lleva ni
dirección ni dominio. Una consulta sobre la dirección enviada no puede
reconocerlo, así que honrarlo *sin* prueba de posesión convertiría un único
enlace abierto en cualquier parte del despliegue en registro abierto para todo
internet. Tener el token es esa prueba.

Un token que no nombra nada vivo cae a la pregunta por la dirección en lugar de
rechazar: un enlace caducado guardado en marcadores no debería convertir un
registro que por lo demás estaría permitido en un error sobre algo que la persona
no puede arreglar.

**Registrarse con un token no acepta la invitación.** Admite la cuenta y nada
más; unirse a la organización sigue siendo `InvitationService.accept`, que la
consola llama por su cuenta en cuanto la cuenta nueva tiene sesión. Un token en el cuerpo de un registro no
autenticado que además concediera membresía sería una concesión de membresía en
una ruta pública.

La consola nunca lleva el token a través del rodeo por el inicio de sesión. Un
invitado sin cuenta abre `/invitations/<token>`; `AuthGuard` canjea el token en
el servidor por un identificador opaco que guarda en una cookie `httpOnly` que el
navegador no puede leer, y lo envía a
`/login?returnTo=/invitations/pending?flow=…`: un destino sin credencial, así que
el token no está ni en el `returnTo`, ni en el historial del navegador, ni en el
almacenamiento de sesión.

La página de inicio de sesión ofrece el registro con la misma dirección de
retorno. Ambos formularios muestran «Join *organización*» con la organización,
el rol y la dirección de la vista previa. El registro rellena la dirección invitada.

Si el canje falla —servidor inalcanzable, un rate
limit—, el guard se queda en el enlace de invitación y ofrece reintentar en lugar
de marcharse sin nada preparado, porque el enlace es la única credencial del
invitado. Un enlace que el servidor rechaza —caducado, retirado o ya usado— no
recibe reintento, porque ninguno podría salir bien: la página dice que el enlace
ya no se puede usar, pide uno nuevo y ofrece iniciar sesión a quien ya se unió.

Quien ya ha iniciado sesión tiene el enlace preparado del mismo modo y ve «Join
*organización*» con el rol que concede. Nada lo une hasta que lo confirma.

El `flow` es un id aleatorio que el canje acuña por cada preparación, y la cookie
lleva su nombre. No es una credencial: sin la cookie no nombra nada. Está ahí
porque un único nombre fijo de cookie es una sola ranura: dos enlaces de
invitación abiertos en paralelo sin sesión se pisaban el uno al otro, y las dos
pestañas pendientes canjeaban luego el segundo. Ahora cada pestaña canjea
exactamente la cookie que nombra su propio flow.

«Create an account» continúa desde ese destino sin credencial, y el proxy de
registro reenvía como cabecera el handle preparado del flow nombrado, así que la
admisión del registro sigue teniendo el token que necesita sin que este pise
nunca una URL ni el cuerpo.

Tras iniciar sesión o registrarse, la página pendiente
canjea el handle y acepta al momento, sin una segunda confirmación, y abre la
configuración en la organización a la que se unió: la misma forma que el intercambio del código OAuth, un sustituto
opaco, de un solo uso y caducable, para que la credencial nunca viaje por URL.

El backend gasta el handle solo cuando la aceptación sale bien, y entonces la
consola borra la cookie. Ante un rechazo solo la borra cuando ya no se puede
aceptar desde este navegador nada de lo que nombra el handle: una invitación
muerta (400), un handle que el servidor ya no guarda (404) o una pertenencia que
la persona ya tiene (409). Una cuenta equivocada (403), una organización llena
(402), un rate limit (429), un fallo del servidor o un backend inalcanzable la
dejan, para que pueda iniciar sesión otra cuenta, se libere una plaza o un
reintento termine el mismo flujo.

Un handle preparado vive 30 minutos en Redis y se renueva cada vez que se lee: la
vista previa, la admisión de un registro, el inicio de sesión con un proveedor y
la aceptación. Las páginas de inicio de sesión y de registro lo leen cada diez
minutos mientras están abiertas, así que un registro lento o un restablecimiento
de contraseña no lo pierden, y la vida de 24 horas de la cookie limita las
renovaciones. Un handle caducado pide al invitado que vuelva a abrir el enlace de
invitación.

Cada rechazo de una aceptación lleva un `code`, porque cada uno tiene una salida
distinta:

| Estado | `code` | Salida |
|---|---|---|
| 400 | `INVITATION_EXPIRED`, `INVITATION_REVOKED` (retirada o rechazada), `INVITATION_ALREADY_USED`, `INVITATION_USED_UP` | Pide un enlace nuevo a quien te invitó |
| 409 | `INVITATION_ALREADY_MEMBER`, con `organization_id` y `organization_name` | Abre esa organización; también es la respuesta a una invitación gastada que se reabre tras unirse |
| 403 | `INVITATION_WRONG_ACCOUNT`, solo con un `invited_email` enmascarado (`j***@acme.com`) o el `email_domain` del enlace | Cierra la sesión y continúa con la cuenta invitada |
| 402 | ninguno; `seats_limit` y `current` en los detalles | Espera a que un administrador libere o añada una plaza |

La cuenta equivocada es un 403, no un 401: la sesión es válida, y la consola lee
un 401 como una sesión caducada y cierra la sesión de la persona.

**Forgot password** conserva la página desde la que se abrió, como una invitación
pendiente, a lo largo del correo y el formulario de restablecimiento, y el inicio
de sesión posterior vuelve allí. El correo de invitación indica el rol y cuándo
caduca la invitación.

**Un enlace con `max_uses` limita cuentas, no solo adhesiones.**

`used_count` cuenta aceptaciones, y aceptar necesita una sesión, así que un techo
leído solo de ahí no limitaba nada de lo que hacía un registro. Un enlace de un
solo uso publicado en un canal admitía tantas cuentas como alguien quisiera
crear, en el despliegue que acababa de cerrar el registro.

Así que un uso se **reserva** primero para la dirección que se registra:
`reserved_emails` en la fila, y `used_count + reserved_emails` es lo que
significa «gastado». La reserva es un único `UPDATE` condicional, porque dos
registros compitiendo por el último uso leerían si no el mismo recuento.

Aceptar saca la dirección de la lista mientras incrementa el recuento, lo que lo
conserva: quien se registró con un enlace de un solo uso todavía puede unirse.

Una reserva que nadie acepta sigue gastada (`max_uses` es a cuántas personas
admite un enlace, y una cuenta creada con él fue admitida) y muere con la
invitación.

**Iniciar sesión con un provider también lleva la invitación, como su handle.**
El login del provider empieza en el mismo origen, en
`/api/oauth/<provider>/login`, para que el handle `httpOnly` preparado pueda
adjuntarse al salto cross-origin que el navegador hace a continuación:
`/oauth/google/login?invitation_handle=…`, que el backend resuelve al token que
guarda en la sesión durante todo el viaje de ida y vuelta. El token nunca está en
esa URL. Sin esto, `invite_only` rechazaba el botón de Google precisamente para
los enlaces que necesitan un token —uno que no restringe ni dirección ni
dominio— mientras el formulario de contraseña de al lado aceptaba a la misma
persona.

**Iniciar sesión con un provider también es un registro.**
`get_or_create_oauth_user` es el segundo camino que crea una cuenta, y nada en un
callback de Google parece un registro, así que un despliegue con `closed` y un
botón de Google estaba de par en par hasta que se controlaron los dos. A quien
*ya* tiene una cuenta no se le vuelve a controlar: cerrar el registro cierra el
registro, y dejar fuera a un miembro de un despliegue al que pertenece no es lo
que dice el ajuste.

El formulario de registro lee la política del endpoint público de branding y
enuncia la regla **antes** de que nadie escriba nada. Un formulario que acepta
una dirección y luego informa de que «ese dominio de correo no puede registrarse»
es un formulario que miente; quien lo visita no tiene forma de saber que la regla
existe y lee el rechazo como que el producto está roto. Por eso también se
publican los dominios permitidos: no son un secreto, y el despliegue está en el
host de la propia empresa.

## Direcciones de correo confirmadas { #confirmed-email-addresses }

Una cuenta creada con contraseña tiene una dirección que alguien escribió. La
dirección está **confirmada** (`users.email_verified_at`) cuando quien la tiene la
demuestra: un enlace de inicio de sesión, un restablecimiento de contraseña
completado, un cambio de dirección completado, una cuenta que creó un proveedor o
el directorio, el operador avalando la cuenta que creó `bootstrap`, o un
administrador.

**Por defecto, la confirmación no es obligatoria.** Una cuenta funciona desde su
primer inicio de sesión y se une enseguida a la organización por defecto. Tres
cosas siguen esperando una dirección confirmada, porque en ninguna de ellas se
trata de la propia persona que usa el despliegue:

- **Un proveedor o el directorio no se engancha a una cuenta con contraseña sin
  confirmar.** Se rechaza iniciar sesión con Google, OIDC o el directorio con esa
  dirección, y se envía un enlace de inicio de sesión a la dirección. Abrirlo
  confirma la dirección; el siguiente inicio de sesión con el proveedor vincula las
  cuentas. Sin esto, quien registró con contraseña la dirección de otra persona
  compartiría la cuenta con ella tras su primer inicio de sesión con el proveedor.
- **Un enlace de invitación limitado a un dominio necesita una dirección
  confirmada.** Es la confianza de otra organización en el dominio. Una invitación
  nominal no la necesita.
- **La primera confirmación termina lo que había antes,** salvo que venga de un
  navegador que ya tiene una sesión de la cuenta iniciada con su contraseña.
  Consulta [lo que una cuenta configuró antes de confirmar su dirección](#what-an-account-set-up-before-its-address-was-confirmed).

**Un administrador puede exigirla:** *Require confirmed email addresses* en los
ajustes del despliegue (`email_confirmation_required`). Con el ajuste activado, una
cuenta cuya dirección no está confirmada no puede usar el despliegue:

- un inicio de sesión con contraseña se rechaza con
  `403 EMAIL_CONFIRMATION_REQUIRED`, y se envía un enlace de inicio de sesión a la
  dirección; abrirlo confirma la dirección e inicia la sesión;
- un refresco, un token de acceso, un socket y una clave API que emitió la cuenta
  se rechazan igual, así que una cuenta que ya tenía la sesión iniciada al
  activarse el requisito se detiene en su siguiente petición;
- un registro envía el enlace enseguida, y la cuenta se une a la organización por
  defecto cuando se confirma la dirección.

El requisito gobierna cómo la cuenta inicia sesión y llama a la API. Lo que
configuró antes de que se activara el requisito —rutinas, triggers, vigilancias,
cuentas de chat vinculadas— sigue ejecutándose como ella. Para detener también
eso, un administrador suspende la cuenta en *Administration → Users*, o la persona
confirma la dirección fuera de una sesión iniciada con la contraseña, lo que los
pausa (abajo).

Los administradores de la aplicación nunca quedan sujetos al requisito, así que no
puede dejar fuera de la consola a quienes lo gestionan. Para activar el requisito,
mantén habilitado el inicio de sesión local y configura el servidor SMTP del
despliegue. Antes de guardar, el servidor debe aceptar un mensaje de prueba para
el administrador. El proceso de tareas en segundo plano envía los enlaces de
confirmación y debe tener la misma configuración de correo que la API. El
ajuste solo se lee para una cuenta sin confirmar.

**Un administrador puede confirmar una dirección a mano.** En *Administration →
Users*, una cuenta sin confirmar lleva una insignia, y su panel lateral tiene
*Mark address confirmed* (`PUT /admin/users/{id}/email-confirmation`,
`{"confirmed": true}`). Es el administrador avalando la dirección: nada de lo que
tiene la cuenta termina, y se une a la organización por defecto si estaba
esperando eso. *Mark address unconfirmed* lo vuelve a quitar, y el siguiente
enlace de inicio de sesión de la persona es una primera confirmación, con todo lo
que eso conlleva. Ambas acciones se auditan (`admin.user.email_confirmation`) y se
avisa a todos los administradores.

### Lo que una cuenta configuró antes de confirmar su dirección { #what-an-account-set-up-before-its-address-was-confirmed }

Mientras una dirección no está confirmada, cualquiera pudo haberla registrado y
fijado la contraseña. Cuando la primera confirmación viene de alguien que no tiene
esa contraseña, el despliegue trata lo que había antes como posiblemente ajeno:

- la contraseña anterior se borra (la persona fija una nueva en la página de
  restablecimiento), todas las sesiones terminan, y las claves API, las
  aplicaciones conectadas, las cuentas de chat vinculadas y las fuentes de eventos
  de la cuenta se revocan o se detienen;
- todo lo que se ejecuta por sí solo como la cuenta queda **pausado**: las rutinas
  y programaciones que creó, los triggers de workflow y de tabla que se ejecutan
  como ella, las vigilancias y sus propias conexiones MCP;
- se avisa a la dirección.

Una cuenta que viene de una versión anterior con contraseña y además con una
identidad en un proveedor o en el directorio empieza sin confirmar, porque antes
un proveedor se enganchaba a cualquier cuenta con contraseña de la misma
dirección. Su siguiente inicio de sesión por el proveedor o el directorio es su
primera confirmación, con todo lo anterior, así que hay que volver a emitir sus
claves de API.

La pausa abarca toda la cuenta, en cada organización, incluida una que la persona
ya ha dejado. Nada avisa a los administradores de esa organización; ven la rutina
o el trigger como pausado en su propia página y pueden volver a activarlo allí.

No se borra nada. Tras iniciar sesión, la persona encuentra *Set up before you
confirmed this address* en los ajustes de su cuenta
(`GET /users/me/pre-confirmation`). Enumera lo que se configuró antes de la
confirmación y lo que todavía puede alcanzar:

| En la lista | Se puede |
|---|---|
| Rutinas y programaciones | Volver a activar, o borrar |
| Triggers de workflow y de tabla | Volver a activar |
| Vigilancias | Volver a activar, o borrar |
| Sus propias conexiones MCP | Volver a activar, o borrar |
| Agents | Borrar, o conservar |
| Organizaciones que creó y conexiones MCP de organización que añadió | Ver, para que la persona sepa que existen |

Cada acción pasa por el mismo servicio, con la misma comprobación de acceso, que
en la propia página del elemento. Una rutina sigue necesitando que se revisen sus
fuentes antes de volver a ejecutarse, y una vigilancia, un agent que la ejecute.
Lo que está en una organización que la persona ha dejado, o que ya no puede ver,
no aparece en la lista. *Done* cierra la revisión; lo que siga pausado sigue
pausado.

Una confirmación desde el navegador que tiene la contraseña, de un administrador o
del operador no pausa nada: es la misma persona, o alguien que la avala.

## Dónde empieza una cuenta nueva { #where-a-new-account-starts }

Lo deciden dos ajustes junto al modo de registro, ambos en **Cuentas nuevas** de
`/admin/settings`, y ambos se aplican a las cuentas creadas después: una
organización personal existente se queda (#2156).

| Ajuste | Por defecto | Efecto |
|---|---|---|
| `personal_organizations` | activado | Cada cuenta nueva recibe una organización propia, con ella misma como Owner. |
| `default_organization_id` | ninguna | Cada cuenta nueva se une a esta organización, con `default_organization_role`. |
| `default_organization_role` | `member` | Cualquier rol salvo `owner`; un ajuste que hiciera owner a cada recién llegado les daría a todos las llaves de la empresa. |

Un despliegue abierto a personas independientes mantiene los valores por defecto.
Un despliegue para una sola empresa desactiva las organizaciones personales y
nombra la organización de la empresa, así que un compañero empieza donde están los
agents y el conocimiento de la empresa, y nadie ejecuta agents con un budget, una
política de aprobaciones y un registro de auditoría propios junto a los de la
empresa. Una organización personal no puede ser la organización por defecto, y
borrar la organización por defecto vacía el ajuste.

**Una invitación a la organización por defecto tiene prioridad.** Una invitación
nombra su propio rol, y aceptar una a una organización a la que la persona ya
pertenece se rechaza; así que quien se registra con una invitación a la
organización por defecto, o tiene una pendiente para su dirección, no se une a ella
al registrarse. Se une al aceptarla, con el rol de la invitación.

Donde el despliegue [exige direcciones confirmadas](#confirmed-email-addresses),
el registro conserva el ID de la invitación hasta confirmar la dirección, nunca
su token de acceso. La confirmación comprueba de nuevo la invitación y la regla
actual del despliegue; la aceptación sigue comprobando el rol, la caducidad, la
revocación y el límite de usos. El ID no concede membresía por sí solo. La
actualización no reconstruye el contexto de invitaciones de registros anteriores.

**Solo la regla propia del despliegue une a alguien a ella.** Una cuenta admitida
por el propio modo de registro — un despliegue abierto, una dirección de un
dominio permitido — se une a la organización por defecto. Una admitida solo por la
invitación o el mapeo de directorio de otra organización, no: los responsables de
esa organización avalaron a la persona ante su propia organización, y unirla a la
por defecto les permitiría añadir personas a una organización que no gestionan.

**Donde el despliegue exige direcciones confirmadas, solo cuando la dirección
está confirmada.** Por defecto, una cuenta creada con contraseña se une al
registrarse. Con [el requisito](#confirmed-email-addresses) activado, se une al
abrir el enlace de inicio de sesión que se le envía al registrarse, o al confirmar
su dirección de otro modo: un enlace de inicio de sesión posterior, un
restablecimiento de contraseña, un cambio de dirección o un administrador. La regla
del despliegue se vuelve a leer entonces, así que una cuenta que la regla ya no
admite no se une. Una cuenta que esperó y inicia sesión después de desactivarse el
requisito se une entonces. Una cuenta creada por un proveedor de inicio de sesión o
el directorio se une enseguida, porque el proveedor ya confirmó la dirección.

**La organización por defecto es también donde aterriza una sesión.** Una petición
con token de sesión y sin `X-Organization-Id` actúa en la organización por defecto
cuando la persona pertenece a ella, luego en su personal, luego en la única que
tenga. Quien tiene donde elegir y no envía la cabecera recibe un `400` que la nombra
en vez de una suposición; consulta [la cabecera de organización](api.md#the-organization-header).
La consola selecciona la misma organización cuando no hay otra seleccionada, y
aceptar una invitación cambia la consola a la organización a la que se unió.

## Encontrar un tenant entre todos ellos { #finding-one-tenant-among-all-of-them }

`GET /admin/organizations` es la única superficie que responde a *qué tenants
existen*, y es solo para el app admin por la razón que la hace útil: es
cross-tenant por construcción. Responde con una página de organizaciones, cada
una con su número de miembros y de agents y su owner más antiguo: a quién
preguntar por ella. Todos los campos de owner son nulos a la vez en una
organización cuyo último owner se marchó, un estado que solo el administrador del
despliegue puede arreglar y que por tanto hay que mostrarle.

| Parámetro | |
|---|---|
| `search` | Nombre, slug o la dirección del owner. El término es texto, no un patrón: `100%` encuentra al tenant que se llama así en lugar de a todos |
| `sort_by` | `name`, `slug`, `members`, `agents`, `created_at`. Cualquier otra cosa es un 422 |
| `sort_dir` | `asc` / `desc`, con los más nuevos primero por defecto |
| `kind` | `personal`, `team` o `all`. A cada cuenta se le da una organización personal al registrarse salvo que el despliegue lo haya desactivado, así que en la mayoría de despliegues son casi toda la lista |
| `skip`, `limit` | Una página del servidor, hasta 100 |

**Todo ello ocurre en SQL, antes de `OFFSET`/`LIMIT`**, y `total` cuenta aquello
a lo que se acotó, no el despliegue entero. Esa es la diferencia entre ordenar y
aparentarlo: una página ordenada después de llegar afirma un orden sobre toda la
colección que cincuenta filas no pueden dar, y por eso la lista de tenants del
administrador no llevaba ningún control mientras la ruta no respondía a ninguno
(#921). El orden desempata por el id, así que paginar una columna donde las filas
comparten valor lista cada una de ellas una sola vez.

Una columna fuera del conjunto se rechaza por su nombre en lugar de compararse
contra nada, por las dos razones por las que `GET /runs` rechaza una: una página
vacía se lee como *este despliegue no tiene tenants*, y un `ORDER BY` ensamblado
a partir de una query string es una superficie de inyección.

## Un app admin no puede dejar al despliegue sin acceso desde la consola { #an-app-admin-cannot-lock-the-deployment-out-through-the-console }

!!! warning "El bloqueo autoinfligido que esto evita"

    En la instalación de un solo administrador que produce
    `make platform-bootstrap`, un clic despistado en tu propia fila terminaba con
    la administración hasta que alguien llegara a un terminal. La recuperación es
    `agenticos cmd create-app-admin <email>` desde una shell: el correo es un
    argumento obligatorio.

En tu propia fila de `/admin/users`, el panel oculta las opciones de suspender
la cuenta y actuar como ese usuario. La API rechaza ambas acciones y explica
por qué no puedes borrar tu propia cuenta.

Para otra cuenta, abre las acciones de la cuenta para ver el comando de la CLI
que corresponde a su estado actual. Ejecuta `agenticos cmd create-app-admin EMAIL`
en el servidor para conceder permisos de administrador del despliegue o añade
`--revoke` para retirarlos. Sustituye `EMAIL` por la dirección de correo de la
cuenta. Antes de retirar los permisos, comprueba que otro administrador activo
del despliegue pueda iniciar sesión.

El despliegue no puede quedarse sin ningún app admin a través de la API: el único
privilegio global se concede solo por CLI (`agenticos cmd create-app-admin`) y no
hay petición que lo quite, así que el conjunto de app admins solo mengua por
borrado, y borrar al *último* es borrarte a ti, lo cual se rechaza. Quitar a un
administrador que se marcha de verdad es la acción de otro administrador, que es
también lo que mantiene legible el rastro de auditoría. La recuperación, si
alguna vez hace falta, sigue siendo `create-app-admin` desde una shell en el
despliegue.

Ese argumento va sobre el *conjunto*, y durante un tiempo el código iba sobre una
fila.

Dos administradores borrándose el uno al otro no estaban borrándose a sí mismos.
Bloquearon filas objetivo distintas, nunca compitieron y ambos hicieron commit:
cero app admins, recuperable solo escribiendo en la base de datos (#1208).

Así que el borrado de un administrador toma `SELECT ... FOR UPDATE` sobre el
conjunto de app admins, ordenado por id, antes de decidir. La segunda petición
espera, vuelve a leer el conjunto una vez que la primera ha hecho commit, y se
rechaza por vaciarlo.

Ordenado, porque dos peticiones tomando las mismas filas en distinto orden son un
deadlock y no una cola. Y tomado en cada borrado de usuario y no solo en el de un
administrador: borrar a un usuario es la acción de un administrador, no una ruta
caliente, y un orden total vale más que la contención que cuesta.

## Actuar como otra cuenta { #acting-as-another-account }

**Impersonate** en `/admin/users` empieza a actuar como esa persona desde tu
propio navegador. No se copia nada a ninguna parte: la consola cambia la cookie
de acceso de la sesión por una que nombra al objetivo, cada página se renderiza
como esa persona la vería, y una franja en la parte superior dice de quién es
esta cuenta y quién está actuando de verdad, con el único botón que lo termina.

Una impersonación es una **sesión**, no una credencial suelta. El token nombra una
fila en `sessions` con `impersonator_user_id` puesto, y la API lo rechaza en
cuanto esa fila se termina o ha caducado, o el administrador que hay detrás ya no
es un app admin activo; así que se detiene cuando pulsas **End impersonation**,
cuando la persona cierra sesión en todas partes o cambia su contraseña, cuando se
cumple la hora, o cuando el administrador es suspendido, degradado o borrado, lo
que ocurra primero. No se puede refrescar: la ventana es la del propio access
token, y la hora es el techo, no un arrendamiento renovable.

!!! note "Una conversación de chat abierta termina con ella"

    Una conversación de chat corre sobre un WebSocket que se autentica una vez,
    en el handshake. Ahora vuelve a ejecutar esa comprobación en cada mensaje,
    así que terminar una impersonación —o suspender la cuenta— cierra también un
    chat abierto, en lugar de solo rechazar la siguiente petición HTTP mientras
    el socket sigue respondiendo.

!!! note "La lista de dispositivos de la persona no la muestra"

    Una impersonación es una fila bajo su id que tiene un administrador, no un
    dispositivo desde el que ella inició sesión, así que no está en su lista de
    dispositivos, ni en el recuento de sesiones abiertas del panel, ni en su
    «última vez visto». Si se le dice o no es el ajuste de más abajo, y una fila
    en esa lista lo decidiría por ella.

**Si se avisa a la persona es una política, fijada en esta fila.**
`notify_impersonated_users` está desactivado por defecto; activado, se envía un
correo a la persona una vez, al empezar la impersonación, nombrando al
administrador. El rastro de auditoría registra la impersonación en cualquier caso
—tanto el inicio como el fin, con la sesión a la que pertenecen—, que es lo que
describe [Gobernanza](governance.md#audit).

## Avisos, y cerrar el despliegue { #notices-and-closing-the-deployment }

**El anuncio** es una frase con uno de tres estilos, mostrada como una franja
en la parte superior de la consola, encima de la navegación y de cada página, a
los usuarios con sesión hasta que la descartan. Es el único campo de esta
fila que *no* está en el endpoint público: un anuncio es un operador hablando con
la gente que usa el despliegue —una ventana de actualización, a quién escribir—,
así que tiene su propia ruta, `GET /api/v1/branding/notice`, detrás de una
sesión.

El descarte se indexa por el **mensaje mismo**, en el almacenamiento del propio
navegador. Una bandera haría invisible el siguiente anuncio para todos los que
descartaron el anterior; la marca de tiempo de la fila de ajustes desharía el
descarte de un aviso cada vez que se renombrara el despliegue. Lo que cambió es
el texto, así que el texto es la clave. Un almacenamiento que se niega a leerse o
escribirse —un modo privado, un webview embebido— significa «nada descartado» y
no una excepción: lanzada durante el render tiraría el dashboard para todo
usuario con sesión, y la franja se sigue cerrando mientras la página esté
abierta.

**El modo de mantenimiento mantiene cerrada la API**, no solo la consola.
`app/core/maintenance.py` es un middleware ASGI puro por encima de las rutas, así
que una página que alguien ya tuviera abierta deja de funcionar, que es toda la
diferencia entre un modo de mantenimiento y una franja. Su lista de permitidos es
corta y se prueba entrada por entrada:

- `/health*` — una sonda de disponibilidad que falla durante una ventana es un
  orquestador reiniciando el contenedor en el que el operador está trabajando.
- `/api/v1/branding` — la página cerrada tiene que poder decir cómo se llama este
  despliegue y por qué está cerrado.
- `/api/v1/auth/*` — un administrador tiene que poder iniciar sesión **mientras**
  la ventana está abierta.
- `/api/v1/admin/*` — y llegar entonces al interruptor.
- La documentación y el esquema OpenAPI, que no sirven datos.

Todo lo demás es un 503 con `Retry-After`. No lee ninguna sesión —eso significaría
verificar un token por encima del grafo de dependencias—, así que ampliar la ruta
a `/api/v1/admin/*` no amplía la autoridad: `CurrentAppAdmin` rechaza allí a quien
no sea administrador exactamente igual que siempre.

**Falla abriendo.** Una puerta que no puede leer su propio interruptor —un
parpadeo de Redis, una migración que no se ha ejecutado— deja pasar el tráfico,
porque la alternativa convierte un hipo de infraestructura en una caída total que
nadie programó.

El veredicto se cachea en el Redis que todo worker ya comparte: escrito **después
del commit**, para que el interruptor sea inmediato y la caché nunca pueda
anunciar un estado que la base de datos revirtió; publicado de forma anticipada,
una petición que luego fallaba dejaba una ventana desactivada reabriendo el
despliegue durante hasta el TTL. Lleva además un TTL de 30 segundos, así que una
escritura que nunca llegó a Redis se cura sola en lugar de dejar el despliegue
abierto durante una ventana que alguien programó.

**Y una página ya abierta se entera.** El contexto de branding lo resuelve una
sola vez el layout raíz del servidor y no cambia en toda la vida de una página,
así que una ventana abierta después dejaba cada pestaña abierta en un dashboard
cuyas peticiones habían empezado todas a responder 503, sin nada en pantalla que
dijera por qué; y cerrarla dejaba una pestaña en la pantalla de mantenimiento
hasta que alguien recargaba. `GET /api/v1/branding/notice` lleva el veredicto de
mantenimiento junto al anuncio y se consulta una vez por minuto, que es una
petición para las dos respuestas en lugar de dos que pueden discrepar sobre una
misma fila.

En la consola, el administrador ve una franja en lugar de la página cerrada. Es
la única persona que puede terminar la ventana, y un modo de mantenimiento que
además esconde el interruptor es una caída.

## Cuánto puede ocupar una sola cuenta { #how-much-one-account-may-take-up }

En **Despliegue → Límites de archivos** (`/admin/settings?section=files`), fija entre 1 y 100 MiB por archivo normal. Cada proyecto, chat y base de conocimiento admite por defecto `3072` MiB (3 GiB). El chat hereda el ajuste del proyecto hasta que lo desvincules. Cada recurso tiene su propio contador. Escribe `0` para eliminar el límite total o borra el campo para restaurar el valor predeterminado. El modo Archivos también tiene un límite predeterminado de 160 MiB de datos codificados en la base de datos. El espacio, los límites del proveedor y las escrituras mediante comandos dependen del host.

Dos techos, ambos en la misma fila y ambos **nulos por defecto, y nulo significa
sin límite en lugar de «sin configurar»**. Un despliegue autoalojado para una
sola empresa no quiere ninguno; un despliegue abierto a registros quiere los dos,
porque si no una cuenta puede acuñar tenants sin límite.

| Ajuste | Cuenta | No cuenta |
|---|---|---|
| Organizations per account | Las organizaciones que una cuenta **posee**, la personal incluida | Aquellas a las que otro la invitó |
| Agents per organization | Los agents que tiene la organización | Los agents archivados |

**Cada transición hacia el estado contado se comprueba, no solo una creación.** Un
techo aplicado solo a filas nuevas es uno que se esquiva de lado: una organización
en su límite de agents archiva uno, crea un reemplazo y restaura el que archivó, y
a una cuenta en su límite de organizaciones se le entrega la de otro mediante
`transfer_ownership`. Así que `unarchive` y `transfer_ownership` hacen la misma
pregunta que `create`.

**Y el recuento se toma bajo un lock.** Leer `count(...) >= limit` y luego
escribir son dos sentencias, así que dos peticiones pasan ambas el recuento y
ambas insertan: el techo superado de forma determinista, con dos clics. Ninguna
restricción puede expresar «como mucho N filas así», por lo que `app/db/locks.py`
toma un advisory lock con alcance de transacción sobre el *sujeto* del techo: dos
peticiones sobre una misma cuenta hacen cola, peticiones sobre cuentas distintas
no se encuentran nunca, y el lock lo libera el commit o el rollback. Solo donde
hay un límite fijado, así que un despliegue sin topes no paga nada.

Ambas exclusiones son el punto del diseño y no un detalle de él. Que te inviten a
diez organizaciones es decisión de otro, y un techo que una persona no puede
controlar es un techo que le impide crear las suyas. Y archivar es como se retira
un agent: un techo que un agent retirado siguiera ocupando dejaría como única
vuelta por debajo de él un borrado, que se lleva por delante el historial de
versiones y la atribución de los runs.

El rechazo nombra el techo y el recuento contra el que se midió
(`{"limit": 5, "held": 5}`), así que «por qué no puedo» lo responde la respuesta y
no la memoria de un administrador. Se lanza en el servicio que crea la cosa, no en
la ruta, porque la ruta no es la única entrada.

La consola no espera a ese rechazo. `GET /agents/ceiling`, abierto a quien llama
con `agents:edit`, devuelve el límite (`limit`, null donde no hay ninguno) y si
una creación chocaría con él (`at_limit`), y, en el límite, la página Agentes
desactiva **New agent** y la instalación de plantillas y dice por qué, antes de
que nadie rellene un formulario.

Si otra creación alcanza el límite durante la creación guiada de un agent,
la guía termina en vez de bloquear la página alrededor de un botón desactivado.
Una creación exitosa de esa guía se registra antes de actualizar el límite,
por lo que ocupar la última plaza no interrumpe los pasos restantes del Builder.

El recuento en sí (`held`) solo lo recibe quien
llama con un `agents:view` que alcanza a todos los agentes de la organización:
incluye agentes que un miembro (Member) no ve, y comparado con su propio listado
diría cuántos se le ocultan. **Duplicate** y **Restore** se siguen rechazando solo
al intentarlo. La garantía sigue siendo el rechazo: el recuento es una previsión,
leída sin el bloqueo.

El schema rechaza el cero: una cuenta que no puede poseer ninguna organización es
una cuenta que no se puede crear, ya que el registro da a cada una su propia
organización personal.

## En qué formato puede subirse un dictado { #what-a-dictation-may-be-uploaded-as }

`dictation_compressed_audio`, **desactivado por defecto**, decide el formato de
todo [dictado](ml-services.md#dictation-in-chat) del despliegue - el composer de
`/chat`, las páginas alojadas y los widgets, en todas las organizaciones.
Desactivado, el servidor acepta un único formato: WAV con PCM de 16 bits, mono y
16 kHz, que graba cualquier navegador. Su duración es su tamaño, 32.000 bytes por
segundo, así que el servidor cuenta las muestras y el dictado más largo limita
con exactitud lo que cuesta una grabación.

Activado, se aceptan además WebM, Ogg y MP4, y las subidas pesan más o menos una
octava parte. Su duración se lee de la propia cabecera del archivo, que un archivo hecho
a mano puede declarar por debajo: un dictado puede llevar entonces hasta unas
cuarenta veces el dictado más largo dentro del límite de tamaño. En una
[página o un widget públicos](channels.md#what-it-costs-and-what-bounds-it)
cualquiera que tenga el enlace puede enviar uno, cobrado a la cuenta del provider
de la organización y fuera de todo budget.

Por eso el interruptor de `/admin/settings` pregunta antes. Activarlo abre un
diálogo que nombra esos riesgos y solo habilita su botón de confirmar cuando se
marca una casilla que dice que se han leído; desactivarlo no pregunta nada. En
ambos casos se guarda con el resto del formulario y se audita como cualquier otro
campo. Los navegadores lo siguen la próxima vez que una página pregunta: el
formato en que graban es el que anuncia el servidor, nunca una lista guardada en
el cliente.

## La fila { #the-row }

Una sola fila para toda la instalación, custodiada por la base de datos y no por
una convención que nadie ve: `singleton` es único y está restringido a verdadero,
así que una segunda identidad es un `IntegrityError` en lugar de un despliegue que
calladamente tiene dos y sirve aquella que una consulta ordenó primero. La
escritura es un único `INSERT ... ON CONFLICT DO UPDATE`, porque un
leer-luego-insertar compite consigo mismo en cuanto dos administradores guardan
desde dos pestañas.

**No se siembra nada.** Sin fila significa todos los valores por defecto, que es
exactamente el estado de un despliegue que nadie ha configurado; e importa porque
el endpoint público de branding no está autenticado y se alcanza en cada carga de
página en frío, así que una lectura que creara la fila permitiría a un desconocido
provocar un `INSERT`.

Cada escritura se audita en `app_admin_audit_logs`, nombrando los **campos** y
nunca sus valores: un anuncio y una lista de dominios son ambos texto del
operador, y una fila de auditoría sobrevive al cuerpo de la petición del que vino.

## Un rechazo de este despliegue siempre tiene el mismo aspecto { #a-refusal-from-this-deployment-always-looks-the-same }

Vale la pena decirlo aquí porque cerrar un despliegue es la funcionalidad con más
probabilidades de producir uno que una persona no haya visto nunca.
`app/api/exception_handlers.py` pone **cada** rechazo en
`{"error": {"code", "message", "details"}}`:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Agent not found",
    "details": { "agent_id": "…" }
  }
}
```

Eso cubre las excepciones de dominio, la validación de schema y, desde #917,
también `HTTPException`, lo que cubre un 405, una ruta sin coincidencia y las
veintidós rutas que lanzan una directamente. Dos formas en el cable significan que
cada llamante o maneja las dos o maneja mal una en silencio.

Una petición con el método equivocado respondía antes **500** en lugar de 405, en
todas las rutas. La instrumentación de FastAPI de OpenTelemetry deriva el nombre
de un span recorriendo `app.routes`, y su rama `Match.PARTIAL` —que es exactamente
«la ruta coincide y el método no»— lee `.path` sin protección; FastAPI 0.141 pone
objetos `_IncludedRouter` en esa lista y no lo tienen. `app/core/otel_compat.py`
proporciona, para esa rama, el mismo valor de reserva que upstream ya usa en la
rama que sí protegió. Sigue sin arreglarse en upstream a fecha de 0.65b0, y
`tests/test_otel_route_details.py` falla cuando se arregle, que es cuando el
módulo desaparece.

## Jobs en segundo plano { #background-jobs }

**Admin → System → Background jobs** (`/admin/system#jobs`) es la cola tal como la ve
el propietario del despliegue, y solo un app admin puede abrirla: la cola es del
despliegue, así que al propietario de una organización se le rechaza. La
cabecera cuenta los jobs en cada estado, nombra cada tipo pausado y el motivo,
lista los workers vivos y la próxima vez que se dispara cada programación.
Debajo están los jobs, del más reciente al más antiguo, filtrados por estado y
pool, cada uno con sus intentos y el error con el que terminó por última vez.

Bajo los contadores, **Activity** representa lo que terminó en las últimas
24 horas o los últimos 7 días, apilado según cómo acabó, junto a la espera más
larga de un job que ya toca ejecutar. **By kind** da para cada tipo su volumen,
sus muertes, su tiempo de ejecución en la mediana y el percentil 95, y cuánto
esperaron sus jobs a un worker: una espera que crece dice que a un pool le
faltan workers. El panel del despliegue muestra el mismo día como tarjeta.

Tres acciones, cada una auditada con quién la hizo:

- **Retry** da a un job muerto una nueva serie de intentos. Un ingest de
  documento muerto se rechaza: su copia de parseo se fue con él, así que
  reintenta el documento desde su base de conocimiento, que vuelve a parsear el
  archivo almacenado.
- **Cancel** retira un job que nadie ha empezado.
- **Resume** deja que los workers vuelvan a recoger un tipo pausado.

Un tipo lo pausa el cortacircuitos del worker: sus jobs mataron a su worker
`WORKER_BREAKER_DEATHS` veces seguidas, casi siempre un documento cuyo parseo se
queda sin memoria. Cada propietario recibe un aviso en la aplicación y por
correo, y la notificación no se puede desactivar: el trabajo de ese tipo se
acumula hasta que uno de ellos lo reanuda. Una pausa nombra la organización
cuyos jobs la provocaron, y para todas las demás el tipo sigue funcionando. Reintenta los jobs muertos solo
cuando la causa esté resuelta, o morirán igual; un ingest de documento muerto, desde su base de conocimiento. Los ajustes están en
[Configuración](configuration.md#background-work).

## Resumen { #recap }

- La identidad del despliegue es **una fila**, editada desde `/admin/settings`, y
  una columna nula significa *lo integrado* y no *vacío*.
- `signup_mode` se aplica en **un solo lugar** y controla ambos caminos que acuñan
  una cuenta. Una invitación anula una lista de dominios; nada anula `closed`.
- Una cuenta nueva recibe una **organización personal salvo que se haya
  desactivado**, y se une a la **organización por defecto** cuando hay una; ahí
  aterriza también una sesión que no nombra organización.
- Un app admin **no puede dejarse a sí mismo sin acceso** desde la consola.
- **La impersonación es una sesión**: iniciada desde la consola sin ningún token
  en el portapapeles, nombrada en una franja, terminada por el administrador, por
  la persona al cerrar sesión en todas partes, o por la hora. Si se avisa a la
  persona es `notify_impersonated_users`, desactivado por defecto.
- El dictado es **PCM en crudo salvo que `dictation_compressed_audio` esté
  activado**, y un administrador solo lo activa tras un diálogo que nombra lo que
  cuesta.
- Cada rechazo de este despliegue tiene el mismo aspecto, sea cual sea la capa que
  lo produjo.
