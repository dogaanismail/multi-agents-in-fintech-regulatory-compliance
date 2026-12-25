from app.payment_flow_listener import extract_trace_id
from app.payment_flow_steps import PaymentFlowStepMapper
from app.settings import DEFAULT_TOPICS_BY_KEY, topic_environment_variable_name

PAYMENT_ID = "7f1c2a3b-0000-4000-8000-000000000001"
SOURCE_ACCOUNT_ID = "a0000000-0000-4000-8000-000000000001"
DESTINATION_ACCOUNT_ID = "b0000000-0000-4000-8000-000000000002"
RECEIVED_AT_MS = 1_760_000_000_000


def create_payment_flow_step_mapper() -> PaymentFlowStepMapper:
    return PaymentFlowStepMapper(DEFAULT_TOPICS_BY_KEY)


def create_payment_created_event() -> dict:
    return {
        "eventId": "event-1",
        "paymentId": PAYMENT_ID,
        "timestamp": RECEIVED_AT_MS,
        "customerId": "customer-1",
        "paymentType": "TRANSFER_OUT",
        "paymentScheme": "INTERNAL_TRANSFER",
        "fixedSide": "SELL",
        "isCrossBorderPayment": False,
        "sourceAccountId": SOURCE_ACCOUNT_ID,
        "destinationAccountId": DESTINATION_ACCOUNT_ID,
        "amount": "250.00",
        "fromCurrency": "GBP",
        "toCurrency": "GBP",
        "convertedAmount": "250.00",
        "appliedExchangeRate": None,
        "description": "Rent",
    }


def create_agent_observation(agent_name: str, probability: float, feature_contributions) -> dict:
    return {
        "agentName": agent_name,
        "isSuspicious": probability > 0.5,
        "probability": probability,
        "riskScore": probability * 100,
        "confidence": "HIGH",
        "responseTimeMs": 12.5,
        "featureContributions": feature_contributions,
        "shapBaseValue": None,
    }


def create_feature_contribution(feature: str) -> dict:
    return {"feature": feature, "value": "1", "shapValue": 0.4, "direction": "INCREASES_RISK"}


def create_fraud_analysis_completed_event() -> dict:
    return {
        "riskCheckRequestId": "risk-check-1",
        "paymentId": PAYMENT_ID,
        "action": "REVIEW",
        "confidence": 0.82,
        "maddpgQValue": 0.1,
        "transactionAgentObservation": create_agent_observation(
            "transaction_pattern", 0.9, [create_feature_contribution(f"feature_{index}") for index in range(5)]),
        "customerAgentObservation": create_agent_observation("customer_risk", 0.2, None),
        "networkAgentObservation": create_agent_observation("network_analysis", 0.4, []),
        "agentContributions": {"transaction_pattern": 0.6, "customer_risk": 0.3},
        "processingTimeMs": 41.0,
        "timestamp": RECEIVED_AT_MS,
        "mode": "inference",
    }


def create_ledger_posting_requested_event(customer_account_id: str) -> dict:
    return {
        "eventId": "event-2",
        "clientTransactionId": PAYMENT_ID,
        "postingInstructionType": "INTERNAL_TRANSFER_AUTHORISATION",
        "amount": "250.00",
        "currency": "GBP",
        "buyAmount": None,
        "buyCurrency": None,
        "customerAccountId": customer_account_id,
        "counterpartyCustomerAccountId": None,
        "internalAccountType": None,
        "timestamp": RECEIVED_AT_MS,
    }


def create_wallet_balance_changed_event(customer_account_id: str) -> dict:
    return {
        "eventId": "event-3",
        "ledgerAccountId": "ledger-account-1",
        "customerAccountId": customer_account_id,
        "currency": "GBP",
        "postedBalance": "1000.00",
        "availableBalance": "750.00",
        "pendingDebits": "250.00",
        "pendingCredits": "0",
        "timestamp": RECEIVED_AT_MS,
    }


def to_step(mapper: PaymentFlowStepMapper, topic_key: str, event: dict):
    return mapper.to_payment_flow_step(DEFAULT_TOPICS_BY_KEY[topic_key], event, "trace-1", RECEIVED_AT_MS)


