import asyncio
import random
import time
import uuid
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum

import httpx

CUSTOMER_PAGE_SIZE = 100
ACCOUNT_LOOKUP_CONCURRENCY = 10
TOP_UP_MULTIPLIER = Decimal(5)
LARGE_PAYMENT_SHARE_IN_RANDOM = 0.25


class DemoPaymentScenario(str, Enum):
    NORMAL = "normal"
    LARGE = "large"
    RANDOM = "random"


AMOUNT_RANGES_BY_SCENARIO = {
    DemoPaymentScenario.NORMAL: (Decimal("15"), Decimal("400")),
    DemoPaymentScenario.LARGE: (Decimal("6000"), Decimal("12000")),
}


class DemoPaymentUnavailableException(Exception):
    pass


@dataclass(frozen=True)
class DemoWallet:
    account_id: str
    customer_id: str
    currency: str
    available_balance: Decimal


@dataclass(frozen=True)
class DemoPaymentResult:
    payment_id: str
    scenario: DemoPaymentScenario
    amount: Decimal
    currency: str
    source_account_id: str
    destination_account_id: str
    topped_up_amount: Decimal | None


def to_demo_wallets(account_responses: list[dict]) -> list[DemoWallet]:
    return [
        DemoWallet(
            account_id=account_response["id"],
            customer_id=account_response["customerId"],
            currency=wallet_response["currency"],
            available_balance=Decimal(str(wallet_response["availableBalance"])))
        for account_response in account_responses
        if account_response["accountStatus"] == "ACTIVE"
        for wallet_response in account_response.get("wallets") or []
        if wallet_response["walletStatus"] == "ACTIVE"
    ]


def resolve_scenario(scenario: DemoPaymentScenario, random_generator: random.Random) -> DemoPaymentScenario:
    if scenario != DemoPaymentScenario.RANDOM:
        return scenario
    if random_generator.random() < LARGE_PAYMENT_SHARE_IN_RANDOM:
        return DemoPaymentScenario.LARGE
    return DemoPaymentScenario.NORMAL


def pick_random_amount(scenario: DemoPaymentScenario, random_generator: random.Random) -> Decimal:
    minimum_amount, maximum_amount = AMOUNT_RANGES_BY_SCENARIO[scenario]
    random_amount = Decimal(str(random_generator.uniform(float(minimum_amount), float(maximum_amount))))
    return random_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def pick_source_and_destination(
        demo_wallets: list[DemoWallet],
        random_generator: random.Random) -> tuple[DemoWallet, DemoWallet]:
    wallets_by_currency: dict[str, list[DemoWallet]] = {}
    for demo_wallet in demo_wallets:
        wallets_by_currency.setdefault(demo_wallet.currency, []).append(demo_wallet)
    payable_currencies = [
        currency for currency, currency_wallets in wallets_by_currency.items()
        if len({currency_wallet.account_id for currency_wallet in currency_wallets}) >= 2
    ]
    if not payable_currencies:
        raise DemoPaymentUnavailableException("No currency has wallets on two different accounts")
    richest_currency = max(
        payable_currencies,
        key=lambda currency: max(
            currency_wallet.available_balance for currency_wallet in wallets_by_currency[currency]))
    currency_wallets = sorted(
        wallets_by_currency[richest_currency],
        key=lambda currency_wallet: currency_wallet.available_balance,
        reverse=True)
    source_wallet = random_generator.choice(currency_wallets[:3])
    destination_wallet = random_generator.choice([
        currency_wallet for currency_wallet in currency_wallets
        if currency_wallet.account_id != source_wallet.account_id
    ])
    return source_wallet, destination_wallet


