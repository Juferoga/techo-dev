# Puertos

Cada servicio escucha dentro del contenedor en el mismo puerto que publica. Todo se publica en `127.0.0.1`. Dentro de la red de Compose se llaman por el nombre del servicio.

| Servicio | Puerto | Uso |
| --- | --- | --- |
| `caddy` | 8443, 8080 | HTTPS de entrada; 8080 redirige |
| `web` | 4101 | portal |
| `admin` | 4102 | consola de administración |
| `portal-api` | 8101 | HTTP |
| `admin-api` | 8102 | HTTP |
| `contracts` | 8201 | HTTP |
| `payments` | 8202 | HTTP |
| `maintenance` | 8203 | HTTP |
| `bot` | 8301 | HTTP |
| `notifications` | 8302 | HTTP |
| `reminders` | 8401 | servidor local de la función |
| `receipts` | 8402 | servidor local de la función |
| `postgres` | 5432 | base de datos |
| `s3` | 9000 | SeaweedFS con API S3 |
| `queue` | 9324 | ElasticMQ: API SQS; la imagen nativa no trae consola |
| `authelia` | 9091 | identidad |
| `lldap` | 17170, 3890 | consola web y LDAP |
| `grafana` | 3000 | tableros |
| `prometheus` | 9090 | métricas |
| `loki` | 3100 | logs |
| `alloy` | 12345, 1514/udp | consola y recepción de logs por syslog UDP, para que su caída no impida arrancar |
| `mailpit` | 1025, 8025 | SMTP y consola |

## Direcciones del navegador

| URL | Destino |
| --- | --- |
| `https://portal.techo.localhost:8443` | `web`; `/api/*` va a `portal-api` sin el prefijo `/api` |
| `https://admin.techo.localhost:8443` | `admin`; `/api/*` va a `admin-api` sin el prefijo `/api` |
| `https://auth.techo.localhost:8443` | `authelia` |
| `https://files.techo.localhost:8443` | `s3`, para URL prefirmadas |
| `https://grafana.techo.localhost:8443` | `grafana`, con login OIDC contra Authelia |

Con Docker remoto, los puertos quedan en el `127.0.0.1` de ese equipo y se alcanzan con un túnel SSH que conserva los mismos números.
