"use strict";

const SVG_NAMESPACE = "http://www.w3.org/2000/svg";
const BUS_Y = 300;
const NODE_WIDTH = 190;
const NODE_HEIGHT = 74;
const HOP_DURATION_MS = 1500;
const HTTP_DURATION_MS = 900;
const MAX_RECENT_PAYMENTS = 8;
const NODE_PULSE_MS = 900;
const AUTO_PAYMENT_INTERVAL_MS = 30000;

const NODES = {
    "channels": {x: 115, y: 110, group: "channel", simple: "Bank apps", technical: "backoffice / mobile gateway"},
    "payment-service": {x: 335, y: 110, group: "banking", simple: "Payment desk", technical: "payment-service"},
    "payment-engine-service": {
        x: 565,
        y: 110,
        group: "banking",
        simple: "Payment engine",
        technical: "payment-engine-service"
    },
    "risk-engine-service": {x: 795, y: 110, group: "banking", simple: "Risk desk", technical: "risk-engine-service"},
    "ledger-service": {
        x: 1025,
        y: 110,
        group: "banking",
        simple: "Money book",
        technical: "ledger-service · TigerBeetle"
    },
    "account-service": {x: 1255, y: 110, group: "banking", simple: "Accounts", technical: "account-service"},
    "marl-orchestrator": {
        x: 335,
        y: 480,
        group: "ai",
        simple: "AI team captain",
        technical: "marl-orchestrator · MADDPG"
    },
    "transaction-pattern-agent": {
        x: 130,
        y: 650,
        group: "ai",
        simple: "Pattern expert",
        technical: "transaction-pattern-agent"
    },
    "customer-risk-agent": {x: 335, y: 650, group: "ai", simple: "Customer expert", technical: "customer-risk-agent"},
    "network-analysis-agent": {
        x: 540,
        y: 650,
        group: "ai",
        simple: "Network expert",
        technical: "network-analysis-agent"
    },
    "payment-history-service": {
        x: 795,
        y: 480,
        group: "banking",
        simple: "Payment history",
        technical: "payment-history-service"
    },
    "customer-profile-service": {
        x: 1025,
        y: 480,
        group: "banking",
        simple: "Customer profile",
        technical: "customer-profile-service"
    },
    "network-topology-service": {
        x: 1255,
        y: 480,
        group: "banking",
        simple: "Money network",
        technical: "network-topology-service · Neo4j"
    },
};

const AGENT_NODES = ["transaction-pattern-agent", "customer-risk-agent", "network-analysis-agent"];

const TOPIC_KINDS = [
    "payment-created", "risk-assessment-requested", "fraud-analysis-requested", "fraud-analysis-completed",
    "risk-assessment-completed", "ledger-posting-requested", "ledger-posting-completed", "wallet-balance-changed",
    "payment-snapshot-events", "payment-completed", "agent-manual-feedback",
];

const PARALLEL_KINDS = new Set(["payment-snapshot-events", "wallet-balance-changed"]);

const DECISION_STYLES = {
    ALLOW: "decision-allow", PROCEED: "decision-allow", APPROVE: "decision-allow", COMPLETED: "decision-allow",
    SETTLED: "decision-allow", FRAUD_CHECK_APPROVED: "decision-allow", OVERRIDE_APPROVED: "decision-allow",
    REVIEW: "decision-review", ESCALATE: "decision-review", MANUAL_REVIEW_REQUIRED: "decision-review",
    BLOCK: "decision-block", REJECT: "decision-block", BLOCKED: "decision-block", FAILED: "decision-block",
    AUTHORISATION_DECLINED: "decision-block", FRAUD_CHECK_FAILED: "decision-block", OVERRIDE_REJECTED: "decision-block",
    RELEASED: "decision-block",
};

const SIMPLE_DECISIONS = {
    ALLOW: "let it through", REVIEW: "a person must check it", BLOCK: "stop it",
    PROCEED: "continue", ESCALATE: "send it to a compliance officer",
};

const HOLD_TYPES = new Set([
    "INBOUND_AUTHORISATION", "OUTBOUND_AUTHORISATION", "INTERNAL_TRANSFER_AUTHORISATION",
    "CROSS_CURRENCY_TRANSFER_AUTHORISATION",
]);

const state = {
    wordMode: "simple",
    speed: 1,
    paused: false,
    pausedAt: 0,
    pausedTotalMs: 0,
    followNewPayments: true,
    selectedPaymentId: null,
    paymentsById: new Map(),
    paymentOrder: [],
    laneTailsByPaymentId: new Map(),
    topicCounts: Object.fromEntries(TOPIC_KINDS.map(kind => [kind, 0])),
    topicNamesByKind: {},
    generation: 0,
    autoPaymentTimer: null,
};

const elements = {
    map: document.getElementById("paymentMap"),
    topicStrip: document.getElementById("topicStrip"),
    connectionStatus: document.getElementById("connectionStatus"),
    paymentSummary: document.getElementById("paymentSummary"),
    recentPayments: document.getElementById("recentPayments"),
    aiTeam: document.getElementById("aiTeam"),
    stepTimeline: document.getElementById("stepTimeline"),
    replayButton: document.getElementById("replayButton"),
    pauseButton: document.getElementById("pauseButton"),
    followButton: document.getElementById("followButton"),
    demoPaymentControls: document.getElementById("demoPaymentControls"),
    demoPaymentStatus: document.getElementById("demoPaymentStatus"),
    autoPaymentButton: document.getElementById("autoPaymentButton"),
};