class DemoPaymentService:
    """Sends real payments through payment-service, so the live map has something to show without a person typing."""

    def __init__(
            self,
            http_client: httpx.AsyncClient,
            customer_service_url: str,
            account_service_url: str,
            payment_service_url: str,
            ledger_service_url: str,
            customer_scan_limit: int,
            wallet_cache_seconds: float,
            random_generator: random.Random | None = None):

        self._http_client = http_client
        self._customer_service_url = customer_service_url
        self._account_service_url = account_service_url
        self._payment_service_url = payment_service_url
        self._ledger_service_url = ledger_service_url
        self._customer_scan_limit = customer_scan_limit
        self._wallet_cache_seconds = wallet_cache_seconds
        self._random_generator = random_generator or random.Random()
        self._cached_demo_wallets: list[DemoWallet] = []
        self._wallets_cached_at = 0.0

    async def send_demo_payment(self, requested_scenario: DemoPaymentScenario) -> DemoPaymentResult:
        scenario = resolve_scenario(requested_scenario, self._random_generator)
        amount = pick_random_amount(scenario, self._random_generator)
        source_wallet, destination_wallet = pick_source_and_destination(
            await self._find_demo_wallets(),
            self._random_generator)
        topped_up_amount = None
        if source_wallet.available_balance < amount:
            topped_up_amount = (amount * TOP_UP_MULTIPLIER).quantize(Decimal("0.01"))
            await self._top_up_wallet(source_wallet, topped_up_amount)
        payment_id = await self._create_payment(source_wallet, destination_wallet, amount, scenario)
        self._wallets_cached_at = 0.0
        return DemoPaymentResult(
            payment_id=payment_id,
            scenario=scenario,
            amount=amount,
            currency=source_wallet.currency,
            source_account_id=source_wallet.account_id,
            destination_account_id=destination_wallet.account_id,
            topped_up_amount=topped_up_amount)

    async def _find_demo_wallets(self) -> list[DemoWallet]:
        if self._cached_demo_wallets and time.monotonic() - self._wallets_cached_at < self._wallet_cache_seconds:
            return self._cached_demo_wallets
        customer_ids = await self._find_customer_ids()
        lookup_limiter = asyncio.Semaphore(ACCOUNT_LOOKUP_CONCURRENCY)

        async def find_customer_accounts(customer_id: str) -> list[dict]:
            async with lookup_limiter:
                response = await self._http_client.get(f"{self._account_service_url}/customer/{customer_id}")
                response.raise_for_status()
                return response.json()

        account_responses_per_customer = await asyncio.gather(*map(find_customer_accounts, customer_ids))
        self._cached_demo_wallets = to_demo_wallets(
            [account_response for account_responses in account_responses_per_customer for account_response in
             account_responses])
        self._wallets_cached_at = time.monotonic()
        return self._cached_demo_wallets

    async def _find_customer_ids(self) -> list[str]:
        customer_ids: list[str] = []
        page_number = 0
        while len(customer_ids) < self._customer_scan_limit:
            response = await self._http_client.get(
                self._customer_service_url,
                params={"page": page_number, "size": CUSTOMER_PAGE_SIZE})
            response.raise_for_status()
            customer_page = response.json()
            customer_ids.extend(customer["id"] for customer in customer_page["content"])
            if len(customer_page["content"]) < CUSTOMER_PAGE_SIZE:
                break
            page_number += 1
        return customer_ids[:self._customer_scan_limit]

    async def _top_up_wallet(self, demo_wallet: DemoWallet, top_up_amount: Decimal):
        response = await self._http_client.post(self._ledger_service_url, json={
            "clientTransactionId": str(uuid.uuid4()),
            "inboundHardSettlement": {
                "customerAccountId": demo_wallet.account_id,
                "amount": str(top_up_amount),
                "currency": demo_wallet.currency,
            },
        })
        response.raise_for_status()

    async def _create_payment(
            self,
            source_wallet: DemoWallet,
            destination_wallet: DemoWallet,
            amount: Decimal,
            scenario: DemoPaymentScenario) -> str:

        response = await self._http_client.post(
            f"{self._payment_service_url}/request",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            json={
                "customerId": source_wallet.customer_id,
                "sourceAccountId": source_wallet.account_id,
                "destinationAccountId": destination_wallet.account_id,
                "amount": str(amount),
                "fromCurrency": source_wallet.currency,
                "toCurrency": source_wallet.currency,
                "paymentType": "TRANSFER_OUT",
                "description": f"Live payment map demo ({scenario.value})",
            })
        response.raise_for_status()
        return response.json()["id"]
