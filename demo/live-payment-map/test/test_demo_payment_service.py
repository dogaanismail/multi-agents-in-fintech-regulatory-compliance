import json
import random
from decimal import Decimal

import httpx
import pytest

from app.demo_payment_service import (
    AMOUNT_RANGES_BY_SCENARIO,
    DemoPaymentScenario,
    DemoPaymentService,
    DemoPaymentUnavailableException,
    DemoWallet,
    pick_random_amount,
    pick_source_and_destination,
    resolve_scenario,
    to_demo_wallets,
)

CUSTOMER_SERVICE_URL = "http://customer-service/api/v1/customers"
ACCOUNT_SERVICE_URL = "http://account-service/api/v1/accounts"
PAYMENT_SERVICE_URL = "http://payment-service/api/v1/payments"
LEDGER_SERVICE_URL = "http://ledger-service/api/v1/ledger/postings"
RICH_ACCOUNT_ID = "account-rich"
POOR_ACCOUNT_ID = "account-poor"
PAYMENT_ID = "payment-1"


def create_wallet_response(currency: str, available_balance: str, wallet_status: str = "ACTIVE") -> dict:
    return {"currency": currency, "availableBalance": available_balance, "walletStatus": wallet_status}


def create_account_response(account_id: str, customer_id: str, wallets: list[dict],
                            account_status: str = "ACTIVE") -> dict:
    return {"id": account_id, "customerId": customer_id, "accountStatus": account_status, "wallets": wallets}


def create_demo_wallet(account_id: str, currency: str, available_balance: str) -> DemoWallet:
    return DemoWallet(account_id, f"customer-of-{account_id}", currency, Decimal(available_balance))


class FakeBankServices:

    def __init__(self, rich_balance: str):
        self.accounts_by_customer_id = {
            "customer-rich": [create_account_response(RICH_ACCOUNT_ID, "customer-rich",
                                                      [create_wallet_response("USD", rich_balance)])],
            "customer-poor": [
                create_account_response(POOR_ACCOUNT_ID, "customer-poor", [create_wallet_response("USD", "0")])],
        }
        self.ledger_postings: list[dict] = []
        self.payment_requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith(CUSTOMER_SERVICE_URL):
            return httpx.Response(200, json={
                "content": [{"id": customer_id} for customer_id in self.accounts_by_customer_id]})
        if url.startswith(f"{ACCOUNT_SERVICE_URL}/customer/"):
            return httpx.Response(200, json=self.accounts_by_customer_id[url.rsplit("/", 1)[1]])
        if url == LEDGER_SERVICE_URL:
            self.ledger_postings.append(json.loads(request.content))
            return httpx.Response(201, json={})
        if url == f"{PAYMENT_SERVICE_URL}/request":
            self.payment_requests.append(request)
            return httpx.Response(201, json={"id": PAYMENT_ID})
        return httpx.Response(404)


def create_demo_payment_service(fake_bank_services: FakeBankServices) -> DemoPaymentService:
    return DemoPaymentService(
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake_bank_services.handle)),
        customer_service_url=CUSTOMER_SERVICE_URL,
        account_service_url=ACCOUNT_SERVICE_URL,
        payment_service_url=PAYMENT_SERVICE_URL,
        ledger_service_url=LEDGER_SERVICE_URL,
        customer_scan_limit=300,
        wallet_cache_seconds=60,
        random_generator=random.Random(7))


def test_should_keep_only_active_wallets_of_active_accounts():
    account_responses = [
        create_account_response("a1", "c1",
                                [create_wallet_response("USD", "10"), create_wallet_response("EUR", "5", "FROZEN")]),
        create_account_response("a2", "c2", [create_wallet_response("USD", "20")], account_status="CLOSED"),
        create_account_response("a3", "c3", None),
    ]

    assert to_demo_wallets(account_responses) == [DemoWallet("a1", "c1", "USD", Decimal("10"))]


def test_should_pay_between_two_different_accounts_in_the_richest_currency():
    demo_wallets = [
        create_demo_wallet("a1", "USD", "900"),
        create_demo_wallet("a2", "USD", "10"),
        create_demo_wallet("a3", "EUR", "100"),
        create_demo_wallet("a4", "EUR", "50"),
        create_demo_wallet("a5", "GBP", "99999"),
    ]

    for seed in range(20):
        source_wallet, destination_wallet = pick_source_and_destination(demo_wallets, random.Random(seed))
        assert source_wallet.currency == destination_wallet.currency == "USD"
        assert source_wallet.account_id != destination_wallet.account_id


def test_should_refuse_when_no_currency_has_two_accounts():
    demo_wallets = [create_demo_wallet("a1", "USD", "900"), create_demo_wallet("a2", "EUR", "900")]

    with pytest.raises(DemoPaymentUnavailableException):
        pick_source_and_destination(demo_wallets, random.Random(1))


def test_should_pick_amounts_inside_the_scenario_range():
    for scenario, (minimum_amount, maximum_amount) in AMOUNT_RANGES_BY_SCENARIO.items():
        amounts = [pick_random_amount(scenario, random.Random(seed)) for seed in range(50)]
        assert amounts == [amount.quantize(Decimal("0.01")) for amount in amounts]
        assert all(minimum_amount <= amount <= maximum_amount for amount in amounts)


def test_should_resolve_random_to_both_concrete_scenarios():
    resolved_scenarios = {resolve_scenario(DemoPaymentScenario.RANDOM, random.Random(seed)) for seed in range(50)}

    assert resolved_scenarios == {DemoPaymentScenario.NORMAL, DemoPaymentScenario.LARGE}
    assert resolve_scenario(DemoPaymentScenario.LARGE, random.Random(1)) == DemoPaymentScenario.LARGE


async def test_should_send_a_transfer_from_the_funded_account_without_a_top_up():
    fake_bank_services = FakeBankServices(rich_balance="1000000")

    demo_payment_result = await create_demo_payment_service(fake_bank_services).send_demo_payment(
        DemoPaymentScenario.NORMAL)

    payment_request = fake_bank_services.payment_requests[0]
    payment_body = json.loads(payment_request.content)
    assert demo_payment_result.payment_id == PAYMENT_ID
    assert demo_payment_result.topped_up_amount is None
    assert fake_bank_services.ledger_postings == []
    assert payment_body["paymentType"] == "TRANSFER_OUT"
    assert payment_body["fromCurrency"] == payment_body["toCurrency"] == "USD"
    assert payment_body["sourceAccountId"] != payment_body["destinationAccountId"]
    assert payment_request.headers["Idempotency-Key"]


async def test_should_top_up_the_source_before_a_payment_it_cannot_cover():
    fake_bank_services = FakeBankServices(rich_balance="1")

    demo_payment_result = await create_demo_payment_service(fake_bank_services).send_demo_payment(
        DemoPaymentScenario.LARGE)

    top_up = fake_bank_services.ledger_postings[0]["inboundHardSettlement"]
    payment_body = json.loads(fake_bank_services.payment_requests[0].content)
    assert top_up["customerAccountId"] == payment_body["sourceAccountId"]
    assert Decimal(top_up["amount"]) == demo_payment_result.topped_up_amount
    assert Decimal(top_up["amount"]) > demo_payment_result.amount