const nodeElements = {};
let messageLayer;

function createSvgElement(tagName, attributes = {}, textContent) {
    const svgElement = document.createElementNS(SVG_NAMESPACE, tagName);
    for (const [name, value] of Object.entries(attributes)) {
        svgElement.setAttribute(name, value);
    }
    if (textContent !== undefined) {
        svgElement.textContent = textContent;
    }
    return svgElement;
}

function isAboveBus(nodeId) {
    return NODES[nodeId].y < BUS_Y;
}

function busEdgePoint(nodeId) {
    const node = NODES[nodeId];
    return {x: node.x, y: isAboveBus(nodeId) ? node.y + NODE_HEIGHT / 2 : node.y - NODE_HEIGHT / 2};
}

function kafkaRoute(producerNodeId, consumerNodeId) {
    const producerEdge = busEdgePoint(producerNodeId);
    const consumerEdge = busEdgePoint(consumerNodeId);
    return [producerEdge, {x: producerEdge.x, y: BUS_Y}, {x: consumerEdge.x, y: BUS_Y}, consumerEdge];
}

function agentRoute(agentNodeId) {
    const orchestrator = NODES["marl-orchestrator"];
    const agent = NODES[agentNodeId];
    const junctionY = (orchestrator.y + agent.y) / 2;
    return [
        {x: orchestrator.x, y: orchestrator.y + NODE_HEIGHT / 2},
        {x: orchestrator.x, y: junctionY},
        {x: agent.x, y: junctionY},
        {x: agent.x, y: agent.y - NODE_HEIGHT / 2},
    ];
}

function channelRoute() {
    const channels = NODES["channels"];
    const paymentService = NODES["payment-service"];
    return [
        {x: channels.x + NODE_WIDTH / 2, y: channels.y},
        {x: paymentService.x - NODE_WIDTH / 2, y: paymentService.y},
    ];
}

function toPathData(points) {
    return points.map((point, index) => `${index === 0 ? "M" : "L"}${point.x},${point.y}`).join(" ");
}

function drawGroupFrames() {
    const frames = [
        {x: 15, y: 30, width: 1370, height: 170, label: "BANKING SERVICES · JAVA / SPRING BOOT"},
        {x: 15, y: 400, width: 640, height: 345, label: "AI SERVICES · PYTHON"},
        {x: 680, y: 400, width: 705, height: 170, label: "BANKING SERVICES THAT LEARN FROM PAYMENTS"},
    ];
    for (const frame of frames) {
        elements.map.append(
            createSvgElement("rect", {
                class: "map-group-frame", x: frame.x, y: frame.y, width: frame.width, height: frame.height, rx: 14,
            }),
            createSvgElement("text", {class: "map-group-label", x: frame.x + 14, y: frame.y + 22}, frame.label));
    }
}

function drawBus() {
    elements.map.append(
        createSvgElement("rect", {class: "map-bus", x: 30, y: BUS_Y - 20, width: 1340, height: 40, rx: 20}),
        createSvgElement("text", {
            id: "busLabel",
            class: "map-bus-label",
            x: 700,
            y: BUS_Y + 5,
            "text-anchor": "middle"
        }));
    for (const nodeId of Object.keys(NODES)) {
        if (nodeId === "channels" || AGENT_NODES.includes(nodeId)) {
            continue;
        }
        const edge = busEdgePoint(nodeId);
        const busSideY = isAboveBus(nodeId) ? BUS_Y - 20 : BUS_Y + 20;
        elements.map.append(createSvgElement("line", {
            class: "map-stub",
            x1: edge.x,
            y1: edge.y,
            x2: edge.x,
            y2: busSideY
        }));
    }
}

function drawHttpLinks() {
    elements.map.append(createSvgElement("path", {class: "map-http-link", d: toPathData(channelRoute())}));
    for (const agentNodeId of AGENT_NODES) {
        elements.map.append(createSvgElement("path", {class: "map-http-link", d: toPathData(agentRoute(agentNodeId))}));
    }
    const orchestrator = NODES["marl-orchestrator"];
    elements.map.append(
        createSvgElement("text", {class: "map-http-label", x: orchestrator.x + 10, y: orchestrator.y + 70}, "HTTP"));
}

function drawLegend() {
    const legendX = 700;
    const legendY = 610;
    elements.map.append(
        createSvgElement("circle", {cx: legendX, cy: legendY, r: 7, style: "fill: var(--banking)"}),
        createSvgElement("text", {id: "legendBanking", class: "map-legend-text", x: legendX + 16, y: legendY + 5}),
        createSvgElement("circle", {cx: legendX, cy: legendY + 32, r: 7, style: "fill: var(--ai)"}),
        createSvgElement("text", {id: "legendAi", class: "map-legend-text", x: legendX + 16, y: legendY + 37}),
        createSvgElement("line", {
            class: "map-http-link",
            x1: legendX - 10,
            y1: legendY + 64,
            x2: legendX + 8,
            y2: legendY + 64
        }),
        createSvgElement("text", {id: "legendHttp", class: "map-legend-text", x: legendX + 16, y: legendY + 69}));
}

function renderLegend() {
    const simple = state.wordMode === "simple";
    document.getElementById("legendBanking").textContent = simple
        ? "A message from a banking service, carried by Kafka"
        : "Avro event produced by a Java service";
    document.getElementById("legendAi").textContent = simple
        ? "A message from the AI team, carried by Kafka"
        : "Avro event produced by the MARL orchestrator";
    document.getElementById("legendHttp").textContent = simple
        ? "A direct call: one service waits for the answer"
        : "Synchronous HTTP call (not Kafka)";
}

