#!/usr/bin/env bash
set -euo pipefail

AMOUNT="${1:-120.00}"
CURRENCY="${CURRENCY:-USD}"
CONTEXT="kind-banksolution"
KEYCLOAK_LOCAL_PORT=18180
PAYMENT_SERVICE_LOCAL_PORT=15003

kubectl_banking() {
    kubectl --context "$CONTEXT" --namespace banking "$@"
}

query_account_database() {
    kubectl_banking exec bank-postgres-1 --container postgres -- \
        psql --dbname account_service_db --no-align --tuples-only --field-separator ' ' --command "$1"
}

read -r SOURCE_ACCOUNT_ID CUSTOMER_ID < <(query_account_database "
    select a.id, a.customer_id from account a join account_wallet w on w.account_id = a.id
    where w.currency = '$CURRENCY' and w.deleted_at is null
    order by w.available_balance desc limit 1")
read -r DESTINATION_ACCOUNT_ID < <(query_account_database "
    select a.id from account a join account_wallet w on w.account_id = a.id
    where w.currency = '$CURRENCY' and w.deleted_at is null and a.id <> '$SOURCE_ACCOUNT_ID'
    order by w.available_balance desc limit 1")

kubectl --context "$CONTEXT" --namespace platform port-forward svc/keycloak "$KEYCLOAK_LOCAL_PORT:8180" >/dev/null 2>&1 &
KEYCLOAK_PORT_FORWARD=$!
kubectl_banking port-forward svc/payment-service "$PAYMENT_SERVICE_LOCAL_PORT:5003" >/dev/null 2>&1 &
PAYMENT_SERVICE_PORT_FORWARD=$!
trap 'kill $KEYCLOAK_PORT_FORWARD $PAYMENT_SERVICE_PORT_FORWARD 2>/dev/null' EXIT
sleep 3

CLIENT_SECRET=$(kubectl_banking get secret mobile-gateway-keycloak-client --output jsonpath='{.data.client-secret}' | base64 --decode)
ACCESS_TOKEN=$(curl --silent --fail \
    --header "Host: keycloak:8180" \
    --data grant_type=client_credentials \
    --data client_id=mobile-gateway \
    --data "client_secret=$CLIENT_SECRET" \
    "http://localhost:$KEYCLOAK_LOCAL_PORT/realms/bank-internal/protocol/openid-connect/token" |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])')

echo "Sending $AMOUNT $CURRENCY from $SOURCE_ACCOUNT_ID to $DESTINATION_ACCOUNT_ID"
curl --silent --show-error --write-out "\nHTTP %{http_code}\n" \
    --request POST "http://localhost:$PAYMENT_SERVICE_LOCAL_PORT/api/v1/payments/request" \
    --header "Authorization: Bearer $ACCESS_TOKEN" \
    --header "Content-Type: application/json" \
    --header "Idempotency-Key: $(uuidgen)" \
    --data "{
        \"customerId\": \"$CUSTOMER_ID\",
        \"sourceAccountId\": \"$SOURCE_ACCOUNT_ID\",
        \"destinationAccountId\": \"$DESTINATION_ACCOUNT_ID\",
        \"amount\": $AMOUNT,
        \"fromCurrency\": \"$CURRENCY\",
        \"toCurrency\": \"$CURRENCY\",
        \"paymentType\": \"TRANSFER_OUT\",
        \"description\": \"Live payment map demo\"
    }"
