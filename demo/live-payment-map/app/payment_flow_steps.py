from collections import OrderedDict
from typing import Any, Callable, Optional

AGENT_OBSERVATION_FIELDS_BY_NODE = {
    "transaction-pattern-agent": "transactionAgentObservation",
    "customer-risk-agent": "customerAgentObservation",
    "network-analysis-agent": "networkAgentObservation",
}

TOP_FACTOR_COUNT = 3


def to_top_factors(feature_contributions: Optional[list[dict]]) -> list[dict]:
    return [
        {
            "feature": feature_contribution["feature"],
            "value": feature_contribution["value"],
            "direction": feature_contribution["direction"],
        }
        for feature_contribution in (feature_contributions or [])[:TOP_FACTOR_COUNT]
    ]


def to_agent_verdicts(fraud_analysis_completed_event: dict) -> list[dict]:
    agent_verdicts = []
    for agent_node, observation_field in AGENT_OBSERVATION_FIELDS_BY_NODE.items():
        agent_observation = fraud_analysis_completed_event[observation_field]
        agent_verdicts.append({
            "agent": agent_node,
            "isSuspicious": agent_observation["isSuspicious"],
            "probability": agent_observation["probability"],
            "riskScore": agent_observation["riskScore"],
            "confidence": agent_observation["confidence"],
            "responseTimeMs": agent_observation["responseTimeMs"],
            "contribution": fraud_analysis_completed_event["agentContributions"].get(agent_observation["agentName"]),
            "topFactors": to_top_factors(agent_observation.get("featureContributions")),
        })
    return agent_verdicts