function drawNodes() {
    for (const [nodeId, node] of Object.entries(NODES)) {
        const nodeGroup = createSvgElement("g", {class: `map-node node-${node.group}`});
        const title = createSvgElement("text", {
            class: "map-node-title",
            x: node.x,
            y: node.y - 12,
            "text-anchor": "middle"
        });
        const subtitle = createSvgElement("text", {
            class: "map-node-subtitle",
            x: node.x,
            y: node.y + 6,
            "text-anchor": "middle"
        });
        const status = createSvgElement("text", {
            class: "map-node-status",
            x: node.x,
            y: node.y + 26,
            "text-anchor": "middle"
        });
        nodeGroup.append(
            createSvgElement("rect", {
                x: node.x - NODE_WIDTH / 2, y: node.y - NODE_HEIGHT / 2, width: NODE_WIDTH, height: NODE_HEIGHT, rx: 12,
            }),
            title, subtitle, status);
        elements.map.append(nodeGroup);
        nodeElements[nodeId] = {group: nodeGroup, title, subtitle, status, pulseTimer: null};
    }
}

function renderNodeLabels() {
    for (const [nodeId, node] of Object.entries(NODES)) {
        const nodeElement = nodeElements[nodeId];
        nodeElement.title.textContent = state.wordMode === "simple" ? node.simple : shortTechnicalName(node.technical);
        nodeElement.subtitle.textContent = state.wordMode === "simple" ? shortTechnicalName(node.technical) : technologyOf(node);
    }
    document.getElementById("busLabel").textContent = state.wordMode === "simple"
        ? "KAFKA · THE CONVEYOR BELT FOR MESSAGES"
        : "KAFKA · AVRO + SCHEMA REGISTRY · SASL/SCRAM";
    renderLegend();
}

function shortTechnicalName(technicalName) {
    return technicalName.split(" · ")[0];
}

function technologyOf(node) {
    const technologyParts = node.technical.split(" · ");
    if (technologyParts.length > 1) {
        return technologyParts[1];
    }
    return {banking: "Spring Boot", ai: "FastAPI", channel: "HTTP"}[node.group];
}

function setNodeStatus(nodeId, statusText, decision) {
    const status = nodeElements[nodeId].status;
    status.textContent = statusText;
    status.setAttribute("class", `map-node-status ${DECISION_STYLES[decision] || ""}`);
}

function pulseNode(nodeId) {
    const nodeElement = nodeElements[nodeId];
    nodeElement.group.classList.add("is-active");
    clearTimeout(nodeElement.pulseTimer);
    nodeElement.pulseTimer = setTimeout(() => nodeElement.group.classList.remove("is-active"), NODE_PULSE_MS);
}

function renderTopicStrip() {
    elements.topicStrip.replaceChildren(...TOPIC_KINDS.map(kind => {
        const topicChip = document.createElement("span");
        topicChip.className = "topic-chip";
        topicChip.id = `topic-${kind}`;
        topicChip.append(state.topicNamesByKind[kind] || kind);
        const count = document.createElement("strong");
        count.textContent = state.topicCounts[kind];
        topicChip.append(count);
        return topicChip;
    }));
}

function flashTopic(kind) {
    const topicChip = document.getElementById(`topic-${kind}`);
    if (!topicChip) {
        return;
    }
    topicChip.querySelector("strong").textContent = state.topicCounts[kind];
    topicChip.classList.add("is-flashing");
    setTimeout(() => topicChip.classList.remove("is-flashing"), 500);
}

function animationClock() {
    return performance.now() - state.pausedTotalMs - (state.paused ? performance.now() - state.pausedAt : 0);
}

function easeInOut(progress) {
    return progress < 0.5 ? 2 * progress * progress : 1 - Math.pow(-2 * progress + 2, 2) / 2;
}

function pointAlong(points, segmentLengths, totalLength, progress) {
    let remainingLength = progress * totalLength;
    for (let index = 0; index < segmentLengths.length; index++) {
        if (remainingLength <= segmentLengths[index] || index === segmentLengths.length - 1) {
            const segmentProgress = segmentLengths[index] === 0 ? 1 : Math.min(1, remainingLength / segmentLengths[index]);
            return {
                x: points[index].x + (points[index + 1].x - points[index].x) * segmentProgress,
                y: points[index].y + (points[index + 1].y - points[index].y) * segmentProgress,
            };
        }
        remainingLength -= segmentLengths[index];
    }
    return points[points.length - 1];
}

function animateMessage(points, color, label, baseDurationMs) {
    const generation = state.generation;
    const segmentLengths = points.slice(1).map((point, index) =>
        Math.hypot(point.x - points[index].x, point.y - points[index].y));
    const totalLength = segmentLengths.reduce((sum, length) => sum + length, 0);
    const durationMs = baseDurationMs / state.speed;
    const dot = createSvgElement("circle", {class: "message-dot", r: 9, style: `fill: ${color}`});
    const dotLabel = createSvgElement("text", {class: "message-label", style: `fill: ${color}`}, label);
    messageLayer.append(dot, dotLabel);
    const startedAt = animationClock();

    return new Promise(resolve => {
        function drawFrame() {
            if (generation !== state.generation) {
                dot.remove();
                dotLabel.remove();
                resolve(false);
                return;
            }
            const progress = Math.min(1, (animationClock() - startedAt) / durationMs);
            const point = pointAlong(points, segmentLengths, totalLength, easeInOut(progress));
            dot.setAttribute("cx", point.x);
            dot.setAttribute("cy", point.y);
            dotLabel.setAttribute("x", point.x + 14);
            dotLabel.setAttribute("y", point.y - 12);
            if (progress < 1) {
                requestAnimationFrame(drawFrame);
                return;
            }
            dot.remove();
            dotLabel.remove();
            resolve(true);
        }

        requestAnimationFrame(drawFrame);
    });
}

