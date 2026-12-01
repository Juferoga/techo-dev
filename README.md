# techo-dev

Entorno de desarrollo de Techo, una plataforma de arriendos para estudiantes (proyecto académico,
con datos falsos). Levanta con Docker Compose, en el proyecto `techo`, la infraestructura, todos los
servicios de la aplicación y las funciones de recibos (`receipts`) y recordatorios (`reminders`).

> Proyecto académico, no es un canal oficial de la Universidad Distrital. Todos los datos son falsos
> y los pagos son simulados.

## Cómo se corre

Necesitas Docker con Compose 5, `python3` (3.9 o superior), `openssl` y, si Docker es remoto, `ssh`
con acceso por llave. Las imágenes de la aplicación se construyen desde los demás repos, así que este
debe estar en `tools/techo-dev` dentro de `techo`, con los submódulos descargados.

```
bin/techo-stack init
bin/techo-stack up --profile apps --profile apis --profile services --profile integrations --profile tools
bin/techo-stack smoke
```

`init` crea `.env` desde `.env.example` y genera en `.local/` los secretos de Authelia y la llave
OIDC, con permisos 0600. Si ya existían, agrega las variables y los secretos que falten, elimina los
secretos de clientes OIDC que ya no se declaran y conserva el resto. `up` y `smoke` también lo
ejecutan. Para invocarlo como `techo-stack`, enlaza `bin/techo-stack` en tu `PATH`.

| Comando | Qué hace |
| --- | --- |
| `up [servicio...] [--profile X]` | construye de a una imagen y levanta; `--no-build` no construye |
| `build [servicio...] [--profile X]` | solo construye, de a una imagen |
| `down [-v]` | apaga y cierra el túnel; `-v` además borra los volúmenes |
| `status`, `logs [servicio]` | estado y registros |
| `tunnel [open o close o status]` | maneja el túnel SSH |
| `certificate` | extrae el certificado raíz de Caddy y explica cómo confiar en él, sin instalarlo |
| `smoke [--only grupo]` | prueba de integración de punta a punta |
| `demo [load o json]` | carga los datos de demostración (por defecto) o imprime el conjunto sin tocar el stack |

## Perfiles

El núcleo (Postgres, lldap, Authelia, Caddy, `s3`, `queue` y Mailpit) arranca siempre. `up` agrega lo
que cada servicio necesita, aunque esté en otro perfil.

| Perfil | Servicios | Qué más trae |
| --- | --- | --- |
| `apps` | `web`, `admin` | nada |
| `apis` | `portal-api`, `admin-api` | `contracts`, `payments`, `maintenance` y `migrations` |
| `services` | `contracts`, `payments`, `maintenance` | `migrations` |
| `integrations` | `bot`, `notifications`, `receipts`, `reminders` | `migrations` |
| `tools` | Grafana, Prometheus, Loki, Alloy | nada |

Cada servicio publica en `127.0.0.1` el puerto en el que escucha: `web` 4101, `admin` 4102,
`portal-api` 8101, `admin-api` 8102, `contracts` 8201, `payments` 8202, `maintenance` 8203,
`bot` 8301, `notifications` 8302, `reminders` 8401 y `receipts` 8402. Las APIs confían en las cabeceras `Remote-*` y el modo falso del
bot no pide autenticación: no publiques esos puertos fuera de tu equipo.

`migrations` aplica las migraciones de `techo-db` y termina. Todo servicio con base espera a que
termine bien, así que se aplican con cualquier perfil que traiga uno, también con `integrations`
solo. Con `up --wait`, una tarea que termina y que nadie espera puede hacer que Compose salga con
código 1; si sigue corriendo cuando Compose mira, en cambio, la da por lista sin saber cómo acaba.
Por eso, cuando ningún objetivo la espera (por ejemplo `up migrations`), `bin/techo-stack` la deja
fuera de la espera, la corre con `run --rm` y falla si ella falla.

`bot` arranca en modo falso porque `TELEGRAM_TOKEN` está vacío. El saldo y las solicitudes del chat
necesitan `portal-api`, y los códigos para vincular se piden desde el portal: usa también `apis`.

