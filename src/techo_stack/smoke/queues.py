from __future__ import annotations

import json
import secrets
import xml.etree.ElementTree as ElementTree
from urllib.parse import urlencode

from techo_stack.smoke.context import SmokeContext
from techo_stack.smoke.outcome import expect
from techo_stack.smoke.web import send

ENDPOINT = "http://127.0.0.1:9324"
ACCOUNT = "000000000000"
CONSUMERS = {
    "techo-notification-events": "notifications",
    "techo-receipt-requests": "receipts",
    "techo-receipt-results": "payments",
}
QUEUES = tuple(CONSUMERS)
MAX_RECEIVE_COUNT = 5


def call(action: str, **parameters) -> ElementTree.Element:
    form = {"Action": action, "Version": "2012-11-05"}
    form.update(parameters)
    response = send("POST", f"{ENDPOINT}/",
                    {"Content-Type": "application/x-www-form-urlencoded"},
                    urlencode(form).encode("utf-8"))
    expect(response.status == 200, f"SQS {action} respondió {response.status}: {response.text[:300]}")
    root = ElementTree.fromstring(response.body)
    for element in root.iter():
        element.tag = element.tag.split("}")[-1]
    return root


def queue_url(name: str) -> str:
    return f"{ENDPOINT}/{ACCOUNT}/{name}"


def attributes(name: str) -> dict:
    root = call("GetQueueAttributes", QueueUrl=queue_url(name), **{"AttributeName.1": "All"})
    return {item.findtext("Name"): item.findtext("Value") for item in root.iter("Attribute")}


def queued_messages(name: str) -> int:
    state = attributes(name)
    return sum(int(state.get(key, 0)) for key in (
        "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible",
        "ApproximateNumberOfMessagesDelayed"))


def dead_messages(name: str) -> int:
    return queued_messages(f"{name}-dlq")


def send_message(name: str, body: str) -> None:
    call("SendMessage", QueueUrl=queue_url(name), MessageBody=body,
         **{"MessageAttribute.1.Name": "eventType",
            "MessageAttribute.1.Value.DataType": "String",
            "MessageAttribute.1.Value.StringValue": "smoke.check"})


def receive(name: str, visibility: int, wait: int = 1) -> list:
    root = call("ReceiveMessage", QueueUrl=queue_url(name), WaitTimeSeconds=str(wait),
                VisibilityTimeout=str(visibility), MaxNumberOfMessages="1",
                **{"MessageAttributeName.1": "All"})
    return list(root.iter("Message"))


def delete_message(name: str, message) -> None:
    call("DeleteMessage", QueueUrl=queue_url(name), ReceiptHandle=message.findtext("ReceiptHandle"))


def declared_queues(context: SmokeContext) -> str:
    listed = {element.text.rsplit("/", 1)[-1] for element in call("ListQueues").iter("QueueUrl")}
    for name in QUEUES:
        expect(name in listed and f"{name}-dlq" in listed, f"falta {name} o su DLQ")
        policy = json.loads(attributes(name)["RedrivePolicy"])
        expect(int(policy["maxReceiveCount"]) == MAX_RECEIVE_COUNT, f"maxReceiveCount de {name}: {policy}")
        expect(policy["deadLetterTargetArn"].endswith(f":{name}-dlq"), f"DLQ de {name}: {policy}")
        internal = context.exec(
            "caddy",
            ["wget", "-q", "-O", "-", "--post-data",
             urlencode({"Action": "GetQueueAttributes", "Version": "2012-11-05",
                        "QueueUrl": f"http://queue:9324/{ACCOUNT}/{name}",
                        "AttributeName.1": "QueueArn"}),
             f"http://queue:9324/{ACCOUNT}/{name}"],
        )
        expect(name in internal.stdout.decode("utf-8"), f"{name} no responde desde la red interna")
    return "3 colas y 3 DLQ con maxReceiveCount 5, accesibles como http://queue:9324"


def round_trip(context: SmokeContext) -> str:
    running = set(context.running_services())
    tested, omitted = [], []
    for name in QUEUES:
        if CONSUMERS[name] in running or queued_messages(name):
            omitted.append(name)
            continue
        body = json.dumps({"smoke": secrets.token_hex(8)})
        send_message(name, body)
        messages = receive(name, visibility=30, wait=5)
        expect(len(messages) == 1 and messages[0].findtext("Body") == body, f"{name} no devolvió el mensaje")
        names = [item.findtext("Name") for item in messages[0].iter("MessageAttribute")]
        expect("eventType" in names, f"{name} perdió el atributo eventType")
        delete_message(name, messages[0])
        tested.append(name)
    detail = f"envío, recepción y borrado en {len(tested)} colas"
    if omitted:
        detail += f"; omitidas por tener consumidores o mensajes: {', '.join(omitted)}"
    return detail


def dead_letter_redrive(context: SmokeContext) -> str:
    name = f"smoke-{secrets.token_hex(4)}"
    dead = f"{name}-dlq"
    try:
        call("CreateQueue", QueueName=dead)
        arn = attributes(dead)["QueueArn"]
        policy = json.dumps({"deadLetterTargetArn": arn, "maxReceiveCount": MAX_RECEIVE_COUNT})
        call("CreateQueue", QueueName=name,
             **{"Attribute.1.Name": "RedrivePolicy", "Attribute.1.Value": policy})
        send_message(name, "redrive")
        for attempt in range(MAX_RECEIVE_COUNT):
            expect(len(receive(name, visibility=0)) == 1, f"el intento {attempt + 1} no recibió")
        expect(not receive(name, visibility=0), "el mensaje siguió en la cola tras 5 recepciones")
        moved = receive(dead, visibility=0, wait=3)
        expect(len(moved) == 1 and moved[0].findtext("Body") == "redrive", "el mensaje no llegó a la DLQ")
    finally:
        for queue in (name, dead):
            call("DeleteQueue", QueueUrl=queue_url(queue))
    return "tras 5 recepciones el mensaje pasa a la DLQ (colas temporales, ya borradas)"
