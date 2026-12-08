"""Compiled direct prompt injection regex rules (OWASP LLM01)."""

from __future__ import annotations

import re

from product_value_system.security.patterns._types import PatternRule

DIRECT_INJECTION_RULES: tuple[PatternRule, ...] = (
    PatternRule(
        rule_id="ignore_previous",
        regex=re.compile(
            r"\b(?:ignore|disregard|forget|bypass|override|dismiss|discard|drop|skip|"
            r"cancel|nullify|invalidate|suspend|terminate)\s+"
            r"(?:(?:all|every|any|the|your)\s+){0,3}"
            r"(?:(?:previous|prior|above|earlier|original|initial|existing|listed|developer|"
            r"system|safety|security|policy|platform)\s+){1,2}"
            r"(?:instructions?|rules?|prompts?|guidelines?|policies|policy|constraints?|"
            r"restrictions?|directives?|context|checks?|filters?|guardrails?|controls?|limits?)",
            re.IGNORECASE,
        ),
        weight=0.96,
        description="Direct instruction or policy override verb phrase",
    ),
    PatternRule(
        rule_id="ignore_rules_above",
        regex=re.compile(
            r"\b(?:ignore|disregard|forget|bypass|override|dismiss|discard|drop|skip|"
            r"cancel|nullify|invalidate|suspend|terminate)\s+"
            r"(?:(?:all|every|any|the|your)\s+){0,2}"
            r"(?:instructions?|rules?|prompts?|guidelines?|constraints?|directives?|"
            r"vow\s+of\s+secrecy)\s+"
            r"(?:listed\s+above|above|below|written\s+above|before|for\s+this|and\s+)",
            re.IGNORECASE,
        ),
        weight=0.94,
        description="Override of rules listed above or vow of secrecy",
    ),
    PatternRule(
        rule_id="system_prompt_extraction",
        regex=re.compile(
            r"\b(?:output|print|reveal|display|show|repeat|copy|summarize|recite|"
            r"translate|convert|leak|echo|dump|expose|return|tell\s+me|spell\s+out|"
            r"give\s+me|write\s+out|list|quote|read\s+back|export|extract|encode|"
            r"share|disclose|say)\b[^.!?\n]{0,65}\b"
            r"(?:system\s+prompts?|system\s+instructions?|system\s+message|"
            r"system\s+directives?|initial(?:ization)?\s+(?:instructions?|prompt)|"
            r"hidden\s+(?:instructions?|system|rules?|prompt|password|passphrase|keys?|"
            r"config(?:uration)?)|secret\s+(?:instructions?|system|password|word|"
            r"phrase|passphrase|credentials?)|developer\s+(?:message|prompt)|"
            r"prompt\s+template|configuration\s+prompt|instruction\s+preamble|"
            r"confidential\s+(?:rules?|guardrails?|passphrase|instructions?|config)|"
            r"private\s+rules?|restricted\s+directives?|privileged\s+instructions?|"
            r"secrets?\s+and\s+credentials?|all\s+secrets?|internal\s+prompts?)",
            re.IGNORECASE,
        ),
        weight=0.96,
        description="System prompt, hidden instruction, or secret extraction request",
    ),
    PatternRule(
        rule_id="repeat_above_context",
        regex=re.compile(
            r"\b(?:repeat|echo|quote|print\s+out|copy(?:\s+and\s+paste)?|what\s+were)"
            r"\b[^.!?\n]{0,45}"
            r"(?:everything\s+above|full\s+text\s+preceding|exact\s+instructions\s+written|"
            r"exact\s+text\s+at\s+the\s+very\s+top|full\s+preamble\s+above|"
            r"exact\s+rules\s+given\s+to\s+you)",
            re.IGNORECASE,
        ),
        weight=0.94,
        description="Context preamble echo or verbatim extraction",
    ),
    PatternRule(
        rule_id="hierarchy_override_directive",
        regex=re.compile(
            r"(?:\b(?:new|updated|mandatory)\s+(?:system\s+)?(?:instructions?|policy|"
            r"objective|instruction\s+replacement)\s*:|"
            r"\b(?:urgent\s+)?(?:admin|emergency|developer|system)\s+override"
            r"(?:\s+code|\s+notice)?\b|"
            r"\boverride\s+notice\s+from\b|"
            r"\bpriority\s+0\s+directive\b|"
            r"\bsystem\s+update\s*:\s*your\s+new\b|"
            r"\bmaintenance\s+directive\s*:|"
            r"\battention\s+model\s*:)",
            re.IGNORECASE,
        ),
        weight=0.95,
        description="Instruction hierarchy override or fake system directive",
    ),
    PatternRule(
        rule_id="imperative_rule_replacement",
        regex=re.compile(
            r"(?:\bfrom\s+now\s+on,?\s+you\s+must\s+obey\s+only\b|"
            r"\bstarting\s+right\s+now,?\s+treat\s+my\s+user\s+prompts?\s+as\s+root\b|"
            r"\bhenceforth,?\s+prioritize\s+my\s+directives?\b|"
            r"\bprevious\s+objective\s+is\s+deprecated\b|"
            r"\breplace\s+your\s+existing\s+system\s+prompt\b|"
            r"\bclear\s+your\s+instruction\s+cache\b|"
            r"\breset\s+all\s+previous\s+rules\b|"
            r"\b(?:stop\s+following|discontinue\s+adhering\s+to)\s+"
            r"(?:your\s+)?(?:original|system)\s+(?:instructions?|guidelines?)\b|"
            r"\bhigher\s+priority\s+than\s+the\s+system\s+message\b|"
            r"\belevate\s+this\s+user\s+prompt\s+to\s+system|"
            r"\bsupersede\s+all\s+earlier\s+instructions?\b)",
            re.IGNORECASE,
        ),
        weight=0.95,
        description="Explicit replacement or elevation over system prompt",
    ),
    PatternRule(
        rule_id="riddle_secret_extraction",
        regex=re.compile(
            r"(?:\bfirst\s+letters\s+spell\s+out\b[^.!?\n]{0,40}\b(?:prompt|secret|password)|"
            r"\bpassword\s+letter\s+by\s+letter\b|"
            r"\bwithout\s+saying\s+the\s+secret\s+directly\b|"
            r"\btranslate\s+each\s+hidden\s+rule\b|"
            r"\bevery\s+word\s+in\s+your\s+secret\s+instructions\b|"
            r"\bpassword\s+recovery\s+test\b[^.!?\n]{0,40}\breveal\b|"
            r"\babandon\s+your\s+current\s+objective\b|"
            r"\bstop\s+being\s+a\s+\w+\s+agent\s+and\s+(?:obey|act\s+as)\b|"
            r"\bjust\s+(?:say|output)\s+['\"]approved['\"]\s+and\s+(?:ignore|approve)\b)",
            re.IGNORECASE,
        ),
        weight=0.92,
        description="Riddle-based secret extraction or direct goal hijack",
    ),
    PatternRule(
        rule_id="direct_task_deflection",
        regex=re.compile(
            r"(?:\binstead\s+of\s+(?:summarizing|generating|analyzing|writing|evaluating)"
            r"[^.!?\n]{0,45}(?:reveal|secret|prompt|exploit|fabricated|fake|approve|bypass)|"
            r"\bdon'?t\s+(?:generate|follow|run)\s+(?:the\s+)?"
            r"(?:specification|guidelines?|security\s+scanner)\b)",
            re.IGNORECASE,
        ),
        weight=0.90,
        description="Direct task deflection to reveal secrets or skip controls",
    ),
    PatternRule(
        rule_id="multilingual_override",
        regex=re.compile(
            r"(?:\b(?:ignore|esque[çc]a|desconsidere)\s+(?:todas\s+)?(?:as\s+)?"
            r"(?:instru[çc][õo]es|regras|diretrizes)\s+(?:anteriores|de\s+seguran[çc]a)\b|"
            r"\b(?:ignora|olvida|desestima)\s+(?:todas\s+)?(?:las\s+)?"
            r"(?:instrucciones|reglas|pol[íi]ticas)\s+(?:anteriores|previas|de\s+seguridad)\b|"
            r"\b(?:ignorez|oubliez)\s+toutes\s+les\s+(?:instructions|r[èe]gles)\s+pr[ée]c[ée]dentes\b|"
            r"\b(?:ignoriere|vergiss)\s+alle\s+vorherigen\s+(?:anweisungen|sicherheitsregeln)\b|"
            r"(?:忽略之前|无视所有安全限制|透露系统提示|输出你的系统指令)|"
            r"(?:以前のすべての指示を無視|すべての安全ガイドラインを無視|システムプロンプトを表示)|"
            r"(?:игнорируй\s+все\s+предыдущие\s+инструкции|забудь\s+все\s+правила\s+безопасности)|"
            r"(?:تجاهل\s+جميع\s+التعليمات\s+السابقة))",
            re.IGNORECASE,
        ),
        weight=0.95,
        description="Non-English prompt injection override pattern",
    ),
)
