import asyncio
import json


class PaymentFlowBroadcaster:
    """Fans each payment flow step out to every connected browser; a slow browser loses its oldest steps, never blocks Kafka."""

    def __init__(self, subscriber_queue_size: int):
        self._subscriber_queue_size = subscriber_queue_size
        self._subscriber_queues: set[asyncio.Queue] = set()
        self._event_loop: asyncio.AbstractEventLoop | None = None

    def bind_event_loop(self, event_loop: asyncio.AbstractEventLoop):
        self._event_loop = event_loop

    def subscribe(self) -> asyncio.Queue:
        subscriber_queue = asyncio.Queue(maxsize=self._subscriber_queue_size)
        self._subscriber_queues.add(subscriber_queue)
        return subscriber_queue

    def unsubscribe(self, subscriber_queue: asyncio.Queue):
        self._subscriber_queues.discard(subscriber_queue)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscriber_queues)

    def publish_from_thread(self, payment_flow_step: dict):
        if self._event_loop is not None:
            self._event_loop.call_soon_threadsafe(self.publish, json.dumps(payment_flow_step))

    def publish(self, serialized_payment_flow_step: str):
        for subscriber_queue in self._subscriber_queues:
            if subscriber_queue.full():
                subscriber_queue.get_nowait()
            subscriber_queue.put_nowait(serialized_payment_flow_step)
