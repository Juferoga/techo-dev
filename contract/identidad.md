# Identidad

## lldap

- Base DN: `dc=techo,dc=local`.
- Grupos: `admins`, `propietarios`, `inquilinos`, `tecnicos`.
- El identificador de usuario en todo el sistema es el `uid` de lldap.
- Usuarios de juguete creados al arrancar, uno por rol: `admin.demo`, `propietario.demo`, `inquilino.demo`, `tecnico.demo`. Correos bajo `@techo.test`. La contraseña de todos llega en `DEMO_USER_PASSWORD`.

## Authelia

- Portal: un factor, cualquier usuario autenticado.
- Consola de administración: solo el grupo `admins` y con dos factores (TOTP). Los demás reciben 403. El correo de registro del segundo factor llega a Mailpit. `admin-api` vuelve a comprobar el grupo.
- Clientes OIDC: `grafana` (local) y, como referencia para AWS, `alb-portal` (un factor) y `alb-admin` (dos factores y grupo `admins`).
- Secretos y llave RSA del emisor OIDC: los genera el comando `init` de `techo-dev` en archivos ignorados por Git. Nunca se versionan.

## Adaptador de identidad en las APIs

`IDENTITY_PROVIDER` decide de dónde sale la identidad. Las APIs nunca mezclan las dos fuentes.

| Valor | Dónde | Regla |
| --- | --- | --- |
| `gateway-headers` | `APP_ENV` `local` o `dev` | confía en `Remote-*`, que solo pone Caddy; con `staging` o `prod` la API no arranca |
| `alb-oidc` | AWS | ignora cualquier `Remote-*` que llegue; valida la firma ES256 de `x-amzn-oidc-data`, que `signer` sea el ARN de `ALB_ARN` y que no haya vencido; toma el usuario del token firmado, como se explica en la sección de AWS |

Dentro de la red interna, las APIs propagan a los servicios `Remote-User`, `Remote-Email`, `Remote-Name` y `Remote-Groups` ya validados.

## Caddy

Antes de forward auth, borra del cliente `Remote-*` y `X-Api-Key`. Después copia `Remote-User`, `Remote-Email`, `Remote-Name` y `Remote-Groups` de la respuesta de Authelia. `/api/health` y `/api/metrics` también responden 404 desde Caddy. Las rutas `/api/bot/*` responden 404 desde Caddy: el bot llama a `portal-api` por la red interna con `X-Api-Key`.

## AWS (referencia, sin desplegar)

- El ALB usa `authenticate-oidc` contra Authelia, con una regla para el portal (`alb-portal`) y otra para administración (`alb-admin`).
- Las tareas de las APIs solo aceptan tráfico del grupo de seguridad del ALB. `portal-api` acepta además el del bot, y el ALB responde 404 a `/api/bot/*`; esas rutas exigen `X-Api-Key`.
- El ALB pide los alcances `openid profile email groups`, porque por defecto solo pide `openid`.
- Cada API valida, además de la firma, que `signer` sea el ARN del ALB, que `iss` sea el emisor esperado y que `client` sea su propio cliente (`alb-portal` o `alb-admin`): las dos reglas comparten ALB y `signer` no las distingue. `exp` se lee donde la documentación de AWS dice que viene.
- Usuario: el `sub` de Authelia es opaco, así que el `uid` se toma de `preferred_username`. Authelia desaconseja usarlo para identificar cuentas; lo aceptamos como decisión propia porque en este proyecto un `uid` no se renombra ni se reutiliza. Si eso deja de cumplirse, hay que guardar la relación entre `sub` y `uid`.
- Authelia y lldap corren como servicios en ECS; el subdominio de Authelia no lleva acción de autenticación y lldap no se publica.
- CloudFront reenvía `/api/*` y `/oauth2/*` al ALB por 443 con todas las cabeceras, parámetros y cookies, y sin caché.
- El ALB exige que el emisor se resuelva en internet y tenga certificado de una autoridad pública. Authelia declara su proveedor OIDC como beta abierta. Esta integración no se puede probar sin AWS.
