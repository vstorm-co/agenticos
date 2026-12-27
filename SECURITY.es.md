<!-- source_sha: ff7564428a2b -->

# Seguridad

[English](SECURITY.md) · [Polski](SECURITY.pl.md) · [Deutsch](SECURITY.de.md) · **Español** · [Italiano](SECURITY.it.md)

> [!IMPORTANT]
> El texto en inglés es el que manda. Una traducción es una comodidad y, cuando
> los dos no coincidan, informa de la vulnerabilidad contra lo que dice el
> archivo en inglés.

## Informar de una vulnerabilidad

Informe de vulnerabilidades mediante un [aviso de seguridad privado](https://github.com/vstorm-co/agenticos/security/advisories/new). No publique detalles del exploit en issues públicos. Incluya:

- La versión / el commit afectados
- Los pasos para reproducirlo
- Una valoración del impacto (exposición de datos / escalada de privilegios / DoS / …)

Aspiramos a acusar recibo en 48h y a entregar un arreglo en 7 días para los problemas de severidad alta.

---

## Modelo de seguridad

El modelo de amenazas, la declaración de flujo de datos (qué sale del deployment
y hacia quién), qué se cifra y dónde, y la matriz de controles — cada control
mapeado al mecanismo que lo satisface y al test que lo sostiene — viven en una
sola copia en la página
[Seguridad](https://vstorm-co.github.io/agenticos/es/security/) (`docs/security.md`).
Este archivo conserva solo las dos cosas para las que se lee el `SECURITY.md` de
un repositorio: cómo informar de una vulnerabilidad, arriba, y la lista de
endurecimiento para producción, abajo. Dónde viven los datos personales y qué
alcanza un borrado está en [Protección de datos](docs/data-protection.es.md); los
componentes que envían las imágenes y sus licencias, en
[Licencias](docs/licenses.es.md).

## Lista de endurecimiento para producción

- [ ] Rota `SECRET_KEY` y `API_KEY` respecto a los valores generados por defecto.
- [ ] Pon `DEBUG=false` y `ENVIRONMENT=production`.
- [ ] Restringe `CORS_ORIGINS` a tu dominio o dominios.
- [ ] Ajusta `RATE_LIMIT_RUN_PER_MINUTE` / `RATE_LIMIT_EMBED_PER_MINUTE` en `.env`.
- [ ] Revisa el límite de mensajes por visitante del widget y `rate_limit_rpm` de cada bot.
      En la consola, comprueba `RATE_LIMIT_TABLE_WRITES_PER_MINUTE` y ten en cuenta
      los 20 comentarios de registros y las 30 escrituras en memoria por miembro y minuto.
- [ ] Revisa `ROOMS_MAX_PER_MEMBER` y `ROOMS_MAX_PER_ORGANIZATION`. Ambos límites incluyen las salas archivadas.
- [ ] Revisa `ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION` y los límites del chat.
      Cada persona puede abrir ocho conexiones y enviar diez mensajes en salas
      cada diez segundos. La organización dispone de 256 conexiones y 100 mensajes
      cada diez segundos. Los procesos necesitan Redis para compartir los contadores.
- [ ] Revisa los límites de Virtual Tables (`TABLES_MAX_PER_ORGANIZATION`,
      `TABLES_MAX_RECORDS_PER_TABLE`, `TABLES_MAX_RECORD_BYTES`) y la retención de sus
      receipts, outbox e history (`TABLES_RECEIPT_TTL_HOURS`,
      `TABLES_OUTBOX_RETENTION_DAYS`, `TABLES_HISTORY_RETENTION_DAYS`).
- [ ] Detrás de un proxy o de una CDN, pon `RATE_LIMIT_TRUST_FORWARDED_FOR=true`
      **y** asegúrate de que la API no sea además alcanzable directamente — si
      no, todos los visitantes comparten un mismo cubo, o la cabecera se puede
      falsificar. El limitador lee el salto más a la derecha de
      `X-Forwarded-For` (el que añadió tu proxy), así que pon exactamente un
      proxy de confianza delante; con dos, colapsa la cabecera a un solo salto
      en tu borde.
- [ ] Impón HTTPS en la capa del proxy.
- [ ] Ejecuta `pip-audit` / `bun audit` en la CI para las vulnerabilidades de
      las dependencias.
- [ ] Configura copias de seguridad de la base de datos + un calendario de
      pruebas de restauración.

## Limitaciones conocidas

- **MFA:** las contraseñas locales no incluyen un segundo factor integrado. Con SSO OIDC genérico, exija MFA en su proveedor de identidad.
- **SSO:** se admiten discovery OIDC genérico (authorization code con PKCE), Google OAuth, LDAP y Kerberos. No se admiten SAML ni SCIM nativos; consulte [Directory](docs/directory.es.md).
- **Sin redacción automática de PII** en los logs — ten cuidado con lo que registras.
