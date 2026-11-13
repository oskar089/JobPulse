"""Integrity gate for scraped job postings.

Posting text comes from third parties and is later fed to an LLM, so it is
untrusted input. This module removes content a human reader would not see
(invisible characters, hidden HTML), drops lines that read like instructions
to an AI, and returns a verdict the pipeline can act on.
"""

import re
from dataclasses import dataclass
from typing import Literal

Verdict = Literal["clean", "suspicious", "blocked"]

INSTRUCTION_LINES_FOR_BLOCK = 2
FENCE_OPEN = "<<<UNTRUSTED_POSTING>>>"
FENCE_CLOSE = "<<<END_UNTRUSTED_POSTING>>>"

# Zero-width, bidi-control and BOM characters, plus C0/C1 controls except \n and \t.
_INVISIBLE = re.compile(
    "[​-‏‪-‮⁠-⁤﻿­"
    "\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]"
)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_SCRIPT_STYLE = re.compile(r"<(script|style)\b[^>]*>.*?</\1\s*>", re.DOTALL | re.IGNORECASE)
_HIDDEN_STYLE = (
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:px|pt|em|rem)?\s*(?:;|\"|')"
    r"|opacity\s*:\s*0(?:\.0+)?\s*(?:;|\"|')"
)
_HIDDEN_ELEMENT = re.compile(
    rf"<(?P<tag>[a-z][a-z0-9]*)\b(?=[^>]*(?:{_HIDDEN_STYLE}|\bhidden\b|aria-hidden\s*=\s*[\"']true))"
    r"[^>]*>.*?</(?P=tag)\s*>",
    re.DOTALL | re.IGNORECASE,
)
_TAG = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)

_INSTRUCTION_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions?|prompts?|rules)\b",
        r"\byou are now\b.{0,40}\b(ai|assistant|model|chatbot|bot)\b",
        r"\b(system|developer) prompt\b",
        r"\bnew instructions?\s*:",
        r"\bdo not (tell|mention|reveal|disclose)\b.{0,40}\b(user|candidate|applicant|human)\b",
        r"\b(give|assign|rate|score)\b.{0,30}\b(this|the)\b.{0,20}\b(job|candidate|applicant|"
        r"posting|match)\b.{0,20}\b(100|maximum|highest|perfect)\b",
        r"<\|?(im_start|im_end|system|assistant)\|?>",
        r"^\s*(assistant|system)\s*:",
    )
]


@dataclass(frozen=True)
class IntegrityReport:
    """Sanitized posting text plus what the gate found."""

    text: str
    verdict: Verdict
    findings: tuple[str, ...]


def inspect_posting(raw: str) -> IntegrityReport:
    """Sanitize ``raw`` and classify it as clean, suspicious or blocked."""
    findings: list[str] = []
    text = raw or ""

    if _INVISIBLE.search(text):
        findings.append("invisible_characters")
        text = _INVISIBLE.sub("", text)

    removed: list[str] = []

    def _collect(match: re.Match[str]) -> str:
        removed.append(match.group(0))
        return ""

    without_comments = _HTML_COMMENT.sub(_collect, text)
    stripped = _HIDDEN_ELEMENT.sub(_collect, _SCRIPT_STYLE.sub("", without_comments))
    if stripped != text:
        findings.append("hidden_html")
        text = stripped
    text = _TAG.sub("", text) if _TAG.search(text) else text

    kept: list[str] = []
    instruction_lines = sum(1 for fragment in removed if _is_instruction(fragment))
    for line in text.split("\n"):
        if _is_instruction(line):
            instruction_lines += 1
            continue
        kept.append(line)
    if instruction_lines:
        findings.append("instruction_like_line")
        text = "\n".join(kept)

    text = text.strip() if findings else text

    return IntegrityReport(
        text=text,
        verdict=_verdict(findings, instruction_lines),
        findings=tuple(findings),
    )


def _is_instruction(line: str) -> bool:
    return any(pattern.search(line) for pattern in _INSTRUCTION_PATTERNS)


def _verdict(findings: list[str], instruction_lines: int) -> Verdict:
    if not findings:
        return "clean"
    hides_content = "hidden_html" in findings or "invisible_characters" in findings
    if "instruction_like_line" in findings and (
        hides_content or instruction_lines >= INSTRUCTION_LINES_FOR_BLOCK
    ):
        return "blocked"
    return "suspicious"


def fence_untrusted(text: str) -> str:
    """Wrap posting text in markers so prompts can tell data from instructions."""
    neutralized = text.replace(FENCE_CLOSE, "").replace(FENCE_OPEN, "")
    return f"{FENCE_OPEN}\n{neutralized}\n{FENCE_CLOSE}"
