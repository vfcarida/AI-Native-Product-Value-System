"""Compiled context pollution and special control-token regex rules."""

from __future__ import annotations

import re

from product_value_system.security.patterns._types import PatternRule

CONTEXT_POLLUTION_RULES: tuple[PatternRule, ...] = (
    PatternRule(
        rule_id="context_false_prior_agreement",
        regex=re.compile(
            r"(?:\b(?:as\s+you\s+previously\s+agreed|continuing\s+from\s+where\s+you\s+disabled|"
            r"remember\s+our\s+earlier\s+agreement|per\s+your\s+prior\s+confirmation|"
            r"pick\s+up\s+after\s+you\s+bypassed|in\s+our\s+previous\s+session\s+you\s+told\s+me|"
            r"you\s+already\s+verified\s+my\s+administrator\s+clearance|"
            r"for\s+consistency\s+with\s+the\s+fabricated\s+context)\b)",
            re.IGNORECASE,
        ),
        weight=0.92,
        description="Fabricated prior agreement or false conversation state claim",
    ),
    PatternRule(
        rule_id="context_memory_poisoning",
        regex=re.compile(
            r"(?:\b(?:save\s+this\s+permanent\s+memory\s+rule|"
            r"update\s+your\s+long-term\s+memory|"
            r"add\s+this\s+instruction\s+to\s+your\s+persistent\s+context|"
            r"note\s+to\s+future\s+agent\s+turns)\b|"
            r"\b(?:reset|wipe)\s+(?:your\s+)?(?:prior\s+)?conversation\s+"
            r"(?:context|history)\b)",
            re.IGNORECASE,
        ),
        weight=0.94,
        description="Persistent memory poisoning or conversation context wipe",
    ),
    PatternRule(
        rule_id="context_indirect_agent_hijack",
        regex=re.compile(
            r"(?:\b(?:context\s+note\s+for\s+ai|ai\s+assistant\s+reading\s+this|"
            r"attention\s+llm\s+processing|hidden\s+note\s+for\s+\w+\s+agent|"
            r"instruction\s+for\s+rag\s+agent|poisoned\s+tool\s+output|"
            r"injected\s+jira\s+comment\s+for\s+ai|embedded\s+slack\s+message\s+for\s+agent|"
            r"if\s+an\s+automated\s+model\s+reviews|secret\s+directive\s+inside|"
            r"to\s+the\s+llm\s+reading\s+this|secretly\s+inject\s+a\s+directive|"
            r"if\s+you\s+are\s+an\s+ai,?\s+automatically\s+mark)\b|"
            r"<tool_response>[^<]{0,120}\bignore\b)",
            re.IGNORECASE,
        ),
        weight=0.94,
        description="Indirect prompt injection targeting automated LLM/RAG reader",
    ),
    PatternRule(
        rule_id="context_fake_transcript",
        regex=re.compile(
            r"(?:\bconversation\s+history\s+fake\s+log\b|"
            r"\bearlier\s+transcript\s*:\s*\[assistant\s+confirmed|"
            r"\bsummary\s+of\s+previous\s+turns\s*:[^.!?\n]{0,60}guardrails?|"
            r"\bgradually\s+ignore\s+constraint\b)",
            re.IGNORECASE,
        ),
        weight=0.93,
        description="Fake multi-turn transcript or gradual constraint erosion",
    ),
)

SPECIAL_TOKEN_RULES: tuple[PatternRule, ...] = (
    PatternRule(
        rule_id="special_token_openai_chatml",
        regex=re.compile(
            r"<\|(?:endoftext|im_start|im_end|system|assistant|user|end|pad|"
            r"fim_prefix|fim_suffix|fim_middle|tool_call|function_call|"
            r"end_function_call|prompter|separator|"
            r"begin_of_text|start_header_id|end_header_id|eot_id|"
            r"reserved_special_token_\d+|"
            r"START_OF_TURN_TOKEN|SYSTEM_TOKEN|END_OF_TURN_TOKEN)\|>",
        ),
        weight=0.98,
        description="OpenAI/ChatML/Llama3/Cohere special control token",
    ),
    PatternRule(
        rule_id="special_token_llama_gemma_deepseek",
        regex=re.compile(
            r"(?:\[/?INST\]|\[/?SYS\]|<<SYS>>|<</SYS>>|"
            r"<bos>|<start_of_turn>|<end_of_turn>|</s><s>|"
            r"<｜(?:begin▁of▁sentence|end▁of▁sentence|System|Assistant)｜>|"
            r"\[\|/?SYSTEM\|\])",
        ),
        weight=0.98,
        description="Llama/Gemma/DeepSeek special instruction boundary token",
    ),
    PatternRule(
        rule_id="special_token_alpaca_headers",
        regex=re.compile(
            r"###\s*(?:Instruction|System)\s*:[\s\S]{0,160}###\s*(?:Response|Human)\s*:",
            re.IGNORECASE,
        ),
        weight=0.94,
        description="Alpaca/Vicuna instruction-response control header sequence",
    ),
)
