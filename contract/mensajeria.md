# Mensajería y archivos

## Sobre de evento

`{eventId, eventType, version, occurredAt, requestId, traceparent, source, data}`. El mensaje lleva además el atributo `eventType`. La entrega es al menos una vez y el orden no está garantizado: todo consumidor descarta duplicados por `eventId` y no depende del orden.

- services y notifications guardan los `eventId` procesados en `processed_events` de su esquema.
- Las funciones no tienen base ni outbox: receipts es idempotente porque el nombre del objeto depende del pago, y reminders calcula el `eventId` a partir de la cuenta y la fecha. Ambas publican directo con el mismo sobre.

Reglas del sobre, iguales en todos los lenguajes: `eventId` es un UUID (reminders usa un UUID determinista de versión 5 calculado con la cuenta y la fecha); `eventType` va en minúsculas con puntos y guiones; `occurredAt` es ISO 8601 con zona; `requestId` cumple la forma de `X-Request-Id`; `traceparent` es válido; `source` es el nombre del servicio y `data` un objeto. `tracestate` no viaja en eventos.

## Colas

Cada cola tiene su DLQ con el sufijo `-dlq`, `maxReceiveCount` 5 y retención de 14 días; las colas de origen conservan el valor por defecto de SQS, menor que el de la DLQ. ElasticMQ no aplica la retención en local. En AWS, cada suscripción de SNS tiene además su DLQ.

| Cola | Eventos | Produce | Consume |
| --- | --- | --- | --- |
| `techo-notification-events` | `lease.created`, `invoice.issued`, `invoice.overdue`, `payment.registered`, `receipt.ready`, `maintenance.created`, `maintenance.assigned`, `maintenance.closed`, `rent.reminder-due` | contracts, payments, maintenance, reminders | notifications |
| `techo-receipt-requests` | `receipt.requested` | payments | receipts |
| `techo-receipt-results` | `receipt.generated`, `receipt.failed` | receipts | payments |

## Publicación

Los productores guardan el evento en su `outbox_events` dentro de la misma transacción y un relevo lo publica.

| Ambiente | `EVENT_PUBLISHER` | Cómo reparte |
| --- | --- | --- |
| local | `sqs-routes` | el relevo envía a cada cola según la tabla de rutas (`eventos/rutas.json`) sobre ElasticMQ |
| AWS | `sns` | el relevo publica en el tema SNS `techo-domain-events`; cada cola SQS se suscribe con una política de filtro por `eventType` y con entrega de mensaje crudo (raw message delivery), para conservar el sobre; máximo 10 atributos |

La diferencia se explica en un ADR.

## Saga del pago, por coreografía

1. payments guarda en una transacción el pago, el recibo solicitado y los eventos `payment.registered` y `receipt.requested`.
2. receipts genera el PDF y publica `receipt.generated` o `receipt.failed`.
3. Con `receipt.generated`, payments marca el recibo como listo y publica `receipt.ready`.
4. Con `receipt.failed`, el pago sigue válido, el recibo queda fallido y se reintenta.

## Correo

notifications envía por SMTP: Mailpit en local y el SMTP de Amazon SES en AWS.

## Archivos

Bucket `techo-files`, con estos prefijos:

| Prefijo | Dueño |
| --- | --- |
| `units/` | contracts |
| `leases/` | contracts |
| `maintenance/` | maintenance |
| `receipts/` | receipts; el objeto es `receipts/{paymentId}.pdf` |

En local la API S3 la da SeaweedFS. El navegador usa URL prefirmadas contra `https://files.techo.localhost:8443`; entre contenedores se usa `http://s3:9000`. La firma se calcula con la dirección que vaya a usar quien consume la URL.