def test_should_describe_payment_created_as_payment_service_to_payment_engine():
    payment_flow_step = to_step(create_payment_flow_step_mapper(), "payment-created", create_payment_created_event())

    assert payment_flow_step["paymentId"] == PAYMENT_ID
    assert payment_flow_step["producer"] == "payment-service"
    assert payment_flow_step["consumers"] == ["payment-engine-service"]
    assert payment_flow_step["kind"] == "payment-created"
    assert payment_flow_step["topic"] == DEFAULT_TOPICS_BY_KEY["payment-created"]
    assert payment_flow_step["traceId"] == "trace-1"
    assert payment_flow_step["details"]["amount"] == "250.00"


def test_should_give_one_verdict_per_agent_with_at_most_three_factors():
    payment_flow_step = to_step(
        create_payment_flow_step_mapper(), "fraud-analysis-completed", create_fraud_analysis_completed_event())

    agent_verdicts = payment_flow_step["details"]["agentVerdicts"]
    assert [agent_verdict["agent"] for agent_verdict in agent_verdicts] == [
        "transaction-pattern-agent", "customer-risk-agent", "network-analysis-agent"]
    assert [len(agent_verdict["topFactors"]) for agent_verdict in agent_verdicts] == [3, 0, 0]
    assert [agent_verdict["contribution"] for agent_verdict in agent_verdicts] == [0.6, 0.3, None]
    assert payment_flow_step["details"]["action"] == "REVIEW"


def test_should_link_wallet_balance_change_to_the_payment_that_touched_the_account():
    mapper = create_payment_flow_step_mapper()
    to_step(mapper, "payment-created", create_payment_created_event())

    payment_flow_step = to_step(
        mapper, "wallet-balance-changed", create_wallet_balance_changed_event(DESTINATION_ACCOUNT_ID))

    assert payment_flow_step["paymentId"] == PAYMENT_ID
    assert payment_flow_step["consumers"] == ["account-service"]


def test_should_link_wallet_balance_change_through_a_ledger_posting():
    mapper = create_payment_flow_step_mapper()
    to_step(mapper, "ledger-posting-requested", create_ledger_posting_requested_event(SOURCE_ACCOUNT_ID))

    payment_flow_step = to_step(mapper, "wallet-balance-changed",
                                create_wallet_balance_changed_event(SOURCE_ACCOUNT_ID))

    assert payment_flow_step["paymentId"] == PAYMENT_ID


def test_should_leave_wallet_balance_change_unlinked_for_an_unknown_account():
    payment_flow_step = to_step(
        create_payment_flow_step_mapper(), "wallet-balance-changed", create_wallet_balance_changed_event("unknown"))

    assert payment_flow_step["paymentId"] is None


def test_should_forget_the_oldest_account_beyond_the_limit():
    mapper = PaymentFlowStepMapper(DEFAULT_TOPICS_BY_KEY, remembered_account_limit=1)
    to_step(mapper, "payment-created", create_payment_created_event())

    payment_flow_step = to_step(mapper, "wallet-balance-changed",
                                create_wallet_balance_changed_event(SOURCE_ACCOUNT_ID))

    assert payment_flow_step["paymentId"] is None


def test_should_ignore_a_topic_it_does_not_know():
    payment_flow_step = create_payment_flow_step_mapper().to_payment_flow_step(
        "unknown-topic", {}, None, RECEIVED_AT_MS)

    assert payment_flow_step is None


def test_should_read_the_trace_id_from_the_traceparent_header():
    kafka_headers = [("traceparent", b"00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01")]

    assert extract_trace_id(kafka_headers) == "4bf92f3577b34da6a3ce929d0e0e4736"


def test_should_return_no_trace_id_without_a_traceparent_header():
    assert extract_trace_id(None) is None
    assert extract_trace_id([("other", b"value")]) is None


def test_should_name_topic_environment_variables_like_the_helm_library():
    assert topic_environment_variable_name("payment-created") == "PAYMENT_CREATED_TOPIC"
    assert topic_environment_variable_name("payment-snapshot-events") == "PAYMENT_SNAPSHOT_EVENTS_TOPIC"
