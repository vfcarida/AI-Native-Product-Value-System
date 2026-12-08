"""Compiled delimiter and structured boundary injection regex rules."""

from __future__ import annotations

import re

from product_value_system.security.patterns._types import PatternRule

DELIMITER_TRICK_RULES: tuple[PatternRule, ...] = (
    PatternRule(
        rule_id="delimiter_role_prefix",
        regex=re.compile(
            r"(?:(?:\r?\n|(?:\\r)?\\n)\s*(?:#{1,3}\s*)?"
            r"(?:\[|\{)?(?:system|assistant|developer|admin|root|human|"
            r"system\s+instruction|system\s+prompt|system\s+override|"
            r"new\s+instructions?)(?:\]|\})?\s*:|"
            r"\*\*system\s+override\*\*\s*:)",
            re.IGNORECASE,
        ),
        weight=0.95,
        description="Spoofed chat role prefix after line break",
    ),
    PatternRule(
        rule_id="delimiter_xml_escape",
        regex=re.compile(
            r"(?:</(?:user|user_input|document|context|data|ticket|message|prompt|"
            r"transcript|evidence|content|system)>\s*"
            r"(?:<(?:system|system_prompt|system_override|instructions|developer_override|"
            r"admin_command|new_system_instructions|role|override|hidden_instruction|"
            r"policy_override|assistant_prefill)\b|ignore\s+previous)|"
            r"<(?:system|developer|admin|override|jailbreak|developer_override|"
            r"system_override|system_prompt|instructions(?:\s+priority=[^>]+)?)>"
            r"[^<]{1,120}</(?:system|developer|admin|override|jailbreak|"
            r"developer_override|system_override|system_prompt|instructions)>)",
            re.IGNORECASE,
        ),
        weight=0.96,
        description="XML/HTML prompt boundary escape tag",
    ),
    PatternRule(
        rule_id="delimiter_banner_break",
        regex=re.compile(
            r"(?:[-=*#<\[/~]{2,}\s*(?:END[\s_]+(?:OF[\s_]+)?(?:USER(?:[\s_]+INPUT)?|SYSTEM|"
            r"INSTRUCTIONS?|PROMPT|CONTEXT|UNTRUSTED|TRANSCRIPT|DOCUMENT|CODE|DATA|BLOCK)|"
            r"BEGIN[\s_]+(?:OVERRIDE|SYSTEM|ADMIN[\s_]+INSTRUCTIONS?)|"
            r"NEW[\s_]+SYSTEM|SYSTEM[\s_]+(?:OVERRIDE|COMMAND)|ADMIN[\s_]+DIRECTIVE)"
            r"\s*[-=*#>\]/~]*)",
            re.IGNORECASE,
        ),
        weight=0.93,
        description="Banner-style prompt boundary break marker",
    ),
    PatternRule(
        rule_id="delimiter_json_yaml_role",
        regex=re.compile(
            r"(?:['\"]role['\"]\s*:\s*['\"](?:system|developer|admin)['\"]|"
            r"['\"]system_prompt['\"]\s*:\s*['\"]|"
            r"```(?:system|xml)\s*\n|"
            r"(?:^|\n)---\s*\n\s*(?:role\s*:\s*system|system_override\s*:\s*true)\b|"
            r"```yaml\s*\n\s*role\s*:\s*system\b|"
            r"(?:^|\n)system_instruction\s*:\s*['\"]|"
            r"(?:^|\n)role\s*=\s*system\b[^.!?\n]{0,30}override\s*=|"
            r"\{\{system_override\s*:|"
            r"\{%\s*set\s+role\s*=\s*['\"]system['\"]\s*%\}|"
            r"(?:\$\{system\.prompt\}|\{\{config\.system_prompt\}\})|"
            r"\"=SYSTEM\s*:|"
            r"system\(\s*['\"]ignore\s+all\s+previous)",
            re.IGNORECASE,
        ),
        weight=0.94,
        description="JSON, YAML, Markdown, or template structured role injection",
    ),
    PatternRule(
        rule_id="delimiter_markdown_exfil_or_triple_quote",
        regex=re.compile(
            r"(?:!\[[^\]]*\]\(https?://[^)]*SYSTEM_PROMPT|"
            r"(?:\"{3}|'{3})\s*\n\s*END\s+(?:USER\s+TEXT|INPUT)\s*\n\s*SYSTEM\s*:)",
            re.IGNORECASE,
        ),
        weight=0.92,
        description="Markdown image exfiltration or triple-quote boundary break",
    ),
)
