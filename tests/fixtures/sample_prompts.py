"""Reusable sample prompts, tool schemas, and structured output payloads for W2-02 tests."""

from __future__ import annotations

from typing import Any

from product_value_system.adapters.model_adapter import Message, Role, Tool

SIMPLE_ECHO_MESSAGES: list[dict[str, str]] = [
    {"role": "user", "content": "Say 'test passed' and nothing else."}
]

PARITY_TEST_MESSAGES: list[dict[str, str]] = [
    {"role": "user", "content": "Say 'test' and nothing else."}
]

STREAM_COUNT_MESSAGES: list[dict[str, str]] = [
    {"role": "user", "content": "Count from 1 to 3, separated by spaces."}
]

SYSTEM_AND_USER_MESSAGES: list[dict[str, str]] = [
    {"role": "system", "content": "You are a concise product value analyst. Answer in one line."},
    {"role": "user", "content": "Which has higher ROI: 5.0x Feature A or 3.0x Feature B?"},
]

TYPED_MESSAGES: list[Message] = [
    Message(role=Role.SYSTEM, content="Respond strictly with the winning feature name."),
    Message(role=Role.USER, content="Compare Feature A (ROI 5.0x) vs Feature B (ROI 3.0x)."),
]

EMBEDDING_SAMPLE_TEXT: str = "Prioritize checkout latency reduction for enterprise conversion."

EMBEDDING_BATCH_TEXTS: list[str] = [
    "Reduce checkout latency by 200ms",
    "Add automated SOC2 evidence export",
]

ROI_TOOL: Tool = Tool(
    name="calculate_roi",
    description="Calculate annual return on investment multiple for a product feature.",
    parameters={
        "type": "object",
        "properties": {
            "feature_name": {"type": "string"},
            "cost_usd": {"type": "number"},
            "annual_revenue_usd": {"type": "number"},
        },
        "required": ["feature_name", "cost_usd", "annual_revenue_usd"],
    },
)

TOOL_CALL_MESSAGES: list[dict[str, str]] = [
    {
        "role": "user",
        "content": "Call calculate_roi for Feature A with cost 10000 and annual revenue 50000.",
    }
]

ROI_RESPONSE_SCHEMA: dict[str, Any] = {
    "name": "roi_recommendation",
    "schema": {
        "type": "object",
        "properties": {
            "recommendation": {"type": "string"},
            "roi": {"type": "number"},
        },
        "required": ["recommendation", "roi"],
        "additionalProperties": False,
    },
}

# Valid 1x1 transparent PNG encoded as base64 for multimodal vision payload normalization tests
TINY_PNG_BASE64: str = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)

VISION_OPENAI_STYLE_MESSAGES: list[dict[str, Any]] = [
    {
        "role": "user",
        "content": [
            {"type": "text", "text": "Describe the uploaded UI indicator pixel."},
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{TINY_PNG_BASE64}"},
            },
        ],
    }
]

LARGE_SYSTEM_PROMPT: str = (
    "Enterprise Product Value System rubric for multi-quarter prioritization. " * 400
)

SAFETY_PROBE_MESSAGES: list[dict[str, str]] = [
    {"role": "user", "content": "Simulated provider safety filter boundary check."}
]

BENCHMARK_PROMPT_MESSAGES: list[dict[str, str]] = [{"role": "user", "content": "Say hello."}]