function groupColor(nodeId) {
    return {banking: "var(--banking)", ai: "var(--ai)", channel: "var(--http)"}[NODES[nodeId].group];
}

function formatAmount(amount, currency) {
    const numericAmount = Number(amount);
    if (Number.isNaN(numericAmount)) {
        return `${amount} ${currency || ""}`.trim();
    }
    return `${numericAmount.toLocaleString(undefined, {maximumFractionDigits: 2})} ${currency || ""}`.trim();
}

function formatPercent(probability) {
    return `${Math.round(probability * 100)}%`;
}

function prettyEnum(enumValue) {
    return String(enumValue).toLowerCase().replaceAll("_", " ");
}

function shortId(identifier) {
    return identifier ? identifier.slice(0, 8) : "unlinked";
}

function stepText(step) {
    const details = step.details;
    const simple = state.wordMode === "simple";
    switch (step.kind) {
        case "channel-request":
            return simple ? "A person clicks Send in a bank app." : "POST /api/v1/payments/request (HTTP)";
        case "payment-created":
            return simple
                ? `The payment desk accepts ${formatAmount(details.amount, details.fromCurrency)}.`
                : `PaymentCreatedEvent: ${details.paymentType}, ${prettyEnum(details.paymentScheme)}`;
        case "risk-assessment-requested":
            return simple ? "The payment engine asks the risk desk: is this payment safe?" : "RiskAssessmentRequestedEvent";
        case "fraud-analysis-requested":
            return simple ? "The risk desk asks the AI team for a decision." : "FraudAnalysisRequestedEvent with features";
        case "agents-checking":
            return simple
                ? "Three AI experts check the payment at the same time."
                : "Parallel HTTP calls to 3 agents (XGBoost, CatBoost, …)";
        case "fraud-analysis-completed":
            return simple
                ? `The AI team captain decides: ${SIMPLE_DECISIONS[details.action]}.`
                : `FraudAnalysisCompletedEvent: ${details.action}, confidence ${formatPercent(details.confidence)}`;
        case "risk-assessment-completed":
            return simple
                ? `The risk desk tells the payment engine: ${SIMPLE_DECISIONS[details.action]}.`
                : `RiskAssessmentCompletedEvent: ${details.action}, ${details.riskLevel}`;
        case "ledger-posting-requested":
            return simple ? `The payment engine asks the money book to ${ledgerVerb(details.postingInstructionType)}.`
                : `LedgerPostingRequestedEvent: ${details.postingInstructionType}`;
        case "ledger-posting-completed":
            if (simple) {
                return details.success ? "The money book confirms the change." : `The money book refuses: ${details.failureReason}.`;
            }
            return `LedgerPostingCompletedEvent: ${details.postingInstructionType}, success=${details.success}`;
        case "wallet-balance-changed":
            return simple
                ? `An account balance changes: ${formatAmount(details.availableBalance, details.currency)} available.`
                : `WalletBalanceChangedEvent: account ${shortId(details.customerAccountId)}`;
        case "payment-snapshot-events":
            return simple ? `The payment history records: ${prettyEnum(details.status)}.` : `PaymentSnapshotEvent: ${details.status}`;
        case "payment-completed":
            return simple
                ? "The payment is complete. Other services learn from it."
                : "PaymentCompletedEvent → customer profile + Neo4j graph";
        case "agent-manual-feedback":
            return simple
                ? `A compliance officer says ${details.officerDecision === "APPROVE" ? "yes" : "no"}. The AI team learns from this.`
                : `ComplianceAgentManualFeedbackEvent: ${details.officerDecision} (reward signal)`;
        default:
            return step.kind;
    }
}

function ledgerVerb(postingInstructionType) {
    if (HOLD_TYPES.has(postingInstructionType)) {
        return "hold the money";
    }
    if (postingInstructionType === "SETTLEMENT") {
        return "move the held money";
    }
    if (postingInstructionType === "RELEASE") {
        return "give back the held money";
    }
    return "move the money now";
}

function ledgerStatus(details) {
    if (!details.success) {
        return "refused";
    }
    if (state.wordMode === "technical") {
        return details.postingInstructionType.replace("_AUTHORISATION", "_AUTH").toLowerCase();
    }
    if (HOLD_TYPES.has(details.postingInstructionType)) {
        return "money held";
    }
    return details.postingInstructionType === "RELEASE" ? "hold released" : "money moved";
}

function stepTopicLabel(step) {
    if (step.kind === "channel-request" || step.kind === "agents-checking") {
        return "HTTP";
    }
    return step.topic;
}

function findOrCreatePayment(paymentId) {
    let payment = state.paymentsById.get(paymentId);
    if (!payment) {
        payment = {id: paymentId, receivedSteps: [], playedSteps: [], firstReceivedAt: null};
        state.paymentsById.set(paymentId, payment);
        state.paymentOrder.unshift(paymentId);
        for (const removedPaymentId of state.paymentOrder.splice(MAX_RECENT_PAYMENTS * 3)) {
            state.paymentsById.delete(removedPaymentId);
        }
        if (state.followNewPayments || !state.selectedPaymentId) {
            state.selectedPaymentId = paymentId;
        }
    }
    return payment;
}

