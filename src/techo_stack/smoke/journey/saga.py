from __future__ import annotations

from techo_stack.smoke.context import SmokeContext, eventually
from techo_stack.smoke.journey.api import download
from techo_stack.smoke.journey.sessions import OWNER_DEMO, TENANT_DEMO, portal
from techo_stack.smoke.journey.state import needs
from techo_stack.smoke.outcome import CheckFailed, expect
from techo_stack.smoke.storage import BUCKET, DIRECT, signed
from techo_stack.smoke.web import send

REMINDERS = "http://127.0.0.1:8401"
RECEIPT_SECONDS = 120
RECEIPT_POLL_SECONDS = 3
MINIMUM_PDF_BYTES = 400


def check_pdf(content: bytes, receipt_number: str, payment_id: str) -> None:
    expect(content.startswith(b"%PDF-"), f"el archivo no empieza por %PDF-: {content[:12]!r}")
    expect(content.rstrip().endswith(b"%%EOF"), "el PDF no termina en %%EOF")
    expect(len(content) >= MINIMUM_PDF_BYTES, f"el PDF pesa {len(content)} bytes, muy poco")
    for expected in (receipt_number, payment_id):
        expect(expected.encode("ascii") in content, f"el PDF no menciona {expected}")


def object_size(context: SmokeContext, key: str) -> int:
    response = send("HEAD", signed(context, "HEAD", DIRECT, f"/{BUCKET}/{key}"))
    expect(response.status == 200, f"el objeto {key} no existe en S3 ({response.status})")
    return int(response.header("Content-Length"))


def reminder_dispatch(context: SmokeContext) -> str:
    state = needs(context, "current_invoice", "schedule")
    response = send("POST", f"{REMINDERS}/invoke", {"Content-Type": "application/json"}, b"{}",
                    timeout=60)
    expect(response.status == 200, f"reminders respondió {response.status}: {response.text[:300]}")
    result = response.json()
    expect(result.get("published", 0) >= 1, f"reminders no publicó ningún recordatorio: {result}")
    state.reminder = result
    return (f"POST /invoke de reminders, cuentas por vencer: {result['evaluated']}, "
            f"recordatorios publicados: {result['published']}; la cuenta de esta corrida vence "
            f"el {state.schedule.due.isoformat()}")


def receipt_ready(context: SmokeContext) -> str:
    state = needs(context, "payments")
    tenant = portal(context, TENANT_DEMO)
    owner = portal(context, OWNER_DEMO)
    found = []
    for paid in state.payments:
        payment_id = paid["payment"]["id"]
        number = paid["receipt"]["number"]

        def ready(payment_id=payment_id, number=number):
            receipt = tenant.get(f"/payments/{payment_id}/receipt")
            if receipt["status"] != "READY" or not receipt.get("downloadUrl"):
                raise CheckFailed(f"el recibo {number} sigue en {receipt['status']}")
            return receipt

        receipt = eventually(ready, RECEIPT_SECONDS, RECEIPT_POLL_SECONDS)
        seen = owner.get(f"/payments/{payment_id}/receipt")
        expect(seen["status"] == "READY" and seen["number"] == number,
               f"el propietario ve el recibo distinto: {seen}")
        content = download(context, receipt["downloadUrl"])
        check_pdf(content, number, payment_id)
        key = f"receipts/{payment_id}.pdf"
        size = object_size(context, key)
        expect(size == len(content), f"{key} pesa {size} en S3 y se descargaron {len(content)}")
        state.receipts.append({"paymentId": payment_id, "number": number, "objectKey": key, "size": size})
        found.append(f"{number} en {key} ({size} bytes, empieza por {content[:8]!r})")
    return "recibos READY con PDF descargable por la URL de la API: " + "; ".join(found)
