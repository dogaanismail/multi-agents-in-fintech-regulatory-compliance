import logging
import time
from threading import Thread
from typing import Optional

from confluent_kafka import OFFSET_END, Consumer, KafkaError
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer
from confluent_kafka.serialization import MessageField, SerializationContext

from app.payment_flow_broadcaster import PaymentFlowBroadcaster
from app.payment_flow_steps import PaymentFlowStepMapper
from app.settings import Settings

logger = logging.getLogger(__name__)


def extract_trace_id(kafka_headers: Optional[list[tuple[str, bytes]]]) -> Optional[str]:
    for header_name, header_value in kafka_headers or []:
        if header_name == "traceparent" and header_value:
            traceparent_parts = header_value.decode("utf-8", errors="ignore").split("-")
            if len(traceparent_parts) == 4:
                return traceparent_parts[1]
    return None


def seek_to_latest_offsets(consumer: Consumer, assigned_partitions: list):
    for assigned_partition in assigned_partitions:
        assigned_partition.offset = OFFSET_END
    consumer.assign(assigned_partitions)


class PaymentFlowListener:
    """A read-only observer: it owns no state, so a message it cannot read is logged and skipped, not dead-lettered."""

    def __init__(self, settings: Settings, broadcaster: PaymentFlowBroadcaster):
        self._settings = settings
        self._broadcaster = broadcaster
        self._payment_flow_step_mapper = PaymentFlowStepMapper(settings.topics_by_key)
        self._avro_deserializer = AvroDeserializer(SchemaRegistryClient({"url": settings.schema_registry_url}))
        self._consumer = Consumer(settings.kafka_consumer_config())
        self._running = False
        self._thread: Optional[Thread] = None

    def start(self):
        topics = list(self._settings.topics_by_key.values())
        self._consumer.subscribe(topics, on_assign=seek_to_latest_offsets)
        self._running = True
        self._thread = Thread(target=self._consume_loop, name="payment-flow-listener", daemon=True)
        self._thread.start()
        logger.info("Listening to %d topics: %s", len(topics), ", ".join(topics))

    def stop(self):
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _consume_loop(self):
        while self._running:
            kafka_message = self._consumer.poll(timeout=1.0)
            if kafka_message is None:
                continue
            if kafka_message.error():
                if kafka_message.error().code() != KafkaError._PARTITION_EOF:
                    logger.error("Kafka error: %s", kafka_message.error())
                continue
            self._handle_message(kafka_message)
        self._consumer.close()

    def _handle_message(self, kafka_message):
        try:
            event = self._avro_deserializer(
                kafka_message.value(),
                SerializationContext(kafka_message.topic(), MessageField.VALUE))
            payment_flow_step = self._payment_flow_step_mapper.to_payment_flow_step(
                kafka_message.topic(),
                event,
                extract_trace_id(kafka_message.headers()),
                int(time.time() * 1000))
        except Exception:
            logger.exception(
                "Skipped unreadable message at %s [%d] offset %d",
                kafka_message.topic(), kafka_message.partition(), kafka_message.offset())
            return
        if payment_flow_step is not None:
            self._broadcaster.publish_from_thread(payment_flow_step)