class PaymentFlowStepMapper:
    """Wallet balance events carry only an account id, so the mapper remembers which payment last touched each account."""

    def __init__(self, topics_by_key: dict[str, str], remembered_account_limit: int = 2000):
        self._topic_keys_by_topic = {topic: topic_key for topic_key, topic in topics_by_key.items()}
        self._payment_ids_by_account_id: OrderedDict[str, str] = OrderedDict()
        self._remembered_account_limit = remembered_account_limit
        self._step_builders_by_topic_key: dict[str, Callable[[dict], dict]] = {
            "payment-created": self._payment_created_step,
            "risk-assessment-requested": self._risk_assessment_requested_step,
            "fraud-analysis-requested": self._fraud_analysis_requested_step,
            "fraud-analysis-completed": self._fraud_analysis_completed_step,
            "risk-assessment-completed": self._risk_assessment_completed_step,
            "ledger-posting-requested": self._ledger_posting_requested_step,
            "ledger-posting-completed": self._ledger_posting_completed_step,
            "wallet-balance-changed": self._wallet_balance_changed_step,
            "payment-snapshot-events": self._payment_snapshot_step,
            "payment-completed": self._payment_completed_step,
            "agent-manual-feedback": self._agent_manual_feedback_step,
        }

    def to_payment_flow_step(
            self,
            topic: str,
            event: dict,
            trace_id: Optional[str],
            received_at_ms: int) -> Optional[dict]:

        topic_key = self._topic_keys_by_topic.get(topic)
        if topic_key is None:
            return None
        payment_flow_step = self._step_builders_by_topic_key[topic_key](event)
        payment_flow_step.update({
            "kind": topic_key,
            "topic": topic,
            "traceId": trace_id,
            "receivedAt": received_at_ms,
        })
        return payment_flow_step

    def _remember_account(self, account_id: Optional[str], payment_id: str):
        if not account_id:
            return
        self._payment_ids_by_account_id[account_id] = payment_id
        self._payment_ids_by_account_id.move_to_end(account_id)
        while len(self._payment_ids_by_account_id) > self._remembered_account_limit:
            self._payment_ids_by_account_id.popitem(last=False)

    @staticmethod
    def _create_step(
            payment_id: Optional[str],
            producer: str,
            consumers: list[str],
            occurred_at_ms: Optional[int],
            details: dict[str, Any]) -> dict:

        return {
            "paymentId": payment_id,
            "producer": producer,
            "consumers": consumers,
            "occurredAt": occurred_at_ms,
            "details": details,
        }

    def _payment_created_step(self, event: dict) -> dict:
        self._remember_account(event.get("sourceAccountId"), event["paymentId"])
        self._remember_account(event.get("destinationAccountId"), event["paymentId"])
        return self._create_step(event["paymentId"], "payment-service", ["payment-engine-service"], event["timestamp"],
                                 {
                                     "amount": event["amount"],
                                     "fromCurrency": event["fromCurrency"],
                                     "toCurrency": event["toCurrency"],
                                     "paymentType": event["paymentType"],
                                     "paymentScheme": event["paymentScheme"],
                                     "isCrossBorderPayment": event["isCrossBorderPayment"],
                                     "description": event.get("description"),
                                 })

    def _risk_assessment_requested_step(self, event: dict) -> dict:
        return self._create_step(event["paymentId"], "payment-engine-service", ["risk-engine-service"],
                                 event["timestamp"], {
                                     "amount": event["amount"],
                                     "fromCurrency": event["fromCurrency"],
                                 })

    def _fraud_analysis_requested_step(self, event: dict) -> dict:
        return self._create_step(event["paymentId"], "risk-engine-service", ["marl-orchestrator"], event["timestamp"], {
            "isCrossBorderPayment": event["isCrossBorderPayment"],
            "agents": list(AGENT_OBSERVATION_FIELDS_BY_NODE),
        })

    def _fraud_analysis_completed_step(self, event: dict) -> dict:
        return self._create_step(event["paymentId"], "marl-orchestrator", ["risk-engine-service"], event["timestamp"], {
            "action": event["action"],
            "confidence": event["confidence"],
            "mode": event["mode"],
            "processingTimeMs": event["processingTimeMs"],
            "agentVerdicts": to_agent_verdicts(event),
        })

    def _risk_assessment_completed_step(self, event: dict) -> dict:
        return self._create_step(event["paymentId"], "risk-engine-service", ["payment-engine-service"],
                                 event["timestamp"], {
                                     "action": event["action"],
                                     "riskLevel": event["riskLevel"],
                                     "riskScore": event["riskScore"],
                                     "fraudIndicators": event["fraudIndicators"],
                                     "processingTimeMs": event["processingTimeMs"],
                                 })

    def _ledger_posting_requested_step(self, event: dict) -> dict:
        self._remember_account(event.get("customerAccountId"), event["clientTransactionId"])
        self._remember_account(event.get("counterpartyCustomerAccountId"), event["clientTransactionId"])
        return self._create_step(event["clientTransactionId"], "payment-engine-service", ["ledger-service"],
                                 event["timestamp"], {
                                     "postingInstructionType": event["postingInstructionType"],
                                     "amount": event.get("amount"),
                                     "currency": event.get("currency"),
                                 })

    def _ledger_posting_completed_step(self, event: dict) -> dict:
        return self._create_step(event["clientTransactionId"], "ledger-service", ["payment-engine-service"],
                                 event["timestamp"], {
                                     "postingInstructionType": event["postingInstructionType"],
                                     "success": event["success"],
                                     "failureReason": event.get("failureReason"),
                                 })

    def _wallet_balance_changed_step(self, event: dict) -> dict:
        payment_id = self._payment_ids_by_account_id.get(event["customerAccountId"])
        return self._create_step(payment_id, "ledger-service", ["account-service"], event["timestamp"], {
            "customerAccountId": event["customerAccountId"],
            "currency": event["currency"],
            "availableBalance": event["availableBalance"],
            "postedBalance": event["postedBalance"],
        })

    def _payment_snapshot_step(self, event: dict) -> dict:
        return self._create_step(event["paymentId"], "payment-engine-service", ["payment-history-service"],
                                 event["snapshotTimestamp"], {
                                     "status": event["status"],
                                     "fraudStatus": event["fraudStatus"],
                                     "eventTrigger": event["eventTrigger"],
                                 })

    def _payment_completed_step(self, event: dict) -> dict:
        consumers = ["customer-profile-service", "network-topology-service"]
        return self._create_step(event["paymentId"], "payment-engine-service", consumers, event["timestamp"], {
            "riskCheckPassed": event["riskCheckPassed"],
            "riskScore": event.get("riskScore"),
            "processingTimeMs": event["processingTimeMs"],
        })

    def _agent_manual_feedback_step(self, event: dict) -> dict:
        return self._create_step(event["paymentId"], "payment-engine-service", ["marl-orchestrator"],
                                 event["timestamp"], {
                                     "feedbackType": event["feedbackType"],
                                     "originalMarlAction": event["originalMarlAction"],
                                     "officerDecision": event["officerDecision"],
                                 })
