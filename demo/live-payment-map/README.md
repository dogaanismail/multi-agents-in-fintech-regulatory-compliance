# Live Payment Map

A web page that shows one payment as it moves through the platform, in real time. Use it for presentations.

The page shows each service as a box and Kafka as a belt between the boxes. When a service sends a Kafka message, a dot
moves from that service, along the belt, to each service that reads the message. When the MARL orchestrator calls the
three AI agents over HTTP, the page shows these calls too. The side panel shows the decision of each agent, the final
decision and each step with its time.

## How it works

The service is a read-only observer. It reads 11 topics of the payment chain with its own consumer group and its own
Kafka user. It does not send messages and does not change the behaviour of other services.

1. `PaymentFlowListener` reads each Avro message and starts at the latest offset, so the page shows only new payments.
2. `PaymentFlowStepMapper` changes each event into a small "step": producer, consumers, payment id and the important
   fields. Wallet balance events have no payment id, so the mapper links them through the account ids of the payment.
3. `PaymentFlowBroadcaster` sends each step to each open browser through Server-Sent Events
   (`/api/v1/payment-flow-steps/stream`).
4. The browser plays the steps of one payment in sequence, slowly enough for people to follow. Different payments play
   at the same time.

A message that the service cannot read is logged and skipped. The service owns no state, so it does not use a
dead-letter topic.

## Run it on Kubernetes (kind)

```bash
cd infrastructure/kubernetes
./scripts/build-images.sh live-payment-map
kubectl -n ai port-forward svc/live-payment-map 11010:1010
```

Then open http://localhost:11010. macOS does not let a normal user open a port below 1024, so the local port is 11010.
ArgoCD creates the app from `services/ai/live-payment-map.yaml`.

To send a payment, click a button on the page:

| Button         | Effect                                                                               |
|----------------|--------------------------------------------------------------------------------------|
| Normal payment | A transfer of 15 to 400. The AI team usually lets it through.                        |
| Large payment  | A transfer of 6,000 to 12,000. The AI team usually sends it to a compliance officer. |
| Random         | A normal payment (3 of 4 times) or a large payment (1 of 4 times).                   |
| Auto           | Sends a random payment now and then each 30 seconds. Click again to stop.            |

The service finds funded accounts through customer-service and account-service, and sends the transfer to
payment-service with its own Keycloak client (`live-payment-map`). If the source account does not have enough money, the
service first adds money with a ledger deposit (an inbound hard settlement). The map shows this deposit as a balance
change without a payment.

The client has only `customer.read`, `account.read`, `payment.create` and `ledger.post`. Demo payments are on only when
`DEMO_PAYMENTS_ENABLED=true`. The pod accepts no connections from other pods (`networkPolicy.denyIngress`), so only
`kubectl port-forward` reaches the button.

You can also use the backoffice ("Create payment") or `scripts/send-demo-payment.sh <amount>`.

## Run it locally

```bash
pip install -r requirements.txt
KAFKA_BOOTSTRAP_SERVERS=localhost:9092 SCHEMA_REGISTRY_URL=http://localhost:8081 python main.py
pytest
```

## Controls

| Control                 | Effect                                                         |
|-------------------------|----------------------------------------------------------------|
| Speed                   | Changes the animation speed. The real time of each step stays. |
| Simple words, Technical | Changes the labels: plain words or service and event names.    |
| Pause (Space key)       | Stops all animations. Push again to continue.                  |
| Follow new payments     | Shows each new payment. Click a payment id to stop this.       |
| Replay (R key)          | Plays the selected payment again, without a new payment.       |
| W key                   | Changes between simple words and technical labels.             |
| Clear                   | Removes all payments from the page.                            |
| N key, L key            | Sends a normal payment or a large payment.                     |
