# Variables de entorno

Los valores de `.env.example` son de juguete. Los secretos reales de Authelia se generan localmente y no se versionan.

## Entorno de desarrollo (`techo-dev`)

| Variable | Para qué | Ejemplo |
| --- | --- | --- |
| `TECHO_DOCKER_CONTEXT` | contexto de Docker; vacío usa el actual | vacío |
| `TECHO_SSH_HOST` | equipo del túnel cuando Docker es remoto; vacío no abre túnel | vacío |
| `DEMO_USER_PASSWORD` | usuarios de juguete | `techo-demo-2026` |
| `DB_OWNER_PASSWORD`, `CONTRACTS_DB_PASSWORD`, `PAYMENTS_DB_PASSWORD`, `MAINTENANCE_DB_PASSWORD`, `BOT_DB_PASSWORD`, `NOTIFICATIONS_DB_PASSWORD`, `GRAFANA_DB_PASSWORD` | usuarios de Postgres | valores de juguete |
| `POSTGRES_PASSWORD`, `LLDAP_ADMIN_PASSWORD` | administración local | valores de juguete |
| `S3_ACCESS_KEY`, `S3_SECRET_KEY` | SeaweedFS | `techo-local`, `techo-local-secret` |
| `API_KEY_BOT` | `X-Api-Key` entre el bot y `portal-api` | valor de juguete |
| `TELEGRAM_TOKEN` | vacío activa el modo falso | vacío |

## Servicios

| Variable | Quién | Valor en Compose |
| --- | --- | --- |
| `PORT` | todos | su puerto |
| `APP_ENV` | todos | `local`, `dev`, `staging` o `prod` |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_SCHEMA`, `DB_USER`, `DB_PASSWORD` | services, bot, notifications | `postgres`, `5432`, `techo`, según `datos.md` |
| `AWS_REGION` | publicadores y consumidores | `us-east-1` |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | solo local | `local`, `local` |
| `EVENT_PUBLISHER` | publicadores | `sqs-routes` o `sns` |
| `EVENT_ROUTES_FILE` | publicadores con `sqs-routes` | ruta dentro de la imagen |
| `SQS_ENDPOINT` | publicadores y consumidores, solo local | `http://queue:9324` |
| `SNS_TOPIC_ARN` | publicadores con `sns` | solo AWS |
| `QUEUE_NOTIFICATIONS_URL`, `QUEUE_RECEIPT_REQUESTS_URL`, `QUEUE_RECEIPT_RESULTS_URL` | según la cola | `http://queue:9324/000000000000/<cola>` |
| `S3_ENDPOINT`, `S3_PUBLIC_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` | contracts, payments, maintenance, receipts | `http://s3:9000`, `https://files.techo.localhost:8443`, `techo-files` |
| `CONTRACTS_URL`, `PAYMENTS_URL`, `MAINTENANCE_URL`, `BOT_URL`, `PORTAL_API_URL` | quien consuma | `http://<servicio>:<puerto>` |
| `LDAP_GRAPHQL_URL`, `LDAP_ADMIN_USER`, `LDAP_ADMIN_PASSWORD` | admin-api, notifications | `http://lldap:17170` |
| `S3_PUBLIC_ENDPOINT` | web, admin | solo el origen, para la política de contenido |
| `SMTP_HOST`, `SMTP_PORT`, `MAIL_FROM` | notifications | `mailpit`, `1025`, `avisos@techo.test` |
| `API_KEY_BOT` | bot, portal-api, notifications | igual en los tres |
| `IDENTITY_PROVIDER` | portal-api, admin-api | `gateway-headers` en local, `alb-oidc` en AWS |
| `ALB_ARN`, `OIDC_ISSUER` | portal-api, admin-api con `alb-oidc` | solo AWS; `OIDC_ISSUER` es el `iss` esperado |
| `TELEGRAM_TOKEN` | bot | vacío activa el modo falso, solo con `APP_ENV` `local` o `dev`; en `staging` y `prod` sin token el bot no arranca |
| `SMTP_USER`, `SMTP_PASSWORD` | notifications | opcionales y juntas; con ellas se exige TLS |
