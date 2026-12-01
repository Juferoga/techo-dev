# Datos

Postgres 17, base `techo`. Un esquema y un usuario por servicio. No hay llaves foráneas entre esquemas.

| Esquema | Usuario | Variable de la contraseña |
| --- | --- | --- |
| `contracts` | `contracts_app` | `CONTRACTS_DB_PASSWORD` |
| `payments` | `payments_app` | `PAYMENTS_DB_PASSWORD` |
| `maintenance` | `maintenance_app` | `MAINTENANCE_DB_PASSWORD` |
| `bot` | `bot_app` | `BOT_DB_PASSWORD` |
| `notifications` | `notifications_app` | `NOTIFICATIONS_DB_PASSWORD` |

- `techo_owner` es dueño de los esquemas y ejecuta las migraciones (`DB_OWNER_PASSWORD`).
- `grafana_reader` solo lee (`GRAFANA_DB_PASSWORD`).
- El arranque de Postgres en `techo-dev` crea base, roles y esquemas vacíos, con permisos por defecto para que cada usuario lea y escriba las tablas que `techo_owner` cree en su esquema, y para que `grafana_reader` las lea.
- Las tablas las crea `techo-db`. Los servicios nunca migran ni crean tablas.
- Dinero en pesos enteros (`bigint`). Fechas con zona `America/Bogota`.

## Migraciones

Estructura normal de Flyway, en `techo-db`:

- `db/migrations/V<AAAA>.<MM>.<DD>.<NN>__<descripcion>.sql`, una carpeta por esquema (`db/migrations/<esquema>/`), cada esquema con su propia tabla de historial.
- `db/rollback/<esquema>/` con un archivo por migración, con el mismo nombre y el sufijo `_rollback`.
- Flyway Community no ejecuta las reversas: las corre un script del repo, de la más nueva a la más vieja. Cada reversa y el borrado de su fila en `flyway_schema_history` van en la misma transacción.
- Los usuarios de los servicios no tienen permisos sobre `flyway_schema_history`: una migración de cada esquema los revoca, porque los permisos por defecto se los darían.
- Las migraciones no insertan datos; los datos de demostración llegan en la fase 5.
- Una prueba exige el par de cada migración y otra comprueba contra un Postgres desechable que aplicar, revertir y volver a aplicar funciona.

## Tablas

Las columnas y restricciones están en `modelo.md`.

| Esquema | Tablas |
| --- | --- |
| `contracts` | `buildings` (con `campus`, la sede cercana), `units` (con `type`: habitación, apartaestudio o apartamento), `unit_photos`, `leases`, `guarantors`, `lease_documents`, `ipc_rates`, `rent_changes`, `outbox_events` |
| `payments` | `invoices` (única por contrato y periodo), `invoice_items`, `payments` (llave de idempotencia única), `receipts`, `late_fee_rates`, `outbox_events`, `processed_events` |
| `maintenance` | `requests`, `attachments`, `status_history`, `outbox_events` |
| `bot` | `chat_links`, `link_codes` |
| `notifications` | `processed_events` |

## Estados

| Entidad | Estados |
| --- | --- |
| Unidad | libre, arrendada, en arreglo |
| Contrato | borrador, activo, terminado, vencido |
| Cuenta de cobro | pendiente, parcial, pagada, en mora |
| Recibo | solicitado, listo, fallido |
| Solicitud de mantenimiento | abierta, asignada, en curso, cerrada, cancelada |

En código y base van en inglés y en mayúsculas.
