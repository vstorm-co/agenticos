---
source_sha: "1aabbf1da9f3"
---

# Permisos { #permissions }

Una regla, que sigue todo el código:

!!! quote "Los permisos se definen en código. Los roles se componen a partir de ellos."

    Los puntos de llamada comprueban **permisos**, nunca nombres de rol — así que
    añadir o rehacer un rol nunca implica editar un endpoint.

El catálogo es [`app/core/permissions.py`](reference/permissions.md). Es la única
fuente de verdad, y esta página la explica.

!!! warning "Hay tres capas, y son independientes"

    No forman una jerarquía y ninguna implica otra. Casi toda la confusión sobre
    el acceso en esta plataforma viene de suponer lo contrario.

    Hubo una cuarta - una columna `users.role` de `admin` | `user`, heredada de
    la plantilla del proyecto, con `User.has_role()`, `RoleChecker` y un alias
    `CurrentAdmin` detrás. Se quitó antes de que se aplastara la cadena de
    migraciones. Era una tercera respuesta a una pregunta que las dos de abajo ya
    respondían, y no coincidía con ninguna: una cuenta llamada
    `admin@example.com` estaba en `role = 'user'`, lo que se lee como una
    instalación rota y mandaba a la gente a arreglar la capa equivocada.

    No estaba del todo inerte, que es por lo que quitarla fue un cambio de
    comportamiento: `GET /conversations/{id}` y su hermano `/messages` dejaban
    caer el filtro de propiedad para cualquiera cuyo `role` dijera `admin`. Ahora
    no hay *lectura* de conversaciones entre usuarios en ninguna parte: el
    navegador de todo el despliegue se retiró en favor de Activity, y
    `/admin/conversations?user_id=` lista los hilos de una cuenta sin abrir
    ninguno.

```mermaid
flowchart TD
    subgraph L1["Layer 1 · the deployment"]
        A["<code>users.is_app_admin</code><br/>a boolean outside every organization"]
    end
    subgraph L2["Layer 2 · the organization"]
        B["a row in <code>organization_members</code><br/>carrying a name from <code>OrgRoleName</code>"]
    end
    subgraph L3["Layer 3 · one row"]
        C["<code>resource_grants</code><br/>and a resource's own visibility"]
    end
    A -.->|"bypasses, and the audit log is what holds it"| B
    B -->|"role scope"| E{{"effective access<br/><code>max(role scope, grant)</code>"}}
    C -->|"grant on that row"| E
```

## Capa 1: `users.is_app_admin` - el superadmin del despliegue { #layer-1-usersis_app_admin-the-deployment-superadmin }

Un booleano sobre el usuario, enteramente fuera de las organizaciones. Dos
efectos:

1. **Una puerta en las rutas del despliegue.** `CurrentAppAdmin` protege
   `/admin/users`, `/admin/stats`, `/admin/conversations` (un listado, nunca una
   transcripción), `/admin/ratings`, `/admin/announcements`,
   `/admin/notifications/deliveries` y los endpoints masivos de `/rag`. Los
   anuncios están aquí y no detrás de un `Perm` porque
   cada entrada del catálogo de permisos se resuelve contra una sola
   organización, y ninguna puede expresar "cada organización"
   ([Governance](governance.md#alerts)).
2. **Acceso administrativo en una sesión activa.** `PrincipalService` comprueba
   el contexto de ejecución y la credencial. En una sesión o conexión WebSocket
   activa, el administrador puede actuar en toda la instalación donde la ruta lo
   admita. Una clave API requiere además `deployment:admin` y sigue limitada a los
   ámbitos concedidos. Se mantienen los requisitos de acceso a la organización
   y las comprobaciones de propiedad.

Las tareas en cola, los flujos de trabajo, las ejecuciones periódicas y los
mensajes de canales vinculados usan el rol actual del miembro. No heredan acceso
administrativo de una sesión anterior. La marca de la cuenta sigue disponible
para la auditoría. La decisión corresponde a `app.services.authz.policies.app_admin_bypass`.

```bash
# Grant, or revoke with --revoke.
agenticos cmd create-app-admin someone@example.com
```

`agenticos cmd bootstrap` también se lo concede al owner que crea, de forma
idempotente.

!!! note "Un clon nuevo, una base de datos vieja"

    Si `/admin` se rechaza para la cuenta que creó el bootstrap, es casi seguro
    que la base de datos se arrancó antes de que existiera esa concesión. La
    columna vale `false` por defecto y nada la rellena hacia atrás. Ejecuta
    `create-app-admin`, arriba.

## Capa 2: el rol de la organización { #layer-2-the-organization-role }

Una fila en `organization_members` - una por organización y usuario - que lleva
un valor de `OrgRoleName`. Aquí es donde se toma la gran mayoría de las
decisiones.

Dos clases de permiso, y se comportan de forma distinta.

Los permisos **globales** son binarios y valen para toda la organización:
`members:view`, `members:manage`, `roles:manage`, `org:settings`, `org:delete`,
`budgets:manage`, `approvals:decide`, `promotions:override`, `connections:view`, `connections:manage`, `models:manage`,
`channels:manage`, `runs:view`, `audit:read`, `ml:invoke`, `api_keys:create`, `api_keys:view`, `api_keys:revoke`, `personal:consent`, `mcp:personal:use`, `rooms:create`.

**Crear** es un permiso global propio para cada tipo de recurso:
`agents:create`, `collections:create`, `skills:create`, `context:create`, `tables:create`,
`workflows:create`, `secrets:create`, `artifacts:create`, `datasets:create`,
`event_sources:create` y `projects:create`. No tiene alcance, porque todavía no existe una
fila a la que un alcance pueda llegar. Está separado de `edit` porque un grant
amplía `edit` sobre una fila, y compartir nunca debe convertirse en la autoridad
para añadir filas nuevas. Cada rol integrado tiene `<resource>:create` justo donde
tiene `<resource>:edit` en algún alcance, así que un Operator solo tiene
`projects:create`. Las conexiones MCP son la excepción: `mcp:manage` cubre añadir
una.

Para preparar el agente inicial de AgenticOS ya instalado se necesitan permisos para editar y publicar ese agente. Si la organización aún no lo tiene, la instalación también requiere `agents:create`.

Al crear un recurso, puedes elegir quién tendrá acceso, incluidas personas y grupos concretos. Para cambiar el acceso más adelante necesitas permiso para editar ese recurso.

Para guardar una credencial de integración nueva, necesitas `secrets:create`. Puedes abrir el formulario sin `secrets:view`, que controla el acceso a la lista de credenciales guardadas. Para conectar una aplicación que actúa en nombre de un usuario, también necesitas permiso para editar la credencial seleccionada.

Guardar una visualización del chat como aplicación nueva requiere `artifacts:create`. Actualizar una aplicación guardada requiere `artifacts:edit` sobre esa aplicación. Cuando
un agente con Apps habilitadas publica una página nueva en nombre de un miembro,
el servicio comprueba su pertenencia actual a la organización. Un rol personalizado
necesita `artifacts:create`. Los roles integrados, incluido Operator, conservan la
posibilidad de publicar mediante un run autorizado. Solo el propietario y las
personas con permiso de edición pueden modificar una página existente.

Quien pueda editar el agente, consultar sus ejecuciones y leer la habilidad sin cambios puede volver a vincularla tras deshacer la sugerencia sin crear una copia. Crear un conjunto de pruebas de una habilidad requiere `datasets:create` y `datasets:edit`. El servicio configura la evaluación incluso para un conjunto vacío.

La memoria de la organización requiere `context:view` con alcance `SHARED` o superior. El acceso a los datos compartidos con un grupo también exige pertenecer a ese grupo en ese momento. Los mismos límites se aplican cuando el agente consulta la memoria y en las notificaciones de la bandeja de entrada. La memoria personal sigue disponible por separado.

Las claves de API y los grants OAuth emitidos antes de la separación
recibieron el permiso create de cada `edit` que tenían
(`0494_create_permissions.py`).

El scope explícito `mcp:personal:use` permite que las ejecuciones externas por API u OAuth usen las conexiones MCP personales del emisor de la credencial. Selecciónelo en **Custom** y confirme la delegación; ningún ajuste predefinido, incluido **Full access**, lo contiene, y las credenciales existentes conservan solo el acceso de la organización. No concede memoria personal, búsqueda de conversaciones ni consentimiento para rutinas. Las reanudaciones tras una aprobación conservan el propietario y la credencial originales; antes de invocar herramientas personales se comprueban de nuevo las cuentas conectadas, los scopes actuales de la clave y el acceso al agente principal y a los subagentes seleccionados automáticamente.

Aprobar rutinas y watches personales requiere el scope explícito `personal:consent`, seleccionado en **Custom** al emitir una clave o autorizar un cliente MCP. Se excluye de todos los preajustes, incluido **Full access**. La confirmación permite a la credencial aprobar rutinas y watches persistentes que usan tus conexiones y datos personales; los scopes habituales `agents:run` y `runs:view` no lo permiten. Las claves y autorizaciones MCP existentes no obtienen consentimiento personal automáticamente.

`approvals:decide` responde a la cola de aprobaciones de la organización. La
excepción es una llamada de la plataforma que pregunta siempre - el Architect
aceptando una mejora o publicando un agent: se ejecuta con la autoridad de
plataforma de la persona para la que actúa su run, así que solo esa persona, con su
propia sesión, puede aprobarla, y no necesita ningún permiso para ello. Cualquier
otra persona con `approvals:decide` puede rechazarla, y ni una clave de API ni una
sesión mediante suplantación pueden aprobarla. La cola indica en esa llamada quién
puede aprobarla.

Sin `approvals:decide`, la cola solo lista esas llamadas propias de
la persona, que también muestra su bandeja de entrada, así que la llamada de una
rutina le llega aunque no se pidiera en ninguna conversación.

`promotions:override` promociona una versión a un
[entorno que guardan sus suites de evals](environments.md#guarding-a-promotion-with-evals)
aunque no hayan pasado en ella, y cambia qué suites guardan uno. Lo tienen
owners y admins; promocionar en sí sigue siendo `agents:publish` sobre el agent.

`rooms:create` abre una [sala](console.md#rooms), una conversación que las personas
comparten por pertenencia. La tienen todos los roles integrados salvo `viewer`. También se puede asignar a un rol personalizado. Quién lee una
sala lo decide la pertenencia, no el rol: un owner o admin que no está en una sala
privada no la ve, y una sala abierta se encuentra y se une, nunca se lee desde fuera.

`api_keys:create` permite a un miembro emitir [claves de
API](api.md#organization-api-keys) para sí mismo, y cada uno ve y revoca las
suyas. `api_keys:view` lista las de todos y `api_keys:revoke` revoca las de todos -
dos permisos, para que un rol pueda revisar cada clave sin poder cortar la
integración de nadie. Una clave tiene un subconjunto de estos permisos, nunca más
de lo que su emisor tiene ahora.

!!! example "Por qué `ml:invoke` no es `agents:run`"

    A los [servicios de ML](ml-services.md) los llama otro componente con una
    clave, sin conversación y sin agent. Plegarlos dentro de `agents:run` daría
    a cada una de esas integraciones la capacidad de gastar el presupuesto de
    modelo de la organización, por ninguna razón más que la de que ambas cosas
    son "pedirle trabajo a la plataforma".

    Lo tienen todos los roles salvo `viewer`, porque leer la estructura de un
    documento no es un acto privilegiado; gastar dinero en un modelo sí lo es.

!!! example "Por qué `connections:view` y `connections:manage` son dos"

    Vigilar un host de sandbox — su lista de sesiones, su registro de actividad,
    los techos de memoria y CPU que impone su servicio — es lo que responde a
    "por qué acaba de recibir ese agent un 429", una pregunta por la que llaman a
    un operador de madrugada.

    Registrar un host, apuntarlo a una dirección y adjuntarle el secreto del
    vault que puede arrancar contenedores allí es otra autoridad distinta.

    Fundidos en uno, un operador solo podría obtener la lectura si se le
    concedieran también crear, editar y borrar. Aquí nada implica un permiso a
    partir de otro, así que un rol que gestiona conexiones tiene los dos.

    Los perfiles de modelo no forman parte de él. Crear, cambiar y borrar un perfil
    es `models:manage`, que tienen Owner, Admin y Builder. Una edición mueve a cada
    agent sobre el perfil, incluidos los que quien edita no puede editar, y un
    perfil sin clave puede apuntar a cualquier host. Poner la clave de un perfil,
    o mover el endpoint de un perfil que tiene clave, requiere además
    `secrets:view` sobre esa clave
    ([Modelos](models.md#changing-a-profiles-key-or-endpoint)).

    `connections:manage` es también lo que lista las integraciones de
    sincronización de la organización: las fuentes de todas las bases, con su
    configuración, el secreto del vault que usa cada una y su último error, y las
    fuentes sin asignar. `/org/integrations` y `GET /rag/sync/sources` devuelven
    esa lista, y la oferta del asistente de la base de conocimiento de reutilizar
    una (`GET /kb/{kb_id}/sync-sources/org-integrations`) la devuelve sin la base
    en la que está abierta. Leer una base, o tener una concesión sobre ella, no
    abre esa lista. Sin el permiso,
    `GET /rag/sync/sources` lista solo las fuentes que alimentan una base que lee
    quien llama, y el asistente omite la oferta.

Los permisos de **recurso** llevan un `Scope`, porque responden a la segunda
pregunta que un rol no puede: no "¿puede este rol tocar agents?" sino _qué_
agents.

`mcp:manage` es uno de ellos: un servidor MCP de la organización se puede limitar
a grupos o personas, como un skill
([Departamentos](departments.md#a-departments-mcp-servers)). Un rol que lo tiene en
`SHARED` ve los servidores de la organización, los suyos y los compartidos con él;
`ALL` los ve todos.

Con `OWN`, cada miembro gestiona las conexiones que ha creado y aquellas
para las que tiene una concesión explícita. Este alcance se aplica a la lista
de conexiones, la configuración y las exportaciones. Un workflow o un disparador
puede seguir usando un servidor disponible para toda la organización. Usarlo
no da derecho a modificar su configuración.

Los miembros con `connections:view` ven las cuentas de la organización en Vault. Para volver a conectar una cuenta o desconectarla necesitan `mcp:manage` sobre esa cuenta. El servicio también comprueba este permiso cuando un nuevo consentimiento sustituiría la conexión de la misma dirección.

Al volver a autorizar un servidor de la organización, el servicio comprueba el acceso a la conexión identificada por su nombre o entrada de catálogo. En los nuevos flujos OAuth de la organización, al volver del proveedor se comprueban de nuevo los permisos actuales de quien inició la autorización.

Crear, editar o retirar una plantilla de servidor personal modifica la galería de toda la organización. Estas acciones requieren `mcp:manage` con un alcance de al menos `SHARED`. Una concesión para una conexión individual no se extiende a su plantilla.

El mismo alcance es necesario para conectar o sustituir un portal de la organización, cambiar el intervalo de consulta de un buzón, elegir un buzón compartido de Outlook o un sitio de SharePoint y modificar correos desde un flujo de trabajo. Las rutinas y los flujos vuelven a comprobar el acceso antes de ejecutarse. La lectura del buzón propio y de OneDrive de la cuenta conectada sigue disponible sin este permiso.

### Scope { #scope }

Ordenado `NONE < OWN < SHARED < TEAM < ALL`.

| Scope | Alcanza |
| --- | --- |
| `NONE` | nada |
| `OWN` | las filas que esta persona posee |
| `SHARED` | las suyas, más lo que sea visible para la organización |
| `TEAM` | las suyas, más lo visible para el equipo y para la organización |
| `ALL` | todas las filas de la organización |

!!! info "Por qué los operadores de comparación están sobrecargados"

    `Scope` hereda de `str`, así que sin ellos Python compararía los valores
    alfabéticamente - `all < none < own`, lo contrario de lo que significan. Las
    comparaciones mixtas lanzan `TypeError` en vez de devolver una respuesta
    silenciosamente equivocada, porque una respuesta equivocada en una
    comprobación de autorización es peor que una ruidosa.

Hoy `TEAM` no lo usa ningún rol integrado; existe para los roles personalizados.

### Los roles integrados { #the-built-in-roles }

| Rol | Idea | Agents | Secretos | Globales |
| --- | --- | --- | --- | --- |
| `owner` | posee la organización | todos `ALL` | `ALL` | todo, incluido `org:delete` |
| `admin` | la lleva en el día a día | todos `ALL` | `ALL` | todo **menos** `org:delete` |
| `builder` | construye, y aprende de toda la organización | `view`/`run` `ALL`, `edit`/`publish` `SHARED` | `view` `SHARED`, `edit` `OWN` | `mcp:manage` `SHARED`, `connections:view`+`connections:manage`, `runs:view`, `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `operator` | mantiene sano el sistema en marcha | `view`/`run` `ALL`, sin edit | `view` `SHARED` | `approvals:decide`, `connections:view`, `runs:view`, `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `member` | el usuario de cada día | `view`/`run` `SHARED`, `edit` `OWN` | `view` `SHARED`, `edit` `OWN` | `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `viewer` | lee | `view` `SHARED` | ninguno | `members:view` |

La distinción entre `builder` y `admin` es la interesante: un builder ve la
organización entera para poder aprender de ella, pero edita solo lo suyo o lo que
se compartió con él - así que un builder no puede reescribir el agent de otro.

Los seis roles integrados no los edita el usuario, y nada los siembra. Un rol
integrado es una cadena en la fila de membresía, y lo que significa es
`ROLE_PERMS` en el código - así que cambiar un rol es una edición ahí y no una
migración, que es justo el sentido de componer los roles a partir de permisos. Una
organización añade los suyos como [roles personalizados](#custom-roles).

Lo que mantiene fuera a un nombre de rol inventado es un validador en los esquemas
de miembro y de invitación, y si alguno llegara a colarse, un rol desconocido se
resuelve a ningún permiso en lugar de a los de otro.

### Quién puede repartir qué rol { #who-may-hand-out-which-role }

Tener `roles:manage` dice que un miembro puede cambiar roles; no dice _cuáles_.
`assignable_roles` responde eso a partir del catálogo: un rol puede asignar otro
cuya autoridad excede estrictamente - cada permiso que tiene el rol ofrecido,
sostenido al menos igual de ampliamente por quien asigna, más algo que quien
asigna tiene y el otro no. Dos consecuencias, y las dos son el objetivo:

- **Nadie asigna `owner`**, porque ningún rol lo supera. La propiedad se mueve
  por `POST /orgs/{id}/transfer-ownership`, que degrada al owner saliente en el
  mismo movimiento; un cambio de rol que solo promoviera dejaría dos owners y una
  entrada de auditoría que diría `member.role_changed` (#672). La transferencia
  requiere un [inicio de sesión reciente](api.md#confirming-its-you), como
  eliminar la organización e invitar a personas, y se audita como
  `organization.ownership_transferred`.
- **Nadie asigna su propio nivel.** Un Admin puede hacer un Builder o un Viewer,
  nunca un segundo Admin - promover a un igual a tu propio nivel es una decisión
  de propiedad.

Derivado del catálogo y no de un nombre de rol, así que un rol personalizado
queda acotado por lo que realmente tiene. El techo al que esto sustituyó
comparaba contra el literal `"admin"` y no podía ver uno personalizado en
absoluto - tanto en los caminos de invitación como en `change_role`, que es lo
que cerró #696.

!!! warning "La organización de una página es la que hay en su URL"

    `X-Organization-Id` viaja en cada petición desde la selección *activa*, así
    que una página que actúa sobre la organización de su ruta mientras lee los
    permisos de la activa decide sobre los miembros de Acme según el rol de quien
    llama en Globex.

La lista de organizaciones abre `/orgs/{id}/members` sin cambiar de
organización, así que esa página tenía dos nociones de "qué tenant".

Ahora son una. El `ActiveOrgGuard` del dashboard adopta la organización que
nombra una ruta, antes de que la página pregunte nada, así que lo que quien llama
puede hacer allí es lo que puede hacer _allí_ (#1032).

**Una invitación es un enlace, y quien la envía siempre se queda con una copia.**

El diálogo de invitación muestra el enlace una vez, después de enviarlo, con un
botón de copiar — y dice si el correo que lo lleva llegó a salir. Son dos hechos
y no uno: un despliegue sin `SMTP_*` configurado no envía correo a nadie, que es
todo despliegue en su primer día, y el diálogo decía "invitation sent"
igualmente.

El enlace se muestra una vez porque es una credencial al portador: nada lo
cachea, ningún listado lo lleva, y ninguna petición posterior lo devuelve.
Cerrar el diálogo es por tanto el momento en que desaparece — la invitación sigue
pendiente y se puede revocar, pero un enlace nuevo significa una invitación
nueva.

**La consola calcula esa misma relación en vez de que se la digan.**

Cada selector de rol — los dos diálogos de invitación y los detalles del miembro —
ofrece lo que responde `assignableRoles` en
`frontend/src/lib/assignable-roles.ts`, sobre el catálogo de roles que
`GET /roles/catalog` ya devuelve con los permisos de cada rol.

Es aritmética en el cliente por la misma razón que lo es en el servidor: un
selector que llevaba una _lista_ ofrecía todos los roles menos `owner` a
quienquiera que preguntara, así que a un Admin se le ofrecía Admin y se le
rechazaba después de teclear la dirección de correo (#1028).

Los detalles del miembro permiten editar su rol cuando el servidor autoriza el cambio y el catálogo incluye un rol que el solicitante puede asignar. Cambiar un rol asignado por el directorio o Discord requiere confirmar que la pertenencia pasará a gestionarse manualmente.

En **Miembros**, abre los detalles de otro miembro y elige **Acciones de la cuenta**
→ **Transferir propiedad**. Comprueba el nombre y el correo antes de confirmar.
Pasarás a ser Admin. Solo el nuevo Owner puede devolverte la propiedad.

Solo el Owner en persona puede transferir una organización que no sea personal.
`POST /orgs/{id}/transfer-ownership` requiere un inicio de sesión reciente.
Si la cuenta de destino está desactivada o ha alcanzado el límite de organizaciones
de la instalación, verás el motivo y ambos roles se mantienen.

### Roles personalizados { #custom-roles }

Una organización puede definir sus propios roles en la página **Roles**: un
nombre, una descripción y cualquiera de los permisos de arriba con cualquier
alcance. Una membresía con uno de ellos lleva el rol `custom` y el id del rol, y lo
que el rol significa se lee junto con la membresía en cada petición.

El editor envía solo los campos modificados y la versión que abriste. Si otro administrador ha cambiado el rol, el servidor devuelve HTTP 409 y el borrador sigue abierto. Revisa el rol actual antes de volver a aplicar los cambios. Los clientes de la API pueden enviar `version` del catálogo en el campo `expected_version` de la solicitud PATCH. Las consolas abiertas actualizan los permisos y el número de personas cuando cambian los roles o los miembros.

En la matriz y en el editor puedes buscar por nombre o por ID de permiso.
Selecciona **Granted only** en el editor para ver los permisos que concede el
rol y el alcance de cada uno.

- **Solo Owner y Admin los definen y los asignan.** Crear, cambiar, borrar y
  asignar un rol personalizado requiere `roles:manage`, y un rol personalizado
  nunca puede tener `roles:manage`, `members:manage` ni `org:delete`, así que la
  gestión de roles y personas sigue con Owner y Admin.
- **Nunca más que quien lo define.** El rol, antes y después de un cambio, debe ser
  uno que quien edita [supere estrictamente](#who-may-hand-out-which-role). Un
  Admin define roles por debajo de Admin; nadie define su propio nivel.
- **En persona.** Los roles los define, y los roles personalizados los asigna, una
  persona con sesión iniciada en su propio nombre - no con una clave de API, un
  cliente MCP ni bajo suplantación.
- **Un cambio alcanza a todos los que lo tienen.** Editar un rol cambia el acceso
  de cada titular desde su siguiente petición, y también el de sus claves de API,
  dentro de los permisos que cada clave enumera. Antes de guardar, la consola
  muestra cuántas personas tienen el rol y qué ganan o pierden. Cada cambio se
  audita con los permisos del rol antes y después.
- **Solo se borra si no se usa.** Un rol que alguien tiene, que ofrece una
  invitación pendiente, que asigna un mapeo de directorio o de Discord, o que
  reciben las cuentas nuevas no se puede borrar; la base de datos también lo
  rechaza.

La autoridad para gestionar roles se lee de la propia membresía de quien lo pide.
El bypass de administrador de la aplicación, que vale para todo el despliegue, no
alcanza la gestión de roles en una organización donde su rol no lo permite.

Los clientes no pueden inventar permisos; un rol personalizado solo recombina el
catálogo.

## Capa 3: visibilidad y concesiones { #layer-3-visibility-and-grants }

Todo recurso compartible lleva un `owner_user_id` y una `visibility` (`private` |
`team` | `org`). Encima de eso, `resource_grants` guarda una fila por cada cosa
compartida: un recurso, una persona o un [grupo](directory.md#groups), un nivel.
Una fila así es una **concesión**
(_grant_).

**Un agent nuevo es `org` salvo que su autora diga otra cosa**, y el diálogo que
lo crea lo pregunta. Un agent es algo que una empresa construye, así que la
empresa tiene que poder encontrarlo; `private` es la excepción, para ese que
alguien todavía está pensando. Antes era la regla, de modo que cada agent nacía
invisible y se compartía a mano — y a la segunda persona que lo buscaba se le
decía que no existía. Un borrador no puede ejecutarse igualmente y ninguna
exposición lo alcanza, así que esto decide quién lo ve, no lo que hace.

Los niveles ordenados siguientes se aplican a recursos distintos de los agents; consulta [Perfiles de agents y configuración](#agent-profiles-and-configuration).

| Nivel | Permite |
| --- | --- |
| `read` | ver la configuración |
| `use` | además ejecutarlo o adjuntarlo |
| `edit` | además cambiarlo |
| `edit_data` | además cambiar qué datos muestra la página - [solo páginas](#a-page-that-reads-data) |

En la consola es un solo diálogo, como se comparte un documento: el botón
**Share** de un agent, un skill, una base de conocimiento o un archivo de contexto

- en cualquier momento después de crearlo, no solo al crearlo - añade una persona
  o un grupo con un nivel, lista quién tiene
  acceso con el propietario primero y fija el **acceso general** - _Only people with
  access_ es `private`, _Everyone in the organization_ es `org`.

Una concesión a un grupo alcanza a quien esté en el grupo en el momento en que se
comprueba el acceso, así que entrar en el grupo es ganar el acceso y salir de él
es perderlo. En recursos distintos de los agents, una persona con varias concesiones sobre una fila - la suya propia y
las de sus grupos - obtiene la más alta de ellas. La base de datos guarda cada
concesión para exactamente un sujeto, una persona o un grupo, y un grupo de otra
organización no alcanza a nadie aquí aunque una fila lo nombrara.

La tabla es deliberadamente genérica - `resource_type` + `resource_id`, sin clave
foránea al objetivo - porque los agents, las colecciones, los skills, los
archivos de contexto, las [tablas](virtual-tables.md), los workflows y las claves guardadas comparten todos las mismas reglas. La
contrapartida es que la base de datos no puede borrar en cascada una concesión
cuando su objetivo desaparece, así que los servicios borran las concesiones junto
al recurso.

### Cambiar el propietario { #changing-the-owner }

Un agent, un workflow, una base de conocimiento de la organización, un skill o un
dataset se pueden pasar a otro miembro con **Transferir** en la fila del
propietario del diálogo de compartir. Una rutina y una suite de evaluación se
pasan desde su propia fila. El cambio es inmediato; nadie tiene que aceptarlo.

| | |
| --- | --- |
| Quién puede | su propietario, o quien tenga el permiso de edición de ese tipo con alcance `ALL` (un Owner o Admin). Nunca mediante una concesión y nunca durante una suplantación |
| Quién puede recibirlo | un miembro activo de la misma organización cuyo rol pueda editar ese tipo. Una rutina necesita además a alguien que pueda ejecutar su agent; una suite de evaluación, a alguien que pueda editar y ejecutar el agent, ejecutar su dataset y ver ejecuciones |
| Qué conserva el propietario anterior | una concesión `edit`, salvo que quien hizo el cambio la desactivara. Las rutinas y las suites de evaluación no tienen concesiones: el propietario anterior conserva solo el acceso al agent que ya tenía |
| Qué nunca se mueve | las credenciales. Las conexiones que usa el elemento se quedan con quien las guardó |

Una rutina que actuaba como su creador (**Ejecutar como yo**) deja de hacerlo,
pierde el equipo y el chat del creador y queda en pausa hasta que el nuevo
propietario revise a qué puede acceder. Lo mismo ocurre con cualquier otra rutina: su revisión era el consentimiento del creador anterior, y el nuevo propietario da el suyo. Una suite de evaluación conserva su programación
y se ejecuta como el nuevo propietario.

Se avisa a ambos propietarios, salvo a quien hizo el cambio. El registro de
auditoría guarda `resource.owner_changed`. La API es `PUT /{kind}/{id}/owner` para
los cinco tipos compartibles, y `PUT /agents/{agent_id}/triggers/{id}/owner` y
`PUT /agents/{agent_id}/eval-suites/{id}/owner` en la consola. Las bases de
conocimiento personales, las claves, los servidores MCP y las claves de API nunca
cambian de propietario, y una página tiene su propio
[cambio de propietario](#a-page-that-reads-data).

## Cómo se combinan las capas { #how-the-layers-combine }

Una fórmula, en `app/services/access.py`:

```
effective access to one row = max(role scope, grant on that row)
```

"Grant on that row" es la mejor entre la concesión propia de la persona y las
concesiones a los grupos en los que está.

!!! danger "Una concesión amplía lo que permite un rol; nunca lo estrecha"

    Compartir un agent con un Viewer funciona sin promoverlo, y la vista de toda
    la organización de un Builder no se la quita la ausencia de una concesión.

`resolve_access`, en orden:

```mermaid
flowchart TD
    S{"a subject in the context?"} -->|no| R1([refused])
    S -->|yes| T{"same organization<br/>as the row?"}
    T -->|no| R2([refused])
    T -->|yes| Sc{"does the role's scope<br/>reach this row?"}
    Sc -->|yes| Y([allowed — no query])
    Sc -->|no| G{"a grant on the row,<br/>at or above the level<br/>the permission needs?"}
    G -->|yes| Y2([allowed])
    G -->|no| R3([refused])
```

El tenant se comprueba antes que nada, y un contexto sin sujeto se rechaza diga
lo que diga su rol.

### Trabajo que corre después de la petición { #work-that-runs-after-the-request }

Una comprobación de lagunas de conocimiento se admite como sesión iniciada y
luego se ejecuta como un trabajo del mismo miembro. `AuthorizationService`
decide ambas preguntas a partir de hechos construidos por `PrincipalService`
(`request_facts` / `direct_job_facts`). El indicador app-admin de la cuenta se
registra en ambos casos; solo una credencial viva de la petición puede
convertirlo en bypass. Por eso la petición comprueba la autoridad del trabajo
antes de encolarlo, y cada lote del worker vuelve a preguntar con la membresía
actual.

### Una superficie sin nadie delante { #a-surface-with-nobody-in-front-of-it }

`PrincipalService.for_public_surface` (`app/services/authz/`) responde una pregunta distinta: **¿qué rol
toma un turno cuando no se puede nombrar a la persona?** Un widget en el sitio de
alguien, una página alojada detrás de un enlace, un agent atado a un canal de
Slack — quien visita es anónimo, o una cuenta de chat sin usuario de la
plataforma detrás, y un run sigue necesitando un sujeto, porque el rol es lo que
resuelve a qué puede llegar el agent.

La respuesta es **quien publicó la superficie**, y el respaldo es la parte que
conviene conocer: `viewer` cuando esa persona ya no es miembro, `viewer` cuando
su cuenta ha sido desactivada, y `viewer` cuando no se registró publicador
alguno. Una salida no debe _ampliar_ en silencio a lo que llega una superficie
pública, y un widget en el sitio de un cliente sobrevive a la persona que lo
pegó.

La desactivación cuenta porque la fila de membresía la sobrevive. Estar
desactivado se rechaza en cada camino por el que una persona inicia sesión, así
que un rol leído solo de la membresía dejaba el widget, la página alojada y el
binding de canal de un Owner desactivado respondiendo con toda su autoridad — una
cuenta que no puede iniciar sesión, gastando aún el budget de la organización. Es
una única lectura unida (`member_repo.get_active`) en vez de dos, porque se
responde en cada turno que toma una superficie pública.

Un bot de WhatsApp con su [línea pública](channels.md#whatsapp-public-line) activada
es la excepción a «un run necesita el rol de un miembro». Un desconocido allí se
ejecuta **como el agente**: el run no tiene ningún rol, y lo que alcanza son los
permisos que lleva la especificación publicada del agente, nada de lo que tiene un
miembro. El respaldo del publicador sigue registrado en el run, y el run queda
marcado como que actúa como el agente, así que se distingue después.

Quién **preguntó** se lleva aparte — `channel_identity_id`, la cuenta de chat que
habló. Fundir las dos haría que un run de canal reclamara la autoridad de quien
envía, que es exactamente lo que no tiene alguien sin vincular.

Una función y no una por superficie, desde #640: estaba escrita dos veces, contra
`agent_embeds.owner_user_id` y contra `agent_exposures.created_by_user_id`, y dos
copias de una decisión de autorización son una decisión que se arregla una sola
vez.

### Listados { #listings }

`visible_resource_ids` responde la misma pregunta para una lista, y tiene una
trampa que conviene conocer: devuelve `None` cuando el rol ya alcanza todo ("no
hace falta filtrar") y una **lista vacía** para un contexto sin sujeto. Son
opuestos, así que confundirlos ampliaría un listado a toda la organización
justo en el momento en que debería estrecharse a nada.

`accessible_ids` es la contraparte por lotes de `resolve_access`: dada una
página de filas ya cargadas, devuelve el subconjunto sobre el que quien llama
puede ejercer un permiso. Aplica la misma regla `max(role scope, grant)` por
fila, pero lee todas las concesiones en una consulta en vez de una por fila, y
ninguna cuando el rol alcanza todo.

`accessible_ids` es lo que rellena las banderas de capacidad
de un listado - `AgentRead.can_run`, el suelo para ofrecer "new trigger" en una
tarjeta, `AgentRead.can_edit`, con el que la consola ofrece la edición en la
página del agent, probar un borrador o detener un eval run, y
`AgentRead.can_publish`, para publicar - así que un Viewer con concesión de run
ve el control ahí y en ningún otro sitio.

Un contexto sin sujeto, y una entrada vacía, se resuelven al conjunto vacío
antes de consultar.

Las listas de contextos, skills y secretos incluyen `can_edit` por recurso.
La consola usa ese acceso efectivo para editar, borrar, compartir y rotar claves.
Un Viewer con concesión de edición obtiene los controles; un Builder con solo
lectura sobre un recurso privado ajeno no. Crear recursos sigue dependiendo del
permiso del rol. El servidor vuelve a comprobar cada escritura.

Sin `members:view`, la bóveda sigue mostrando las claves accesibles.
Los identificadores y correos del propietario y del creador, así como el
avatar del creador, tienen el valor `null`. La misma regla se aplica a
las claves de API con permisos limitados.

El historial de versiones, las excepciones de promoción, los conjuntos
de evaluación, los espacios de trabajo y las listas de acceso solo muestran
los correos de los miembros con `members:view`. Sin ese permiso, el historial
conserva los motivos de las promociones y la confirmación de uso compartido
muestra los identificadores de las cuentas de los destinatarios. Las solicitudes
omiten los nombres de los solicitantes y los correos de los destinatarios.

Los listados de agents, skills y kb aceptan además `?shared_with_me=true`: solo
las filas compartidas deliberadamente con quien llama - visibles para la
organización o concedidas de forma explícita, y nunca las suyas propias. El
estrechamiento se aplica sea cual sea el scope del rol, lo que necesita un
cuidado: un rol que alcanza todo nunca busca sus concesiones para un listado
normal, así que el filtro las trae de todas formas - sin eso, el "compartido
conmigo" de un Builder degeneraría en "toda la organización menos lo mío". Para
kb excluye además las filas personales (las de quien llama, por construcción) y
las de ámbito de aplicación (las del despliegue - nunca compartidas _con_ nadie).

### Runs de workflows { #workflow-runs }

Un run no tiene visibilidad propia: hereda la de su workflow. Iniciar uno exige
`workflows:run` sobre el workflow, y un run `test` del borrador sin publicar
exige además `workflows:edit`. Leer un run y sus eventos exige
`workflows:view`, y la lista sin filtro muestra los runs de los workflows que el
llamante puede ver - los suyos, los visibles para la organización y los
compartidos con él. Un run que el llamante no puede ver responde exactamente
igual que un run que no existe.

**Cancelar es más estricto que iniciar.** Quien inició un run puede cancelarlo
mientras siga pudiendo ejecutar el workflow, y cualquiera que pueda editar el
workflow puede cancelar cualquiera de sus runs. Un Member que puede ejecutar un
workflow visible para la organización detiene sus propios runs, no los de un
compañero; ver el run sin ninguno de los dos derechos se rechaza con `403`.
Reintentar un run cancelado requiere el mismo derecho, así que un run que alguien
detuvo no lo vuelve a iniciar un miembro que no podía detenerlo.

**Un run actúa en nombre de quien lo inició, y eso se comprueba de nuevo en cada
nodo.** Un nodo puede despacharse días después de que empezara el run, así que
cada despacho exige que la cuenta siga activa, siga siendo miembro de la
organización - también un app admin, como en cada solicitud - y siga teniendo
`workflows:run` sobre el workflow, y además `workflows:edit` en un run `test`.
Si algo de eso
ha cambiado, el run falla con `PRINCIPAL_REVOKED` antes de que se ejecute el
handler del nodo. Un run necesita a una persona en cuyo nombre actuar, así que
un contexto sin sujeto no puede iniciarlo.

## Una página que lee datos { #a-page-that-reads-data }

Una [página publicada vinculada a datos de tabla](artifacts.md#live-data) es el único sitio
donde una persona lee una tabla **con la autoridad de otra**. A cada lector se le sirven los
registros de la página mediante sus page queries, leídos con el acceso del **propietario** de
la página, sea cual sea su propio rol o sus concesiones sobre la tabla. Así, las capas de arriba
deciden quién puede abrir la página, y un conjunto más de reglas decide quién puede ampliar eso.

**El acceso del propietario respalda cada carga.** El propietario de la página debe ser un
miembro activo y tener `read` sobre cada tabla que alcanzan las queries, en cada servicio; si
no, los datos quedan `unavailable` (`creator_gone`, `creator_lost_access`). A quien publica
también se le exige leer cada tabla, al publicar, para que nadie vincule lo que no puede leer.

**El consentimiento lo comparte.** El acuerdo del propietario para compartir los datos de una
versión es por versión, se da como él mismo (no bajo suplantación, no con una clave de API, nunca
mediante una herramienta de agent) y se guarda con la membresía del propietario. Un Owner o
Admin - `artifacts:edit` con alcance `ALL` - puede confirmar por el propietario, con auditoría
como tal. Una concesión para editar la página no basta. Cualquier editor puede retirarlo, ya que
retirar solo estrecha; además baja a `edit` cada concesión `edit_data` de la página.

**`edit_data`** es una concesión independiente para Apps. El menú ofrece View,
Comment y Edit. Las concesiones de datos existentes permiten cambiar consultas al
volver a publicar. La API exige confirmación del propietario, un Owner o un Admin.
Quien pueda editar puede reducir la concesión. Comprueba `grant_level`. El rol por sí
solo no otorga ese permiso.

**La propiedad se cambia, nunca se reclama.** El propietario, o un Owner o Admin en cualquier
página, la entrega a un miembro activo como ellos mismos; una concesión para editar no lo
permite. El cambio anula todos los consentimientos, baja las concesiones `edit_data` a `edit`
y desactiva el consentimiento automático. Tomar una página sin propietario haciéndola privada es
el mismo acto y la misma regla.

**Ampliar está vigilado.** Delante de las rutas genéricas de compartir hay una guarda para las
páginas que leen datos: una visibilidad más amplia, una concesión nueva o un nivel más alto es
decisión del propietario, o de un Owner o Admin por él, una vez confirmados los datos. Cualquier
otro con `edit` recibe una [solicitud](artifacts.md#share-requests) en lugar de una negativa.
Estrechar está abierto a todo editor, y una página que no lee datos conserva las reglas
genéricas. Los admins actúan directamente en lugar de presentar una solicitud. Los tres permisos
que usa una página son `artifacts:view`, `artifacts:edit` y, para las tablas, `tables:view`;
Owner, Admin, Builder y Operator tienen el primero y el último con alcance `ALL`, por lo que
forman parte de la audiencia de toda página.

## Dónde van las puertas { #where-the-gates-go }

!!! danger "`require(...)` va en las rutas de colección, no en las de un recurso"

    Listar, crear y leer un catálogo llevan una puerta de rol. Cualquier cosa que
    actúe sobre *un* agent, skill o colección no debe llevarla.

    Una puerta de rol no puede ver las concesiones sobre una fila, así que
    rechazaría a un Viewer con una concesión explícita de `edit` antes de que
    `resolve_access` llegara a ampliar su acceso - lo que contradice "una
    concesión amplía lo que permite un rol". Las rutas por recurso le entregan la
    decisión a un servicio que llama a `resolve_access`.

    `tests/api/test_platform_routes.py` impone las dos mitades.

Hay una tercera colocación, para una ruta cuyo **parámetro** decide la pregunta.

`GET /stats/usage` y `GET /ratings/summary` sirven a dos preguntadores detrás de
una misma ruta. `scope=org` lee las filas de todo el mundo y exige `runs:view`;
`scope=own` lee solo las de quien llama y no exige nada más allá de una membresía
con sesión iniciada.

Un `require(runs:view)` a nivel de ruta rechazaría el `scope=own` de un miembro
antes de que el parámetro se llegara a leer. Así que la ruta no lleva puerta y la
decisión la toma `StatsService` — el mismo principio que en las rutas por
recurso, que decide la capa capaz de ver el dato decisivo, donde el dato es el
parámetro de scope en lugar de una concesión sobre una fila.

El barrido de rutas reconoce un servicio así igual que reconoce los que saben de
concesiones, y
`tests/api/test_platform_routes.py::TestStatsScopeIsDecidedInTheService` prueba
los rechazos.

!!! warning "`?group_by=user` responde con nombres, correos y lo que costaron los runs de cada persona"

    Es la misma regla de scope y ningún permiso adicional: `runs:view` es lo que
    lo revela, lo que significa que **builder y operator lo ven** igual que owner
    y admin.

    Eso es una decisión deliberada y no un descuido. La tarjeta del dashboard que
    lleva estas filas lo dice en su propia copia, porque un permiso más amplio de
    lo que esperan sus sujetos solo es defendible si ellos pueden enterarse. Una
    respuesta más estrecha sería un permiso propio, no una ruta más callada.

### Un agent de sistema es un ajuste de la organización { #system-agents }

Un [agent de sistema](concepts.md#system-agents) - un juez, un generador de
casos, un redactor o clasificador de lagunas, el asistente de mejora - califica,
redacta o propone para todos los que usan lo que sirve. Por eso cambiarlo
requiere `org:settings` además de `agents:edit` o `agents:publish` sobre la
fila: su borrador, una importación YAML, una publicación, una restauración,
archivarlo o borrarlo, sus entornos. De lo contrario un Builder llegaría a los
sembrados a través de su visibilidad en toda la organización. Leer, ejecutar y
crear uno mantienen sus permisos habituales; un juez que un Builder crea para un
dataset se publica enseguida, y los cambios posteriores requieren un
administrador.

La comprobación está en `AgentRegistryService.get`, así que cada camino de
escritura la cumple, y `can_edit`/`can_publish` valen false para quien no la
tiene.

## La delegación no es una frontera de privilegio { #delegation-is-not-a-privilege-boundary }

Un agent puede [delegar en otro agent](concepts.md#delegate-vs-inline-specialist),
y el modelo de autorización para eso es el que ya siguen las colecciones y las
conexiones MCP: **la referencia se comprueba una vez, cuando se publica el padre,
y el delegado se ejecuta a partir de ahí para todo el que pueda ejecutar al
padre.**

En concreto, publicar un agent que nombra a un delegado exige que quien publica
tenga `AGENTS_RUN` sobre la fila de ese delegado - a través de `resolve_access`,
así que una concesión explícita cuenta y un Viewer con quien se compartió un
agent puede fijarlo. En tiempo de ejecución no se vuelve a comprobar nada: la
delegación actúa como el mismo usuario, en la misma organización, sobre las
capabilities publicadas del propio delegado.

Eso es deliberado, y la alternativa es peor. Volver a comprobar por cada quien
llama haría que un agent publicado funcionara para un colega y no para otro,
sobre la misma versión, con la diferencia visible en ninguna parte - y
significaría que la respuesta de un agent de soporte dependiera de a cuáles de
sus delegados le hubieran dado acceso _a quien pregunta_. Prestar un delegado es
prestar lo que tienes, exactamente igual que atar una colección.

!!! note "Un rechazo dice 'Agent not found'"

    Una fila que no existe, la fila de otra organización y una fila que este
    publicador no puede ejecutar se informan de forma idéntica y a propósito. Un
    rechazo que las distinguiera dibujaría el mapa de los agents privados de la
    organización a razón de una conjetura por vez.

    Se comprueba que la *versión* fijada pertenezca al agent nombrado, no
    meramente que exista: un id de versión de otro agent es una lectura entre
    tenants con un UUID de aspecto válido.

Un especialista inline recibe las mismas comprobaciones que los bindings del
propio padre - scopes de capability, propiedad del secreto, acceso a la
colección, [acceso al skill](skills.md#access), y su perfil de modelo si nombra
uno - cada una informada con el nombre del especialista para que un formulario
del Builder pueda apuntar al campo correcto. Un especialista es el sitio tentador
para colar una colección que nadie compartió, precisamente porque nadie piensa en
él como un agent.

El interruptor de todo el despliegue va aparte, y es un scope de capability en
lugar de un permiso: `agents:delegate`. Responde a "¿pueden los agents llamar a
agents en este despliegue, siquiera?", que es algo que ninguna comprobación por
fila puede responder. Mira [Scopes](reference/capabilities.md#scopes).

## Contextos sin sujeto { #contexts-with-no-subject }

`AuthContext.user_id` es opcional, y eso es una afirmación y no una comodidad.
Todo run de esta plataforma tiene un sujeto: los budgets, las concesiones, el
rastro de auditoría y la puerta de aprobación se indexan todos por uno.

- `AuthContext.anonymous()` es el único constructor de un contexto así, con lo
  que "de dónde puede salir un contexto sin sujeto" es un `grep` y no una
  auditoría.
- Su rol es la cadena `"anonymous"`, deliberadamente no un miembro de
  `OrgRoleName` y no una clave de `ROLE_PERMS`, así que nunca puede recoger
  permisos de una edición posterior en ninguno de los dos.
- `.permissions` devuelve `{}` cuando no hay sujeto - comprobado sobre el sujeto
  y no sobre la cadena del rol, porque un contexto sin sujeto construido con
  `"owner"` alcanzaría si no todas las filas de la organización.
- `.subject_id` lanza `AuthorizationError` en vez de devolver `None`: un camino
  autenticado que ha llegado hasta aquí tiene una persona, y dejar viajar la
  ausencia escribe una entrada que no nombra a nadie - indistinguible de las dos
  escrituras que legítimamente lo hacen, y para entonces la petición ya ha
  ocurrido a medias. Quien llama sin sesión alguna lee `.user_id` y lo dice.

Las superficies abiertas a personas que este despliegue no puede nombrar no usan
ese constructor. Una página alojada, un widget y un canal ejecutan cada uno el
turno como quien lo _publicó_ - el dueño del embed, o el binding que puso el
agent en el bot - cayendo a `viewer` cuando esa persona ha dejado la organización
o su cuenta ha sido desactivada, para que ninguna de las dos cosas pueda ampliar
en silencio a lo que llega una superficie pública. El sujeto es por tanto uno
real, y no es la persona que tecleó el mensaje.

Quien envía por un canal y _sí_ ha vinculado una cuenta de miembro se ejecuta
como ese miembro — y la misma lectura unida decide si sigue siéndolo. La
desactivación deja en su sitio tanto la fila de membresía como el vínculo de la
cuenta de chat, así que un rol leído solo de la membresía mantenía a un Owner ya
desvinculado ejecutando turnos desde Slack como Owner. A quien envía estando
desactivado o habiéndose ido se le trata como no vinculado: se rechaza en un
mensaje directo, y en una sala se ejecuta bajo el binding.

`AuthContext.channel_identity_id` es quién lo tecleó, cuando eso es una cuenta de
chat y no un miembro. No lleva autoridad alguna - ningún permiso lo lee - y
existe para que un turno de canal sea atribuible: se estampa en `agent_runs`, y
vincular esa cuenta de chat más tarde atribuye esos runs a una persona sin
reescribir como qué se ejecutaron. Mira
[Canales](channels.md#what-every-channel-shares).

Lo que un run así puede hacer viene de la **exposición** que lo admitió, creada
por alguien que sí tenía un rol.

Un run que actúa como su agente es el único caso en que no se lee el rol de ningún
miembro:

- Solo tiene los permisos publicados del agente y las conexiones de organización vinculadas explícitamente. No usa cuentas personales ni el servidor MCP de la plataforma, incluidas sus operaciones de tablas. Quien decide una aprobación debe seguir siendo miembro activo.
- Vincular un agente a un bot de línea pública exige `channels:manage` o una
  solicitud que aprueba quien lo tiene. Un Builder que publica una versión más
  amplia de un agente ya vinculado a una línea pública no necesita
  `channels:manage`; la publicación se rechaza igualmente si dejaría la línea sin
  límite de gasto.

## Lo que lee el frontend { #what-the-frontend-reads }

| Endpoint | Responde |
| --- | --- |
| `GET /me/permissions` | el rol de quien llama, `is_app_admin`, cada permiso con su scope y, para la credencial de ejecución de un agent, `run_agent_id` |
| `GET /roles/catalog` | el catálogo entero y lo que agrupa cada rol |

Los dos son **una comodidad para la UI y nada más**. El servidor vuelve a
comprobar cada permiso en el endpoint que realiza la acción, así que un cliente
que ignore estas APIs no gana nada.

## Resumen { #recap }

- **Tres capas, independientes.** Una bandera de superadmin del despliegue, un
  rol de organización, y una concesión sobre una fila. Ninguna implica otra.
- Un rol integrado es una **cadena en una fila de membresía**, y lo que significa
  es `ROLE_PERMS` en el código. Un **rol personalizado** es una fila que define la
  organización, leída junto con la membresía en cada petición.
- El acceso efectivo a una fila es `max(role scope, grant)`. **Una concesión
  amplía; nunca estrecha.**
- `require(...)` va en las rutas de **colección**. Cualquier cosa que actúe sobre
  una fila le entrega la decisión a un servicio que llama a `resolve_access`.
- Una página que lee datos de tabla se lee con el acceso de su **propietario** y solo se
  comparte con el consentimiento del propietario; ampliarla es cosa del propietario, y
  cualquier otro presenta una solicitud.
- Una superficie sin nadie delante se ejecuta como **quien la publicó**, cayendo
  a `viewer` cuando esa persona se fue o fue desactivada.

## Referencia { #reference }

[Catálogo de permisos (`Perm`, `Scope`, `AuthContext`)](reference/permissions.md)

La administración de la instalación mediante MCP requiere el indicador vigente de administrador de aplicación y el alcance OAuth `deployment:admin` aprobado por separado. No es un `Perm`, permiso de rol ni configuración predefinida. Administrar una organización no permite concederlo. Solo lo recibe un cliente externo autorizado explícitamente; los agentes internos, rutinas y claves API ordinarias nunca lo heredan. Las conexiones existentes requieren nueva autorización. Consulta [administración mediante MCP](mcp.es.md#administration-through-mcp).

## Perfiles de agents y configuración { #agent-profiles-and-configuration }

`agents:view` permite descubrir un agent y sus metadatos públicos de chat. No permite leer instrucciones, borradores de spec, enlaces de herramientas, exportaciones ni historial de versiones. `GET /agents/{id}/card` devuelve nombre, descripción, avatar, mensajes iniciales publicados y permisos del solicitante. La consola monta el Builder solo cuando se permite leer la configuración; los demás lectores ven el perfil público y, si tienen permiso, la acción para abrir el chat.

En las listas de canales y widgets (`GET /agents/{id}/exposures` y `GET /agents/{id}/embeds`), quienes solo pueden consultar el perfil público ven únicamente la plataforma del canal o el tipo de widget y si cada publicación está activa. Las identidades de los bots, los prompts, las herramientas, los ajustes de observación, las claves de los widgets y el contexto requieren acceso a la configuración. Solo quienes tienen ese acceso pueden consultar las publicaciones de agentes archivados.

`agents:configuration` permite leer configuración almacenada. Propietarios, administradores y builders tienen `ALL`; los demás roles incorporados tienen `OWN`. La concesión `use_only`, exclusiva de agents, permite descubrimiento y chat sin configuración. Las concesiones existentes `read` leen configuración, `use` también permite chat y `edit` permite además cambios. Las concesiones directas y de grupo se combinan: `read` junto con `use_only` conserva ambas acciones. El diálogo usa Can use (`use_only`) por defecto para nuevos destinatarios; Can view configuration utiliza `use`. Las concesiones existentes de solo lectura mantienen una etiqueta explícita.

Los servicios vuelven a comprobar la autorización al exportar, leer versiones, consultar el alcance del conocimiento, inspeccionar enlaces y leer detalles de uso compartido. Los agents archivados no aparecen en perfiles públicos, resultados ni filtros salvo que el solicitante pueda leer su configuración. El selector de menciones de un usuario limitado al chat solo muestra identidades públicas de agents y conversaciones accesibles de forma independiente. El listado conserva identificadores públicos de funciones necesarios para las vistas de navegador y escritorio, consentimiento de trabajo local y controles del chat, sin exponer parámetros de los enlaces.

Las concesiones existentes conservan su significado. Cambia `use` a `use_only` si el destinatario solo debe chatear. Las claves API no reciben `agents:configuration` automáticamente; los clientes de configuración necesitan ese alcance dentro de la autoridad actual del emisor y los de descubrimiento usan el endpoint de tarjeta. La migración `0393_agent_use_only_grants.py` añade el nivel sin reescribir filas. El retroceso se rechaza mientras existan concesiones `use_only`: un operador debe sustituirlas o revocarlas explícitamente porque los niveles anteriores no conservan autoridad exclusiva de chat.

Los manifiestos de ejecución conservan los tiempos de las solicitudes, el consumo y los nombres de las herramientas invocadas. Los lectores sin acceso a la configuración no reciben instrucciones del modelo, esquemas de herramientas ni el contexto sin procesar.
