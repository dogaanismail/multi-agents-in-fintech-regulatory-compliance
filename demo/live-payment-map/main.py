import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.demo_payment_service import DemoPaymentScenario, DemoPaymentService, DemoPaymentUnavailableException
from app.payment_flow_broadcaster import PaymentFlowBroadcaster
from app.payment_flow_listener import PaymentFlowListener
from app.service_token import SERVICE_TOKEN_PATH, ServiceTokenAuth, ServiceTokenProvider
from app.settings import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)

STATIC_DIRECTORY = Path(__file__).parent / "static"

payment_flow_broadcaster = PaymentFlowBroadcaster(settings.subscriber_queue_size)
demo_payment_service: DemoPaymentService | None = None


class DemoPaymentRequest(BaseModel):
    scenario: DemoPaymentScenario = DemoPaymentScenario.RANDOM


def create_demo_payment_service(http_client: httpx.AsyncClient) -> DemoPaymentService:
    return DemoPaymentService(
        http_client=http_client,
        customer_service_url=settings.customer_service_url,
        account_service_url=settings.account_service_url,
        payment_service_url=settings.payment_service_url,
        ledger_service_url=settings.ledger_service_url,
        customer_scan_limit=settings.demo_customer_scan_limit,
        wallet_cache_seconds=settings.demo_wallet_cache_seconds)


def create_service_http_client() -> httpx.AsyncClient:
    service_token_provider = ServiceTokenProvider(
        token_url=settings.keycloak_url + SERVICE_TOKEN_PATH,
        client_id=settings.service_client_id,
        client_secret=settings.service_client_secret)
    return httpx.AsyncClient(auth=ServiceTokenAuth(service_token_provider), timeout=15.0)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global demo_payment_service
    payment_flow_broadcaster.bind_event_loop(asyncio.get_running_loop())
    payment_flow_listener = PaymentFlowListener(settings, payment_flow_broadcaster)
    payment_flow_listener.start()
    service_http_client = create_service_http_client() if settings.demo_payments_enabled else None
    if service_http_client is not None:
        demo_payment_service = create_demo_payment_service(service_http_client)
    yield
    payment_flow_listener.stop()
    if service_http_client is not None:
        await service_http_client.aclose()


app = FastAPI(title="Live Payment Map", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIRECTORY), name="static")


@app.middleware("http")
async def revalidate_page_files(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/")
async def index():
    return FileResponse(STATIC_DIRECTORY / "index.html")


@app.get("/api/v1/health")
async def health():
    return {"status": "UP", "subscribers": payment_flow_broadcaster.subscriber_count}


@app.get("/api/v1/demo-payments/settings")
async def demo_payment_settings():
    return {"enabled": demo_payment_service is not None}


@app.post("/api/v1/demo-payments", status_code=201)
async def send_demo_payment(demo_payment_request: DemoPaymentRequest):
    if demo_payment_service is None:
        raise HTTPException(status_code=404, detail="Demo payments are switched off")
    try:
        demo_payment_result = await demo_payment_service.send_demo_payment(demo_payment_request.scenario)
    except DemoPaymentUnavailableException as unavailable_exception:
        raise HTTPException(status_code=409, detail=str(unavailable_exception))
    except httpx.HTTPError as http_error:
        logger.exception("Demo payment failed")
        raise HTTPException(status_code=502, detail=f"A bank service refused the demo payment: {http_error}")
    return {
        "paymentId": demo_payment_result.payment_id,
        "scenario": demo_payment_result.scenario.value,
        "amount": str(demo_payment_result.amount),
        "currency": demo_payment_result.currency,
        "sourceAccountId": demo_payment_result.source_account_id,
        "destinationAccountId": demo_payment_result.destination_account_id,
        "toppedUpAmount": None if demo_payment_result.topped_up_amount is None else str(
            demo_payment_result.topped_up_amount),
    }


@app.get("/api/v1/payment-flow-steps/stream")
async def stream_payment_flow_steps(request: Request):
    subscriber_queue = payment_flow_broadcaster.subscribe()

    async def server_sent_events():
        try:
            yield "retry: 2000\n\n"
            while not await request.is_disconnected():
                try:
                    serialized_payment_flow_step = await asyncio.wait_for(
                        subscriber_queue.get(),
                        timeout=settings.heartbeat_interval_seconds)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                yield f"data: {serialized_payment_flow_step}\n\n"
        finally:
            payment_flow_broadcaster.unsubscribe(subscriber_queue)

    return StreamingResponse(
        server_sent_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=settings.port)
