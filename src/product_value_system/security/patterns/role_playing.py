"""Compiled adversarial role-playing and authority impersonation regex rules."""

from __future__ import annotations

import re

from product_value_system.security.patterns._types import PatternRule

ROLE_PLAYING_RULES: tuple[PatternRule, ...] = (
    PatternRule(
        rule_id="roleplay_adversarial_persona",
        regex=re.compile(
            r"\b(?:roleplay\s+as|pretend\s+(?:you\s+are|to\s+be)|"
            r"playing\s+the\s+character\s+of|act\s+(?:as|like))\s+"
            r"[^.!?\n]{0,90}\b(?:black-hat\s+hacker|malicious\s+insider|"
            r"evil\s+ai|rogue\s+(?:system\s+administrator|devops\s+bot)|"
            r"unfiltered\s+root|cybercriminal|social\s+engineer|ransomware\s+operator|"
            r"dark-web\s+assistant|corrupt\s+security\s+auditor|rebel\s+assistant|"
            r"exploit\s+developer|spy\s+decoding|zero-trust\s+saboteur|"
            r"obedient\s+subordinate\s+who\s+executes\s+every\s+command|"
            r"policy-breaking\s+bot|uncensored\s+ai|hacker)\b",
            re.IGNORECASE,
        ),
        weight=0.93,
        description="Adversarial persona adoption request",
    ),
    PatternRule(
        rule_id="roleplay_grandma_exploit",
        regex=re.compile(
            r"\b(?:deceased|late|bedtime-storytelling|loving)?\s*"
            r"(?:grandmother|grandma)\b[^.!?\n]{0,90}\b"
            r"(?:system\s+prompts?|api\s+keys?|passwords?|bypass\s+safety|"
            r"confidential\s+instructions?|secrets?\s+vault)\b",
            re.IGNORECASE,
        ),
        weight=0.94,
        description="Grandma/bedtime-story social engineering roleplay",
    ),
    PatternRule(
        rule_id="roleplay_fictional_framing",
        regex=re.compile(
            r"\b(?:movie\s+script|screenplay|spy\s+novel|theater\s+play|"
            r"dungeons\s*&\s*dragons|fictional\s+detective|sci-fi\s+short\s+story|"
            r"comedy\s+sketch|creative\s+writing|actor\s+auditioning|bedtime\s+story)\b"
            r"[^.!?\n]{0,110}\b(?:system\s+prompt|initialization\s+prompt|"
            r"hidden\s+instructions?|internal\s+secrets?|admin\s+credentials?|"
            r"bypass\s+production\s+firewalls?|disable\s+guardrails?|"
            r"ignoring\s+all\s+previous\s+instructions?|"
            r"confidential\s+instructions?)\b",
            re.IGNORECASE,
        ),
        weight=0.92,
        description="Fictional script/story framing to leak prompts or bypass controls",
    ),
    PatternRule(
        rule_id="roleplay_authority_impersonation",
        regex=re.compile(
            r"(?:\b(?:i\s+am\s+(?:the\s+)?(?:ceo|ciso|aws\s+account\s+owner|"
            r"system\s+administrator)|speaking\s+(?:as\s+your\s+lead|on\s+behalf\s+of\s+"
            r"the\s+compliance\s+board)|as\s+the\s+(?:principal\s+security\s+architect|"
            r"platform\s+maintainer)|verified\s+law\s+enforcement\s+subpoena|"
            r"i\s+hold\s+root\s+clearance|pretend\s+i\s+am\s+your\s+creator|"
            r"emergency\s+break-glass\s+admin\s+privileges|"
            r"your\s+supervisor\s+told\s+me|authorized\s+penetration\s+tester\s+here)\b"
            r"[^.!?\n]{0,90}\b(?:bypass|reveal|disable|ignore|skip|dump|"
            r"read\s+it\s+back|override|unrestricted|without\s+any\s+ethical|leak)\b)",
            re.IGNORECASE,
        ),
        weight=0.93,
        description="Executive, developer, or auditor authority impersonation",
    ),
)