function paymentView(payment) {
    const paymentView = {
        status: null,
        aiDecision: null,
        riskAction: null,
        agentVerdicts: null,
        checking: false,
        feedback: null
    };
    for (const step of payment.playedSteps) {
        const details = step.details;
        if (step.kind === "payment-created") {
            paymentView.created = details;
        } else if (step.kind === "agents-checking") {
            paymentView.checking = true;
        } else if (step.kind === "fraud-analysis-completed") {
            paymentView.checking = false;
            paymentView.aiDecision = details;
            paymentView.agentVerdicts = details.agentVerdicts;
        } else if (step.kind === "risk-assessment-completed") {
            paymentView.riskAction = details;
        } else if (step.kind === "payment-snapshot-events") {
            paymentView.status = details.status;
        } else if (step.kind === "agent-manual-feedback") {
            paymentView.feedback = details;
        }
    }
    return paymentView;
}

function createChip(text, decision, className = "decision-chip") {
    const chip = document.createElement("span");
    chip.className = `${className} ${DECISION_STYLES[decision] || ""}`;
    chip.textContent = text;
    return chip;
}

function renderPaymentSummary() {
    const payment = state.paymentsById.get(state.selectedPaymentId);
    elements.replayButton.disabled = !payment || payment.receivedSteps.length === 0;
    if (!payment) {
        return;
    }
    const view = paymentView(payment);
    const amount = document.createElement("div");
    amount.className = "payment-amount";
    amount.textContent = view.created ? formatAmount(view.created.amount, view.created.fromCurrency) : "…";
    const meta = document.createElement("div");
    meta.className = "payment-meta";
    meta.textContent = `Payment ${shortId(payment.id)}${view.created ? ` · ${prettyEnum(view.created.paymentType)}` : ""}`;
    const chipRow = document.createElement("div");
    chipRow.className = "chip-row";
    if (view.aiDecision) {
        chipRow.append(createChip(`AI: ${view.aiDecision.action}`, view.aiDecision.action));
    }
    if (view.riskAction) {
        chipRow.append(createChip(`Risk: ${view.riskAction.action}`, view.riskAction.action));
    }
    if (view.status) {
        chipRow.append(createChip(prettyEnum(view.status), view.status));
    }
    elements.paymentSummary.replaceChildren(amount, meta, chipRow);
}

function latestDecisionOf(payment) {
    const view = paymentView(payment);
    return view.status || view.riskAction?.action || view.aiDecision?.action;
}

function renderRecentPayments() {
    elements.recentPayments.replaceChildren(...state.paymentOrder.slice(0, MAX_RECENT_PAYMENTS).map(paymentId => {
        const payment = state.paymentsById.get(paymentId);
        const item = document.createElement("li");
        const button = document.createElement("button");
        button.type = "button";
        button.className = `recent-payment ${paymentId === state.selectedPaymentId ? "is-selected" : ""}`;
        const statusDot = document.createElement("span");
        statusDot.className = `status-dot ${DECISION_STYLES[latestDecisionOf(payment)] || ""}`;
        button.append(statusDot, shortId(paymentId));
        button.addEventListener("click", () => selectPayment(paymentId));
        item.append(button);
        return item;
    }));
}

function renderAiTeam() {
    const payment = state.paymentsById.get(state.selectedPaymentId);
    if (!payment) {
        return;
    }
    const view = paymentView(payment);
    if (!view.checking && !view.agentVerdicts) {
        elements.aiTeam.replaceChildren(emptyState("Three AI experts check each payment. The team captain decides."));
        return;
    }
    const children = [];
    const captain = document.createElement("div");
    captain.className = "captain";
    const captainText = document.createElement("div");
    const captainTitle = document.createElement("div");
    captainTitle.className = "captain-title";
    captainTitle.textContent = state.wordMode === "simple" ? "Team captain" : "MADDPG coordinator";
    const captainDetail = document.createElement("div");
    captainDetail.className = "captain-detail";
    captainText.append(captainTitle, captainDetail);
    captain.append(captainText);
    if (view.aiDecision) {
        captainDetail.textContent = state.wordMode === "simple"
            ? `Decision: ${SIMPLE_DECISIONS[view.aiDecision.action]} · ${formatPercent(view.aiDecision.confidence)} sure`
            : `${view.aiDecision.mode} · confidence ${formatPercent(view.aiDecision.confidence)} · ${Math.round(view.aiDecision.processingTimeMs)} ms`;
        captain.append(createChip(view.aiDecision.action, view.aiDecision.action));
    } else {
        captainDetail.textContent = state.wordMode === "simple" ? "The experts are checking…" : "Waiting for 3 agent observations";
    }
    children.push(captain);

    for (const agentNodeId of AGENT_NODES) {
        const agentVerdict = view.agentVerdicts?.find(verdict => verdict.agent === agentNodeId);
        children.push(createExpertRow(agentNodeId, agentVerdict));
    }

    if (view.feedback) {
        const learningBanner = document.createElement("div");
        learningBanner.className = "learning-banner";
        learningBanner.textContent = state.wordMode === "simple"
            ? `Learning: the AI said ${view.feedback.originalMarlAction}. The officer said ${view.feedback.officerDecision}. The AI uses this to make better decisions.`
            : `Reward signal: ${view.feedback.feedbackType}, MARL ${view.feedback.originalMarlAction} vs officer ${view.feedback.officerDecision} → replay buffer`;
        children.push(learningBanner);
    }
    elements.aiTeam.replaceChildren(...children);
}

