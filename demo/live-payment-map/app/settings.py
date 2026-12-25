import os
from dataclasses import dataclass, field

DEFAULT_TOPICS_BY_KEY = {
    "payment-created": "payment-created-events",
    "risk-assessment-requested": "risk.assessment.requested",
    "fraud-analysis-requested": "fraud.analysis.requested",
    "fraud-analysis-completed": "fraud.analysis.completed",
    "risk-assessment-completed": "risk.assessment.completed",
    "ledger-posting-requested": "ledger.posting.requested",
    "ledger-posting-completed": "ledger.posting.completed",
    "wallet-balance-changed": "ledger.wallet.balance.changed",
    "payment-snapshot-events": "payment-snapshot-events",
    "payment-completed": "payment-completed-events",
    "agent-manual-feedback": "agent.manual.feedback",
}


def topic_environment_variable_name(topic_key: str) -> str:
    return f"{topic_key.upper().replace('-', '_')}_TOPIC"


def resolve_topics_by_key() -> dict[str, str]:
    return {
        topic_key: os.getenv(topic_environment_variable_name(topic_key), default_topic)
        for topic_key, default_topic in DEFAULT_TOPICS_BY_KEY.items()
    }


@dataclass(frozen=True)
class Settings:
    port: int = int(os.getenv("PORT", "1010"))
    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    kafka_consumer_group: str = os.getenv("KAFKA_CONSUMER_GROUP", "live-payment-map-group")
    kafka_security_protocol: str = os.getenv("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT")
    kafka_sasl_mechanism: str = os.getenv("KAFKA_SASL_MECHANISM", "")
    kafka_sasl_username: str = os.getenv("KAFKA_SASL_USERNAME", "")
    kafka_sasl_password: str = os.getenv("KAFKA_SASL_PASSWORD", "")
    schema_registry_url: str = os.getenv("SCHEMA_REGISTRY_URL", "http://localhost:8081")
    subscriber_queue_size: int = int(os.getenv("SUBSCRIBER_QUEUE_SIZE", "1000"))
    heartbeat_interval_seconds: float = float(os.getenv("HEARTBEAT_INTERVAL_SECONDS", "15"))
    topics_by_key: dict[str, str] = field(default_factory=resolve_topics_by_key)
    demo_payments_enabled: bool = os.getenv("DEMO_PAYMENTS_ENABLED", "false").lower() == "true"
    keycloak_url: str = os.getenv("KEYCLOAK_URL", "http://keycloak:8180")
    service_client_id: str = os.getenv("SERVICE_CLIENT_ID", "live-payment-map")
    service_client_secret: str = os.getenv("SERVICE_CLIENT_SECRET", "")
    customer_service_url: str = os.getenv("CUSTOMER_SERVICE_URL", "http://localhost:5001/api/v1/customers")
    account_service_url: str = os.getenv("ACCOUNT_SERVICE_URL", "http://localhost:5002/api/v1/accounts")
    payment_service_url: str = os.getenv("PAYMENT_SERVICE_URL", "http://localhost:5003/api/v1/payments")
    ledger_service_url: str = os.getenv("LEDGER_SERVICE_URL", "http://localhost:5013/api/v1/ledger/postings")
    demo_customer_scan_limit: int = int(os.getenv("DEMO_CUSTOMER_SCAN_LIMIT", "300"))
    demo_wallet_cache_seconds: float = float(os.getenv("DEMO_WALLET_CACHE_SECONDS", "60"))

    def kafka_consumer_config(self) -> dict:
        consumer_config = {
            "bootstrap.servers": self.kafka_bootstrap_servers,
            "group.id": self.kafka_consumer_group,
            "auto.offset.reset": "latest",
            "enable.auto.commit": True,
        }
        if self.kafka_security_protocol.upper() != "PLAINTEXT":
            consumer_config.update({
                "security.protocol": self.kafka_security_protocol,
                "sasl.mechanisms": self.kafka_sasl_mechanism,
                "sasl.username": self.kafka_sasl_username,
                "sasl.password": self.kafka_sasl_password,
            })
        return consumer_config


settings = Settings()