`receipts` y `reminders` son las funciones que en AWS corren como Lambda; aquí cada una es un servidor
HTTP con `/health` y `/metrics`. `receipts` consume `techo-receipt-requests`, que llena `payments` con
cada pago, guarda el PDF en `s3` como `receipts/<pago>.pdf` y publica `receipt.generated` o
`receipt.failed`; sin `payments` no tiene qué hacer. `reminders` no se programa solo: cada
`POST /invoke` en el puerto 8401 pide a `payments` las cuentas que vencen en los próximos 5 días
(`REMINDER_DAYS`) y publica un `rent.reminder-due` por cada una en `techo-notification-events`. No
depende de `payments` en Compose: sin él no puede consultar las cuentas. `smoke` lo llama una vez por corrida. Con
la saga completa, el recibo de un pago pasa de `REQUESTED` a `READY` y `notifications` avisa por correo.

## Qué hacen up, down y down -v

Los tres terminan en `docker compose` sobre el proyecto `techo`.

**`up`** primero ejecuta `init`, construye las imágenes `techo/*` de a una y llama a
`docker compose up` ([DOCKER-COMPOSE-UP](https://docs.docker.com/reference/cli/docker/compose/up/))
con `--detach`, `--no-build` y `--wait`: los contenedores quedan en segundo plano y el comando
termina cuando están corriendo o sanos. Se puede repetir. Si desde la última vez cambió la imagen o la configuración de
un servicio, Compose detiene su contenedor y lo crea de nuevo conservando los volúmenes montados.
Por eso un `up` actualiza el programa, pero no rehace los datos.

**`down`** cierra el túnel, si lo hay, y llama a `docker compose down`
([DOCKER-COMPOSE-DOWN](https://docs.docker.com/reference/cli/docker/compose/down/)): detiene y borra
los contenedores y las redes del proyecto. Los volúmenes con nombre se quedan, así que el siguiente
`up` encuentra la base, los usuarios, los archivos y las colas como estaban. El comando agrega
`--remove-orphans`, para quitar contenedores del proyecto que ya no estén en los archivos, y
`--profile "*"`, que activa todos los perfiles
([DOCKER-COMPOSE-PERFILES](https://docs.docker.com/compose/how-tos/profiles/)) para que los de
`tools` no se queden fuera.

**`down -v`** hace lo anterior y además, según
[DOCKER-COMPOSE-DOWN](https://docs.docker.com/reference/cli/docker/compose/down/), borra los
volúmenes con nombre declarados en los archivos de Compose y los anónimos unidos a sus contenedores. Los
declarados como externos nunca se borran, y aquí no hay ninguno. No borra imágenes ni volúmenes de
otros proyectos. Es irreversible: se pierden la base, el directorio, los registros TOTP, los
archivos, las colas, el correo, los datos de Grafana, Prometheus y Loki y la autoridad
certificadora de Caddy. `.env` y `.local/secrets` no se tocan.

## Si ya tenías volúmenes

La imagen oficial de Postgres solo ejecuta sus scripts de arranque con el directorio de datos vacío
([PG-IMAGEN](https://github.com/docker-library/docs/blob/master/postgres/README.md#initialization-scripts)).
Un volumen creado antes del esquema `notifications` arranca sano, pero no tiene ese esquema ni su
usuario, y `smoke` falla en `postgres`. Como los datos son de juguete, recrea todo:

```
bin/techo-stack down -v
bin/techo-stack up --profile tools
```

No hay que editar `.env` ni `.local/`: `init` los migra solo. Perderás lo que enumera la sección
anterior. Si confiabas en el certificado raíz anterior, quítalo y repite `certificate`; también
tendrás que registrar de nuevo el TOTP. No se automatiza una migración que conserve datos.

Haz lo mismo si cambias las contraseñas de Postgres o la de Grafana, o si borras `.local/`: esos
valores quedan guardados al crear los volúmenes.

## Retención de las colas de mensajes muertos

El contrato pide 14 días de retención en las DLQ. ElasticMQ 1.7.1 no la aplica, así que la
configuración local no la declara: no cuentes con que un mensaje caduque en local. En AWS la
retención se configura en SQS. ElasticMQ declara que implementa un subconjunto de la interfaz de
SQS ([ELASTICMQ-REPO](https://github.com/softwaremill/elasticmq)). Se comprobó el 2026-12-01 contra la imagen en ejecución, con colas
temporales:

- `CreateQueue` y `SetQueueAttributes` aceptan `MessageRetentionPeriod` sin error, pero
  `GetQueueAttributes` no lo devuelve.
- Con 60 segundos de retención pedidos por la API, el mensaje se seguía recibiendo 99 segundos
  después de enviarlo.
- Con `messageRetentionPeriod = 60 seconds` en el archivo de configuración de un contenedor
  temporal, el servidor arrancó sin avisos y el mensaje se seguía recibiendo más de 90 segundos
  después.

Hay que repetir la comprobación al cambiar de versión.

## Direcciones y acceso

| Dirección | Qué es |
| --- | --- |
| `https://portal.techo.localhost:8443` | portal, un factor; `/api/*` va a `portal-api` |
| `https://admin.techo.localhost:8443` | administración, grupo `admins` y dos factores; los demás reciben 403 |
| `https://auth.techo.localhost:8443` | Authelia |
| `https://grafana.techo.localhost:8443` | Grafana, con el botón de Authelia; carpeta `Techo` con cuatro tableros |
| `https://files.techo.localhost:8443` | archivos, solo con URL prefirmada |
| `http://127.0.0.1:17170` | lldap, usuario `admin` y `LLDAP_ADMIN_PASSWORD` |
| `http://127.0.0.1:8025` | Mailpit; aquí llega el correo para registrar el TOTP |

Usuarios: `admin.demo`, `propietario.demo`, `inquilino.demo` y `tecnico.demo`, con
`DEMO_USER_PASSWORD`. Solo `admin.demo` entra a administración. El usuario local `admin` de Grafana
usa `.local/secrets/grafana_admin_password`.

Caddy borra las cabeceras `Remote-*` y `X-Api-Key` que mande el cliente y entrega a las APIs
`Remote-User`, `Remote-Email`, `Remote-Name` y `Remote-Groups` tal como responde Authelia.
`/api/bot/*`, `/api/health` y `/api/metrics` responden 404 desde Caddy: el bot llama a `portal-api`
por la red interna y la salud y las métricas solo se consultan dentro de ella o en `127.0.0.1`.
`portal-api` responde 403 a `admin.demo`, que no pertenece a los grupos del portal.
Authelia declara además los clientes OIDC `alb-portal` (un factor) y `alb-admin` (grupo `admins` y
dos factores), como referencia para AWS.

Si tu navegador o sistema no resuelve `*.localhost` a `127.0.0.1`, usa uno que sí lo haga.

## Datos de demostración y tableros

`bin/techo-stack demo load` llena el stack con datos falsos para que los tableros de negocio de Grafana
tengan qué mostrar. Parte del generador determinista de `src/techo_stack/demo/dataset.py` (Faker `es_CO`,
semilla fija) y lo carga por las mismas APIs que usa la consola, con la sesión de `admin.demo` y la de
cada inquilino y técnico, no por SQL. La única excepción es la fecha de apertura de las solicitudes de
mantenimiento, que se mueve con SQL como `techo_owner` para que haya tiempos de cierre de horas y días:
por la API todas se cerrarían en segundos. Necesita los cinco perfiles arriba y Faker en tu Python
(`python3 -m pip install -r requirements-test.txt`). `bin/techo-stack demo json` imprime el conjunto
sin tocar el stack.

Crea, si no existen:

- 12 personas en lldap, con la clave `DEMO_USER_PASSWORD`: `propietario.demo.01` a `05`,
  `inquilino.demo.01` a `05` y `tecnico.demo.01` y `02`;
- 5 edificios y 10 unidades: 5 arrendadas, 3 libres y 2 en arreglo;
- 5 contratos activos que empezaron hace tres meses, con las cuentas de los cuatro periodos, 7 pagos y
  cuentas en mora de tres periodos (al día, con pago parcial o sin pagar, según el contrato);
- 8 solicitudes de mantenimiento: 2 abiertas, 1 asignada, 1 en curso, 3 cerradas en 4, 30 y 120 horas
  y 1 cancelada.

Repetir el comando no duplica nada: busca cada edificio, unidad, contrato y solicitud antes de crearlo.
Como la generación de cobros y la evaluación de mora son globales, también afectan a los contratos que
hayas creado a mano. Las fechas dependen del día en que corras el comando. `down -v` borra los datos:
vuelve a cargarlos. Las personas nuevas se pueden usar en el portal igual que los usuarios demo.

Los tableros salen de archivos en `images/grafana/dashboards/`, sin editar nada en la interfaz, y se
hornean en la imagen de Grafana: tras cambiarlos, `bin/techo-stack up grafana`.

| Tablero | Qué muestra |
| --- | --- |
| Salud de la plataforma | servicios arriba, peticiones, memoria, CPU y registros, también de `receipts` y `reminders` |
| Ocupación de unidades | unidades libres, arrendadas y en arreglo, tasa de ocupación y desglose por sede |
| Mora de cobros | cuentas vencidas, su cantidad y su monto, por periodo y por antigüedad, y cuentas por estado |
| Tiempos de mantenimiento | promedio, mediana y distribución del tiempo de apertura a cierre, y solicitudes por estado, prioridad y categoría |

Los tres tableros de negocio consultan Postgres como `grafana_reader`, un usuario de solo lectura, y solo
las tablas `contracts.units`, `contracts.buildings`, `payments.invoices` y `maintenance.requests`.
Agregan por estado, periodo, sede o categoría y no muestran personas. Esos permisos alcanzan: el usuario
tiene `SELECT` en esas tablas. Alcanzan de sobra: `images/postgres/schema.sql` le da `SELECT` por defecto
en todas las tablas de los cinco esquemas de servicio, también las de `bot` y `notifications` y las
tablas `outbox_events`. Acotarlo pide recrear el volumen de Postgres, y eso no se hizo.

El grupo `grafana` de `smoke` comprueba que los tres tableros existen y que cada panel responde sin error
y con algún valor distinto de cero. Si faltan los datos, falla y dice que corras `demo load`.

## Stack en un equipo remoto

Con Docker local deja vacías `TECHO_DOCKER_CONTEXT` y `TECHO_SSH_HOST` en `.env`.

Si manejas desde tu equipo un Docker remoto, pon en `TECHO_DOCKER_CONTEXT` el nombre de tu contexto
de Docker ([DOCKER-CONTEXTOS](https://docs.docker.com/engine/manage-resources/contexts/)) y en
`TECHO_SSH_HOST` el destino SSH: `up` abre el túnel y `down` lo cierra.

Si el stack se corre en el equipo remoto y desde otro equipo solo quieres usarlo, no necesitas
clonar nada en ese otro equipo. Abre el túnel con `ssh -L`
([OPENSSH-SSH](https://man.openbsd.org/ssh.1#L)) y los mismos números de puerto:

```
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:8443:127.0.0.1:8443 \
  -L 127.0.0.1:8080:127.0.0.1:8080 \
  -L 127.0.0.1:9091:127.0.0.1:9091 \
  -L 127.0.0.1:17170:127.0.0.1:17170 \
  -L 127.0.0.1:3890:127.0.0.1:3890 \
  -L 127.0.0.1:5432:127.0.0.1:5432 \
  -L 127.0.0.1:9000:127.0.0.1:9000 \
  -L 127.0.0.1:9324:127.0.0.1:9324 \
  -L 127.0.0.1:1025:127.0.0.1:1025 \
  -L 127.0.0.1:8025:127.0.0.1:8025 \
  -L 127.0.0.1:3000:127.0.0.1:3000 \
  -L 127.0.0.1:9090:127.0.0.1:9090 \
  -L 127.0.0.1:3100:127.0.0.1:3100 \
  -L 127.0.0.1:12345:127.0.0.1:12345 \
  -L 127.0.0.1:4101:127.0.0.1:4101 \
  -L 127.0.0.1:4102:127.0.0.1:4102 \
  -L 127.0.0.1:8101:127.0.0.1:8101 \
  -L 127.0.0.1:8102:127.0.0.1:8102 \
  -L 127.0.0.1:8201:127.0.0.1:8201 \
  -L 127.0.0.1:8202:127.0.0.1:8202 \
  -L 127.0.0.1:8203:127.0.0.1:8203 \
  -L 127.0.0.1:8301:127.0.0.1:8301 \
  -L 127.0.0.1:8302:127.0.0.1:8302 \
  -L 127.0.0.1:8401:127.0.0.1:8401 \
  -L 127.0.0.1:8402:127.0.0.1:8402 \
  <usuario>@<equipo-remoto>
```

El túnel dura mientras el comando siga abierto; ciérralo con `Ctrl+C`. Los puertos deben estar
libres en tu equipo. El 1514/udp no se reenvía ni hace falta: lo usa el motor de Docker remoto para
enviar los registros. Para el certificado, ejecuta `bin/techo-stack certificate` en el equipo remoto
y copia a tu equipo el archivo que indica, por ejemplo con `scp`.

## Cómo se prueba

```
docker build --target test .
docker build --target test --build-context contracts=<carpeta del contrato> .
python3 -m unittest discover -s tests -t .
```

La segunda forma compara las copias de `contract/` con el contrato. La tercera omite las pruebas
que leen YAML si no tienes PyYAML.

La prueba de integración es `bin/techo-stack smoke`, contra el stack real. Para correrla completa
levanta los cinco perfiles. Si faltan las aplicaciones, omite el grupo `recorrido` y dice por qué.
Las dos pruebas de Caddy que usan un contenedor eco solo corren sin aplicaciones, así que con todo
arriba salen como omitidas y su lugar lo toman las pruebas contra las APIs reales.

El grupo `recorrido` entra por Caddy y Authelia con los usuarios demo:

1. Administración, con TOTP, crea edificio, unidad y contrato, lo activa y sube una foto y un PDF.
2. Genera las cuentas del mes anterior y del actual y evalúa la mora.
3. El inquilino pide un código en el portal, vincula un chat del modo falso y consulta el saldo.
   Después dispara `reminders` con `POST /invoke` y exige que publique al menos un recordatorio.
4. Paga con `Idempotency-Key`, repite la petición y prueba los rechazos.
5. Abre una solicitud con foto; administración la asigna y el técnico la inicia, sube evidencia y la
   cierra. El bot crea otra con foto.
6. Comprueba que un inquilino y un propietario temporales, y el técnico en lo que no le asignaron,
   reciben 404 como si el recurso no existiera.
7. Espera a que `receipts` deje cada recibo en `READY`, descarga el PDF por la URL de la API,
   comprueba que menciona el número y el pago y que `s3` guarda el mismo contenido.
8. Busca en Mailpit el correo de cada evento que tiene productor, con el aviso académico, incluidos el
   de recibo listo y el de recordatorio, y los avisos en el chat vinculado.

El grupo `grafana` pide los datos de demostración: corre `bin/techo-stack demo load` antes de `smoke`,
o ese grupo falla diciendo cómo cargarlos.

Puedes repetirla sin `down -v`. Cada corrida usa una marca y un canon nuevos y busca solo el correo
que llegó después de empezar. Al terminar, también si algo falló, paga las cuentas que creó, cancela
las solicitudes abiertas, termina el contrato, cierra las sesiones y borra los usuarios temporales.
Para `admin.demo` usa el TOTP que ya tenga, sin cambiarlo; si no tiene, registra uno y lo borra al
final. Quedan, porque no hay cómo borrarlos o es lo que se probó:

- el edificio, la unidad libre, el contrato terminado, las cuentas, los pagos y las solicitudes;
- el correo en Mailpit, que guarda los últimos 500 mensajes;
- el PDF de cada recibo en `s3`, en `receipts/<pago>.pdf`;
- el vínculo de `inquilino.demo` con un chat falso, que la siguiente corrida reemplaza.

La generación de cobros y la evaluación de mora son globales: también afectan a los contratos que
hayas creado a mano. No la corras a la vez que usas la aplicación con `inquilino.demo`.

## Memoria

Medida el 2026-12-01 con los cinco perfiles, después de varias corridas de `smoke` y de cargar los datos
de demostración. El uso es el de `docker stats` y el pico es `memory.peak` del cgroup de cada contenedor,
en MiB, leído desde el equipo del motor. Ningún contenedor llegó a su límite, se reinició ni lo mató por
memoria. Son datos de una sola máquina y con carga de prueba: no son una medida de rendimiento. De
`migrations` no se midió el pico.

| Servicio | Uso | Pico | Límite |
| --- | --- | --- | --- |
| `maintenance` | 303 | 312 | 512 |
| `grafana` | 276 | 309 | 768 |
| `contracts` | 253 | 286 | 512 |
| `portal-api` | 187 | 194 | 512 |
| `s3` | 138 | 148 | 512 |
| `admin-api` | 131 | 143 | 384 |
| `loki` | 115 | 158 | 512 |
| `prometheus` | 84 | 91 | 384 |
| `alloy` | 69 | 77 | 384 |
| `authelia` | 53 | 113 | 256 |
| `postgres` | 53 | 131 | 384 |
| `payments` | 49 | 54 | 256 |
| `queue` | 43 | 64 | 256 |
| `reminders` | 43 | 63 | 128 |
| `notifications` | 40 | 47 | 192 |
| `bot` | 31 | 47 | 192 |
| `receipts` | 28 | 34 | 192 |
| `mailpit` | 26 | 42 | 128 |
| `caddy` | 22 | 34 | 192 |
| `admin` | 8 | 13 | 64 |
| `web` | 8 | 13 | 64 |
| `lldap` | 3 | 61 | 192 |
| Total | 1963 | | |

Los límites suman 6976 MiB sin contar los 512 de `migrations`, que no sigue corriendo. Calcula unos
2 GiB libres para el stack ya levantado; construir las imágenes pide más.

## Cómo agregar servicios

1. Agrégalo al archivo de `compose/` de su perfil, con `healthcheck`, `mem_limit` y los bloques
   `x-logging` y `x-healthcheck`. Si usa la base, espera a `migrations` con
   `service_completed_successfully`. Un perfil solo debe incluir todas sus dependencias.
2. Si creas un archivo nuevo, inclúyelo en `compose.yaml`. Los puertos salen del modelo, así que el
   túnel automático los toma solo; agrégalos también al comando `ssh` de arriba.
3. Si expone `/metrics`, agrega su target en `images/prometheus/prometheus.yml` y al tablero.
4. Ajusta las pruebas de `tests/config` y las listas de servicios de `smoke`.

## Decisiones de infraestructura

Los identificadores son los de la bibliografía del proyecto, `arquitectura/referencias.md` del
repositorio `techo`, y cada uno enlaza la misma dirección que allí. Los que empiezan por `DP-` son
decisiones propias y enlazan la sección de la bibliografía que las define, con una ruta relativa que
funciona con este repo en `tools/techo-dev` dentro de `techo`.

| Decisión | Fuente |
| --- | --- |
| Un archivo de Compose por grupo, unidos con `include`. Matiz: la fuente dice que con recursos del mismo nombre Compose avisa y no los combina; `caddy-public` se declara igual en los dos archivos y `docker compose config` de Compose 5.1.4 no mostró avisos | [DOCKER-COMPOSE-INCLUDE](https://docs.docker.com/reference/compose-file/include/) |
| El núcleo no tiene perfil y arranca siempre; el resto se activa por perfil. `migrations` y los servicios de dominio declaran también los perfiles que dependen de ellos, para que cada perfil se pueda activar solo | [DOCKER-COMPOSE-PERFILES](https://docs.docker.com/compose/how-tos/profiles/) |
| `healthcheck`, `depends_on` con `service_healthy` y `up --wait`: Compose por sí solo no espera a que un servicio esté listo | [DOCKER-COMPOSE-ARRANQUE](https://docs.docker.com/compose/how-tos/startup-order/), [DOCKER-COMPOSE-UP](https://docs.docker.com/reference/cli/docker/compose/up/) |
| Configuración dentro de imágenes `techo/*` y sin bind mounts: un bind mount apunta al equipo del motor, no al del cliente | [DOCKER-BIND-MOUNTS](https://docs.docker.com/engine/storage/bind-mounts/) |
| Sin socket de Docker en ningún contenedor | Decisión propia del proyecto |
| Secretos de Compose creados desde variables de entorno. Solo Compose admite este origen | [DOCKER-COMPOSE-SECRETOS](https://docs.docker.com/reference/compose-file/secrets/); usarlo para que sirva con un motor remoto es Decisión propia del proyecto |
| Puertos solo en `127.0.0.1`. La fuente advierte que con Docker anterior a 28.0.0 otros equipos de la misma red de enlace podían alcanzarlos | [DOCKER-PUERTOS](https://docs.docker.com/engine/network/port-publishing/) |
| Cada servicio con base espera a `migrations` con `service_completed_successfully`; el comando corre aparte las tareas que nadie espera | [DOCKER-COMPOSE-ARRANQUE](https://docs.docker.com/compose/how-tos/startup-order/); correrlas aparte es Decisión propia del proyecto |
| `start_period` de 150 s en los servicios Java, con un intervalo corto durante el arranque | Decisión propia del proyecto |
| Cada API depende de los servicios que consume aunque pueda arrancar sin ellos, para que `--profile apis` quede usable | Decisión propia del proyecto |
| `/api/bot`, `/api/health` y `/api/metrics` se cierran en Caddy antes de autenticar | Decisión propia del proyecto |
| Límite de memoria en cada servicio; sin él un contenedor no tiene restricción | [DOCKER-RECURSOS](https://docs.docker.com/engine/containers/resource_constraints/) |
| Imágenes con etiqueta de versión exacta. Matiz: la fuente ofrece el digest para fijar el contenido exacto y aquí no se usa | [DOCKER-DIGEST](https://docs.docker.com/reference/cli/docker/image/pull/) |
| Etapa `test` aparte en el `Dockerfile`, construida con `--target` | [DOCKER-MULTISTAGE](https://docs.docker.com/build/building/multi-stage/) |
| Registros por el controlador `syslog` a un puerto UDP local, para que una caída de Alloy no impida arrancar. Con UDP puede haber pérdidas | [DOCKER-SYSLOG](https://docs.docker.com/engine/logging/drivers/syslog/); la elección de UDP es Decisión propia del proyecto |
| Entrega `non-blocking` con 4 MB de búfer. Matiz: con el búfer lleno los mensajes nuevos se descartan | [DOCKER-ENTREGA-LOGS](https://docs.docker.com/engine/logging/configure/#configure-the-delivery-mode-of-log-messages-from-container-to-log-driver) |
| Alloy envía a Loki. Es un colector único para todo el host, no un sidecar: la fuente de Sidecar describe uno por cada instancia | [LOKI-ALLOY](https://grafana.com/docs/loki/latest/send-data/alloy/), [AZURE-SIDECAR](https://learn.microsoft.com/en-us/azure/architecture/patterns/sidecar) |
| Fuentes de datos y tableros de Grafana aprovisionados desde archivos | [GRAFANA-PROVISION](https://grafana.com/docs/grafana/latest/administration/provisioning/) |
| Tableros de negocio con consultas SQL de solo lectura como `grafana_reader` y solo cifras agregadas, sin personas | Decisión propia del proyecto; el aprovisionamiento es [GRAFANA-PROVISION](https://grafana.com/docs/grafana/latest/administration/provisioning/) |
| Datos de demostración cargados por las APIs de la consola y el portal, no por SQL, salvo las fechas de apertura de las solicitudes | Decisión propia del proyecto |
| Caddy firma HTTPS local con su propia autoridad. El certificado solo es de confianza donde instales la raíz. Matiz: Caddy intenta instalarla por defecto; aquí se desactiva con `skip_install_trust` | [CADDY-HTTPS-LOCAL](https://caddyserver.com/docs/automatic-https#local-https) |
| Autenticación en el borde con `forward_auth` hacia Authelia | [CADDY-FORWARD-AUTH](https://caddyserver.com/docs/caddyfile/directives/forward_auth), [AUTHELIA-CADDY](https://www.authelia.com/integration/proxies/caddy/) |
| Borrar `Remote-*` y `X-Api-Key` antes de autenticar. La guía de Authelia pide que al backend no llegue ninguna de esas cabeceras que no venga de Authelia; el comodín de Caddy permite borrar por prefijo | [AUTHELIA-TRUSTED-HEADER](https://www.authelia.com/integration/trusted-header-sso/introduction/), [CADDY-REQUEST-HEADER](https://caddyserver.com/docs/caddyfile/directives/request_header); borrar `X-Api-Key` es Decisión propia del proyecto |
| Quitar de `Connection` los nombres `Remote-*`, para que el cliente no logre que se descarte la identidad antes de llegar al backend; `smoke` lo comprueba | Decisión propia del proyecto |
| No activar `expected_underscore_headers` ni `expected_dot_headers`: por defecto Caddy descarta las cabeceras con guion bajo o punto. Esas opciones son experimentales | [CADDY-OPCIONES](https://caddyserver.com/docs/caddyfile/options#expected-underscore-headers) |
| Caddy 2.11.9. Los dos avisos de `forward_auth copy_headers` afectan a versiones anteriores a la 2.11.2 y a la 2.11.4. El 2026-12-01, OSV no devolvía avisos para 2.11.9 y los más recientes publicados por el proyecto se corregían en la 2.11.8 o antes. Un tercer aviso se refiere a `forward_auth` junto a `reverse_proxy` en el mismo manejador, la combinación que usa este Caddyfile: una petición podía salir hacia el destino equivocado, y se corrigió en la 2.11.5. Hay que repetir la revisión al cambiar de versión o antes de entregar | [CADDY-CVE-COPIA](https://github.com/caddyserver/caddy/security/advisories/GHSA-7r4p-vjf4-gxv4), [CADDY-CVE-FASTCGI](https://github.com/caddyserver/caddy/security/advisories/GHSA-f59h-q822-g45g), [CADDY-AVISO-CONEXION](https://github.com/caddyserver/caddy/security/advisories/GHSA-6365-7ppr-5r92), [CADDY-AVISOS](https://github.com/caddyserver/caddy/security/advisories) |
| Reglas de acceso en orden: portal con un factor; admin con `subject` `group:admins` y dos factores, y después `deny`. Una regla con `subject` exige autenticarse antes de evaluarse | [AUTHELIA-ACCESO](https://www.authelia.com/configuration/security/access-control/#rule-matching-concept-2-subject-criteria-requires-authentication) |
| `alb-admin` usa una política de autorización OIDC propia con grupo y dos factores; `alb-portal`, un factor. Matices: el rol de proveedor de Authelia es una beta abierta, aunque declara estar certificado, y su documentación recomienda en general que el control por grupos lo haga la aplicación a partir de los claims. Por eso `identidad.md` del contrato pide además que `admin-api` compruebe el grupo | [AUTHELIA-OIDC](https://www.authelia.com/configuration/identity-providers/openid-connect/provider/), [AUTHELIA-POLITICAS](https://www.authelia.com/configuration/identity-providers/openid-connect/provider/#authorization_policies) |
| Usuarios y grupos en lldap | [AUTHELIA-LLDAP](https://www.authelia.com/integration/ldap/lldap/) |
| SeaweedFS en lugar de S3 en local. Matiz: la compatibilidad no es total | [SEAWEED-S3](https://github.com/seaweedfs/seaweedfs/wiki/Amazon-S3-API); la elección es Decisión propia del proyecto, [DP-S3-LOCAL](https://github.com/Juferoga/techo/blob/main/arquitectura/referencias.md#25-decisiones-propias-del-proyecto) |
| ElasticMQ en lugar de SQS en local, con interfaz compatible; no es SQS. Publica solo 9324. Matiz: implementa un subconjunto de la interfaz; aquí no aplica la retención de mensajes | [ELASTICMQ-REPO](https://github.com/softwaremill/elasticmq); la elección es Decisión propia del proyecto |
| Mailpit como servidor de correo local | Decisión propia del proyecto |
| Caddy (9180), Authelia (9959) y SeaweedFS (9327) exponen métricas solo dentro de la red | Decisión propia del proyecto |
| Authelia permite 30 elevaciones de sesión cada 5 minutos para poder repetir `smoke` | Decisión propia del proyecto |
| El túnel automático usa `ssh -L` y conserva los números de puerto | [OPENSSH-SSH](https://man.openbsd.org/ssh.1#L); conservar los números es Decisión propia del proyecto |
| El CI corre en `push` a `main`, en tags `dev-v*`, `staging-v*` y `v*` (promoción a `dev`, `staging` y `prod`) y en cada `pull_request`, sin ramas por ambiente. Un tag solo verifica: no publica ni despliega | [TBD-INTRO](https://trunkbaseddevelopment.com/), [GH-REUSABLES](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows); los tags de promoción son Decisión propia del proyecto, ligada a [DP-PROMOCION](https://github.com/Juferoga/techo/blob/main/arquitectura/referencias.md#25-decisiones-propias-del-proyecto) |

## Licencia

El código y el contenido propio de este repositorio se publican bajo la
[GNU General Public License, versión 2](LICENSE) (SPDX `GPL-2.0-only`).