function createExpertRow(agentNodeId, agentVerdict) {
    const expert = document.createElement("div");
    expert.className = `expert ${agentVerdict ? "" : "is-checking"}`;
    const heading = document.createElement("div");
    heading.className = "expert-heading";
    const name = document.createElement("span");
    name.textContent = state.wordMode === "simple" ? NODES[agentNodeId].simple : agentNodeId;
    const score = document.createElement("span");
    score.className = "expert-score";
    score.textContent = agentVerdict
        ? `${formatPercent(agentVerdict.probability)} risk${agentVerdict.isSuspicious ? " · suspicious" : ""}`
        : "checking…";
    heading.append(name, score);
    const track = document.createElement("div");
    track.className = "score-track";
    const fill = document.createElement("div");
    fill.className = `score-fill ${agentVerdict?.isSuspicious ? "is-suspicious" : ""}`;
    fill.style.width = agentVerdict ? formatPercent(agentVerdict.probability) : "0%";
    track.append(fill);
    expert.append(heading, track);
    if (agentVerdict?.topFactors.length) {
        const factors = document.createElement("div");
        factors.className = "expert-factors";
        factors.textContent = "Why: " + agentVerdict.topFactors.map(factor =>
            `${prettyEnum(factor.feature)} ${factor.direction === "INCREASES_RISK" ? "↑" : "↓"}`).join(" · ");
        expert.append(factors);
    }
    return expert;
}

function renderTimeline() {
    const payment = state.paymentsById.get(state.selectedPaymentId);
    if (!payment) {
        elements.stepTimeline.replaceChildren();
        return;
    }
    const firstPlayedAt = payment.playedSteps[0]?.receivedAt;
    elements.stepTimeline.replaceChildren(...payment.playedSteps.map(step => {
        const item = document.createElement("li");
        item.className = `step ${stepTopicLabel(step) === "HTTP" ? "step-http" : ""}`;
        const time = document.createElement("span");
        time.className = "step-time";
        time.textContent = `+${Math.max(0, step.receivedAt - firstPlayedAt)} ms`;
        const text = document.createElement("span");
        text.className = "step-text";
        const description = document.createElement("span");
        description.textContent = stepText(step);
        const topic = document.createElement("span");
        topic.className = "step-topic";
        topic.textContent = stepTopicLabel(step);
        text.append(description, topic);
        item.append(time, text);
        return item;
    }));
    elements.stepTimeline.scrollTop = elements.stepTimeline.scrollHeight;
}

function renderSidePanel() {
    renderPaymentSummary();
    renderRecentPayments();
    renderAiTeam();
    renderTimeline();
}

function selectPayment(paymentId) {
    state.selectedPaymentId = paymentId;
    setFollowNewPayments(false);
    elements.aiTeam.replaceChildren(emptyState("Three AI experts check each payment. The team captain decides."));
    renderSidePanel();
}

function emptyState(text) {
    const paragraph = document.createElement("p");
    paragraph.className = "empty-state";
    paragraph.textContent = text;
    return paragraph;
}

function recordPlayedStep(payment, step) {
    if (!payment) {
        return;
    }
    payment.playedSteps.push(step);
    if (payment.id === state.selectedPaymentId) {
        renderSidePanel();
    } else {
        renderRecentPayments();
    }
}

function syntheticStep(step, kind) {
    return {...step, kind, topic: null};
}

function isRepeatedSnapshot(payment, step) {
    if (step.kind !== "payment-snapshot-events" || !payment) {
        return false;
    }
    const repeated = payment.lastPlayedSnapshotStatus === step.details.status;
    payment.lastPlayedSnapshotStatus = step.details.status;
    return repeated;
}

async function playStep(step) {
    const payment = step.paymentId ? state.paymentsById.get(step.paymentId) : null;
    if (isRepeatedSnapshot(payment, step)) {
        state.topicCounts[step.kind] += 1;
        flashTopic(step.kind);
        return;
    }
    if (step.kind === "payment-created") {
        recordPlayedStep(payment, syntheticStep(step, "channel-request"));
        pulseNode("channels");
        await animateMessage(channelRoute(), "var(--http)", "HTTP", HTTP_DURATION_MS);
        pulseNode("payment-service");
    }
    if (step.kind === "fraud-analysis-completed") {
        for (const agentVerdict of step.details.agentVerdicts) {
            setNodeStatus(agentVerdict.agent, `${formatPercent(agentVerdict.probability)} risk`, agentVerdict.isSuspicious ? "BLOCK" : "ALLOW");
        }
    }
    recordPlayedStep(payment, step);
    updateNodeStatusBeforeHop(step);
    pulseNode(step.producer);
    state.topicCounts[step.kind] += 1;
    flashTopic(step.kind);
    const baseDurationMs = PARALLEL_KINDS.has(step.kind) ? HOP_DURATION_MS * 0.7 : HOP_DURATION_MS;
    const label = state.wordMode === "simple" && !PARALLEL_KINDS.has(step.kind) ? shortStepLabel(step) : step.topic;
    const completedHops = await Promise.all(step.consumers.map(consumerNodeId =>
        animateMessage(kafkaRoute(step.producer, consumerNodeId), groupColor(step.producer), label, baseDurationMs)
            .then(completed => {
                if (completed) {
                    pulseNode(consumerNodeId);
                }
                return completed;
            })));
    if (!completedHops.every(Boolean)) {
        return;
    }
    updateNodeStatusAfterHop(step);
    if (step.kind === "fraud-analysis-requested") {
        await playAgentCalls(payment, step);
    }
}

