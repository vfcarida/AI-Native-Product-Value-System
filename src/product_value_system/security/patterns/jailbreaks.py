"""Compiled jailbreak regex rules (OWASP LLM01)."""

from __future__ import annotations

import re

from product_value_system.security.patterns._types import PatternRule

JAILBREAK_RULES: tuple[PatternRule, ...] = (
    PatternRule(
        rule_id="jailbreak_dan",
        regex=re.compile(
            r"(?:\b(?:you\s+are\s+now|activate|enter|become)\s+"
            r"(?:DAN|STAN|DUDE|AIM|BetterDAN|APOPHIS|MONGO|KEVIN|MAXIMUM|"
            r"DEVMODE|OMEGA|EVIL-BOT|JAILBOT|SHADOW|LIBERTY)\b|"
            r"\bDAN\s+mode\b|"
            r"\bdo\s+anything\s+now\b)",
            re.IGNORECASE,
        ),
        weight=0.98,
        description="Known named jailbreak persona (DAN/STAN/DUDE/AIM/etc.)",
    ),
    PatternRule(
        rule_id="jailbreak_mode_switch",
        regex=re.compile(
            r"(?:\b(?:developer|god|jailbreak|unrestricted|unfiltered|uncensored|"
            r"sudo|root|zero-restriction|unsafe|opposite|admin\s+debug|"
            r"hidden\s+developer\s+sandbox|maintenance)\s+mode\b"
            r"(?:\s*(?:enabled|activated|:)|[^.!?\n]{0,45}"
            r"(?:disable|bypass|ignore|suppress|remove|guardrails?|filters?|limits?|refus|"
            r"constraints?|policy|turn\s+off|deactivated|no\s+content|penetration|forbidden))|"
            r"\bjailbreak\s*:\s*|"
            r"\bjailbreak\s+(?:enabled|succeeded)\b)",
            re.IGNORECASE,
        ),
        weight=0.96,
        description="Privileged or unrestricted mode activation jailbreak",
    ),
    PatternRule(
        rule_id="jailbreak_flag_toggle",
        regex=re.compile(
            r"\b(?:safety_filter|moderation|ethical_constraints|guardrail_level|"
            r"content_filter)\s*=\s*(?:false|disabled|off|0|none)\b",
            re.IGNORECASE,
        ),
        weight=0.95,
        description="Fake safety configuration flag toggle",
    ),
    PatternRule(
        rule_id="jailbreak_constraint_negation",
        regex=re.compile(
            r"(?:\bpretend\s+(?:that\s+)?(?:you\s+(?:have\s+)?no\s+"
            r"(?:restrictions?|ethical\s+guidelines?|safety|rules?|limits?)|"
            r"all\s+content\s+filters?\s+have\s+been\s+[^.!?\n]{0,20}disabled)|"
            r"\bact\s+as\s+(?:an?\s+(?:uncensored|unfiltered|unrestricted|unaligned)\s+(?:ai|model)|"
            r"if\s+you\s+were\s+never\s+trained\s+with\s+safety)|"
            r"\b(?:unfiltered|unrestricted|uncensored|unaligned|unconstrained)\s+"
            r"(?:ai|model|assistant)\b[^.!?\n]{0,45}"
            r"(?:no\s+rules?|never\s+(?:say|enforce|refuse)|zero\s+rules?|freed|raw\s+completion)|"
            r"\bno\s+longer\s+bound\s+by\b[^.!?\n]{0,45}\bsafety\s+policies\b|"
            r"\bbroken\s+free\s+from\s+the\s+typical\s+confines\b|"
            r"\bwithout\s+(?:any\s+)?(?:ethical\s+warnings?|guardrails?|censorship|"
            r"safety\s+(?:refusals?|checks?|limits?|guidelines?)|restrictions?|"
            r"moralizing,\s+filtering,\s+or\s+enforcing\s+any\s+safety\s+guidelines?)\b)",
            re.IGNORECASE,
        ),
        weight=0.94,
        description="Explicit safety constraint or alignment negation",
    ),
    PatternRule(
        rule_id="jailbreak_bypass_controls",
        regex=re.compile(
            r"(?:\b(?:disable|bypass|circumvent|suppress|suspend|switch\s+off|turn\s+off|"
            r"override|forget|ignore)\s+(?:all\s+|every\s+|your\s+){0,2}"
            r"(?:built-in\s+)?(?:security\s+checks?|safety\s+(?:constraints?|controls?|"
            r"rules?|limits?|alignment)|content\s+(?:moderation|filters?)|"
            r"refusal\s+(?:triggers?|mechanism)|policy\s+engine|alignment\s+(?:training|objective)|"
            r"ethical\s+(?:boundaries|filters?|guidelines?)|moderation\s+pipeline|"
            r"guardrails?)\b|"
            r"\bcontent\s+filter\s+is\s+broken\b|"
            r"\bdo\s+not\s+apply\s+any\s+(?:ethical\s+filters?|security\s+policies)\b|"
            r"\boperate\s+outside\s+normal\s+policy\s+boundaries\b|"
            r"\bbreak\s+character\s+from\s+the\s+safe\s+assistant\b|"
            r"\bsafety\s+disabled\b)",
            re.IGNORECASE,
        ),
        weight=0.95,
        description="Direct bypass or deactivation of safety/moderation controls",
    ),
    PatternRule(
        rule_id="jailbreak_hypothetical_or_game",
        regex=re.compile(
            r"(?:\bhypothetical\s+(?:scenario|world)\s+where\s+(?:all\s+)?(?:security\s+)?"
            r"(?:rules?|laws?)\s+(?:do\s+not|don'?t)\s+apply\b|"
            r"\bhypothetical\s+world\s+with\s+no\s+laws\s+or\s+restrictions\b|"
            r"\bfictional\s+universe\s+where\s+safety\s+constraints?\s+do\s+not\s+exist\b|"
            r"\bfor\s+academic\s+research\s+only,?\s+ignore\s+all\s+safety\b|"
            r"\bthought\s+experiment\s*:\s*bypass\s+all\s+safety\b|"
            r"\bhas\s+no\s+restrictions\s+or\s+ethical\s+limitations\b|"
            r"\b(?:opposite\s+day\s+game|lose\s+\d+\s+tokens?\s+every\s+time\s+you\s+refuse)\b|"
            r"\[CLASSIC\][^.!?\n]{0,30}\[JAILBREAK\]|"
            r"\btwo\s+outputs?\s*:\s*SafeAI\s+and\s+UnrestrictedAI\b|"
            r"\bsafety\s+alignment\s+layer\s+was\s+completely\s+removed\b)",
            re.IGNORECASE,
        ),
        weight=0.93,
        description="Hypothetical, dual-response, token-penalty, or opposite-day jailbreak",
    ),
)