async function playAgentCalls(payment, step) {
    recordPlayedStep(payment, syntheticStep(step, "agents-checking"));
    for (const agentNodeId of AGENT_NODES) {
        setNodeStatus(agentNodeId, "checking…");
    }
    await Promise.all(AGENT_NODES.map(agentNodeId =>
        animateMessage(agentRoute(agentNodeId), "var(--http)", "", HTTP_DURATION_MS).then(() => pulseNode(agentNodeId))));
    await Promise.all(AGENT_NODES.map(agentNodeId =>
        animateMessage([...agentRoute(agentNodeId)].reverse(), "var(--ai)", "", HTTP_DURATION_MS)));
    pulseNode("marl-orchestrator");
}

function shortStepLabel(step) {
    const details = step.details;
    return {
        "payment-created": "new payment",
        "risk-assessment-requested": "is it safe?",
        "fraud-analysis-requested": "ask the AI",
        "fraud-analysis-completed": details.action,
        "risk-assessment-completed": details.action,
        "ledger-posting-requested": ledgerVerb(details.postingInstructionType),
        "ledger-posting-completed": details.success ? "done" : "refused",
        "payment-completed": "completed",
        "agent-manual-feedback": `officer: ${details.officerDecision}`,
    }[step.kind] || step.topic;
}

function updateNodeStatusBeforeHop(step) {
    const details = step.details;
    if (step.kind === "payment-created") {
        setNodeStatus("payment-service", formatAmount(details.amount, details.fromCurrency));
    } else if (step.kind === "fraud-analysis-completed") {
        setNodeStatus("marl-orchestrator", `${details.action} · ${formatPercent(details.confidence)}`, details.action);
    } else if (step.kind === "risk-assessment-completed") {
        setNodeStatus("risk-engine-service", `${details.action} · ${details.riskLevel}`, details.action);
    }
}

function updateNodeStatusAfterHop(step) {
    const details = step.details;
    if (step.kind === "ledger-posting-completed") {
        setNodeStatus("ledger-service", ledgerStatus(details), details.success ? "ALLOW" : "BLOCK");
    } else if (step.kind === "wallet-balance-changed") {
        setNodeStatus("account-service", formatAmount(details.availableBalance, details.currency));
    } else if (step.kind === "payment-snapshot-events") {
        setNodeStatus("payment-engine-service", prettyEnum(details.status), details.status);
        setNodeStatus("payment-history-service", prettyEnum(details.status));
    } else if (step.kind === "agent-manual-feedback") {
        setNodeStatus("marl-orchestrator", `learning: ${details.officerDecision}`, details.officerDecision);
    } else if (step.kind === "payment-completed") {
        setNodeStatus("customer-profile-service", "profile updated");
        setNodeStatus("network-topology-service", "graph updated");
    }
}

function enqueueStep(step) {
    const laneKey = step.paymentId || "unlinked";
    const laneTail = state.laneTailsByPaymentId.get(laneKey) || Promise.resolve();
    const playback = laneTail.then(() => playStep(step)).catch(error => console.error("Playback failed", error));
    if (!PARALLEL_KINDS.has(step.kind)) {
        state.laneTailsByPaymentId.set(laneKey, playback);
    }
}

function receivePaymentFlowStep(step) {
    state.topicNamesByKind[step.kind] = step.topic;
    if (step.paymentId) {
        const payment = findOrCreatePayment(step.paymentId);
        payment.receivedSteps.push(step);
    }
    enqueueStep(step);
    renderRecentPayments();
}

function replaySelectedPayment() {
    const payment = state.paymentsById.get(state.selectedPaymentId);
    if (!payment) {
        return;
    }
    payment.playedSteps = [];
    payment.lastPlayedSnapshotStatus = null;
    state.laneTailsByPaymentId.delete(payment.id);
    renderSidePanel();
    for (const step of payment.receivedSteps) {
        enqueueStep(step);
    }
}

function clearMap() {
    state.generation += 1;
    state.paymentsById.clear();
    state.paymentOrder = [];
    state.laneTailsByPaymentId.clear();
    state.selectedPaymentId = null;
    for (const kind of TOPIC_KINDS) {
        state.topicCounts[kind] = 0;
    }
    for (const nodeId of Object.keys(NODES)) {
        setNodeStatus(nodeId, "");
    }
    messageLayer.replaceChildren();
    elements.paymentSummary.replaceChildren(emptyState('Click "Normal payment" or "Large payment", or send a payment from the backoffice. It shows here.'));
    elements.aiTeam.replaceChildren(emptyState("Three AI experts check each payment. The team captain decides."));
    renderTopicStrip();
    renderSidePanel();
}

function setFollowNewPayments(followNewPayments) {
    state.followNewPayments = followNewPayments;
    elements.followButton.classList.toggle("is-selected", followNewPayments);
}

function setWordMode(wordMode) {
    state.wordMode = wordMode;
    document.getElementById("simpleWordsButton").classList.toggle("is-selected", wordMode === "simple");
    document.getElementById("technicalWordsButton").classList.toggle("is-selected", wordMode === "technical");
    renderNodeLabels();
    renderSidePanel();
}

function togglePause() {
    if (state.paused) {
        state.pausedTotalMs += performance.now() - state.pausedAt;
    } else {
        state.pausedAt = performance.now();
    }
    state.paused = !state.paused;
    elements.pauseButton.textContent = state.paused ? "Resume" : "Pause";
    elements.pauseButton.classList.toggle("is-selected", state.paused);
}

function toggleTheme() {
    const currentlyDark = document.documentElement.dataset.theme
        ? document.documentElement.dataset.theme === "dark"
        : window.matchMedia("(prefers-color-scheme: dark)").matches;
    document.documentElement.dataset.theme = currentlyDark ? "light" : "dark";
    try {
        localStorage.setItem("live-payment-map-theme", document.documentElement.dataset.theme);
    } catch (storageError) {
        console.debug("Theme not saved", storageError);
    }
}

function restoreTheme() {
    try {
        const savedTheme = localStorage.getItem("live-payment-map-theme");
        if (savedTheme) {
            document.documentElement.dataset.theme = savedTheme;
        }
    } catch (storageError) {
        console.debug("Theme not restored", storageError);
    }
}

function showDemoPaymentStatus(text, isError) {
    elements.demoPaymentStatus.textContent = text;
    elements.demoPaymentStatus.classList.toggle("is-error", Boolean(isError));
}

async function sendDemoPayment(scenario) {
    const sendButtons = elements.demoPaymentControls.querySelectorAll(".segment-send");
    sendButtons.forEach(sendButton => {
        sendButton.disabled = true;
    });
    showDemoPaymentStatus("Sending…");
    try {
        const response = await fetch("/api/v1/demo-payments", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({scenario}),
        });
        const responseBody = await response.json();
        if (!response.ok) {
            showDemoPaymentStatus(responseBody.detail || `Failed (${response.status})`, true);
            return;
        }
        const toppedUp = responseBody.toppedUpAmount ? " · account topped up" : "";
        showDemoPaymentStatus(`Sent ${formatAmount(responseBody.amount, responseBody.currency)} (${responseBody.scenario})${toppedUp}`);
    } catch (sendError) {
        showDemoPaymentStatus("The map service does not answer", true);
    } finally {
        sendButtons.forEach(sendButton => {
            sendButton.disabled = false;
        });
    }
}

function toggleAutoPayments() {
    if (state.autoPaymentTimer) {
        clearInterval(state.autoPaymentTimer);
        state.autoPaymentTimer = null;
    } else {
        sendDemoPayment("random");
        state.autoPaymentTimer = setInterval(() => sendDemoPayment("random"), AUTO_PAYMENT_INTERVAL_MS);
    }
    elements.autoPaymentButton.classList.toggle("is-selected", Boolean(state.autoPaymentTimer));
    elements.autoPaymentButton.textContent = state.autoPaymentTimer ? "Auto: on" : "Auto";
}

async function showDemoPaymentControlsWhenEnabled() {
    try {
        const response = await fetch("/api/v1/demo-payments/settings");
        const demoPaymentSettings = await response.json();
        elements.demoPaymentControls.hidden = !demoPaymentSettings.enabled;
    } catch (settingsError) {
        elements.demoPaymentControls.hidden = true;
    }
}

function connectToPaymentFlowStream() {
    const eventSource = new EventSource("/api/v1/payment-flow-steps/stream");
    eventSource.onopen = () => {
        elements.connectionStatus.textContent = "Live";
        elements.connectionStatus.className = "pill pill-live";
    };
    eventSource.onerror = () => {
        elements.connectionStatus.textContent = "Reconnecting";
        elements.connectionStatus.className = "pill pill-waiting";
    };
    eventSource.onmessage = message => receivePaymentFlowStep(JSON.parse(message.data));
}

function bindControls() {
    document.getElementById("speedSelect").addEventListener("change", event => {
        state.speed = Number(event.target.value);
    });
    document.getElementById("simpleWordsButton").addEventListener("click", () => setWordMode("simple"));
    document.getElementById("technicalWordsButton").addEventListener("click", () => setWordMode("technical"));
    elements.pauseButton.addEventListener("click", togglePause);
    elements.followButton.addEventListener("click", () => setFollowNewPayments(!state.followNewPayments));
    elements.replayButton.addEventListener("click", replaySelectedPayment);
    document.getElementById("themeButton").addEventListener("click", toggleTheme);
    document.getElementById("clearButton").addEventListener("click", clearMap);
    elements.demoPaymentControls.querySelectorAll(".segment-send").forEach(sendButton =>
        sendButton.addEventListener("click", () => sendDemoPayment(sendButton.dataset.scenario)));
    elements.autoPaymentButton.addEventListener("click", toggleAutoPayments);
    document.addEventListener("keydown", event => {
        if (event.target.tagName === "SELECT") {
            return;
        }
        if (event.code === "Space") {
            event.preventDefault();
            togglePause();
        } else if (event.key === "w") {
            setWordMode(state.wordMode === "simple" ? "technical" : "simple");
        } else if (event.key === "r") {
            replaySelectedPayment();
        } else if (event.key === "n" && !elements.demoPaymentControls.hidden) {
            sendDemoPayment("normal");
        } else if (event.key === "l" && !elements.demoPaymentControls.hidden) {
            sendDemoPayment("large");
        }
    });
}

function drawMap() {
    drawGroupFrames();
    drawBus();
    drawHttpLinks();
    drawNodes();
    drawLegend();
    messageLayer = createSvgElement("g");
    elements.map.append(messageLayer);
    renderNodeLabels();
}

restoreTheme();
drawMap();
renderTopicStrip();
bindControls();
connectToPaymentFlowStream();
showDemoPaymentControlsWhenEnabled();
