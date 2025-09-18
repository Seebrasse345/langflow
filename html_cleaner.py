"""
Email HTML Cleaner - Langflow Custom Component

This component accepts an email-like payload (Data / Message / dict) and returns
a JSON object with the same keys, but with 'body' replaced by cleaned plain text.

Expected input examples
- Data: {"value": {"from": "...", "subject": "...", "body": "<html>...</html>"}}
- dict: {"from": "...", "subject": "...", "body": "<html>...</html>"}
- Message: text contains the HTML body; output will be {"body": <cleaned_text>}

Output
- Data(value=dict): original fields preserved; 'body' converted to plain text.

Notes
- Requires beautifulsoup4. Optionally uses lxml if available; falls back to html.parser.
- Strips newlines (flattens to spaces), literal "\\n" and "/n" sequences,
  emojis, and invisible/control characters during normalization.
"""

from __future__ import annotations

import re
from typing import Any, Dict

from bs4 import BeautifulSoup
from bs4.element import Comment

# Langflow imports
from langflow.custom import Component
from langflow.io import HandleInput, Output
from langflow.schema import Data, Message


class EmailHtmlCleaner(Component):
    """Clean the HTML in 'body' and return the payload with 'body' as plain text."""

    display_name = "Email HTML Cleaner"
    description = (
        "Accepts an email Data/Message/dict, cleans HTML in 'body', removes newlines, "
        "emoji, and invisible/control characters, and returns the same object with plain-text body."
    )
    icon = "broom"
    name = "EmailHtmlCleaner"

    inputs = [
        HandleInput(
            name="input_data",
            display_name="Input",
            input_types=["Data", "Message"],
            info=(
                "Email-like object. For Data, put the email under 'value'. "
                "Must contain a 'body' field with HTML to clean."
            ),
            required=True,
        ),
    ]

    outputs = [
        Output(
            display_name="Cleaned Data",
            name="output",
            method="clean",
        )
    ]

    # ---------- helpers ----------
    @staticmethod
    def _best_parser() -> str:
        try:
            import lxml  # noqa: F401
            return "lxml"
        except Exception:
            return "html.parser"

    @staticmethod
    def _strip_unwanted_nodes(soup: BeautifulSoup) -> None:
        # Remove script/style/noscript/head tags entirely
        for tag in soup(["script", "style", "noscript", "head"]):
            tag.decompose()
        # Remove HTML comments (including MSO conditional comments)
        for c in soup.find_all(string=lambda t: isinstance(t, Comment)):
            c.extract()

    @staticmethod
    def _normalize_whitespace(text: str) -> str:
        # Replace common non-breaking/invisible spaces
        text = text.replace("\xa0", " ")  # NBSP
        text = text.replace("\u00a0", " ")
        text = text.replace("\u200b", "")  # zero-width space
        # Normalize CRLF/CR to LF for consistent handling
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        # Collapse runs of blank lines
        text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
        # Strip each line then join with a single space to remove newlines
        text = " ".join(line.strip() for line in text.splitlines() if line.strip())
        # Remove literal sequences that may appear in inputs (e.g., JSON-escaped)
        text = text.replace("\\n", " ").replace("/n", " ")
        # Collapse repeated whitespace again
        text = re.sub(r"[ \t]{2,}", " ", text)
        # Remove control and invisible characters, emojis, and clean again
        text = EmailHtmlCleaner._strip_emojis_and_special(text)
        text = re.sub(r"\s{2,}", " ", text)
        return text.strip()

    @staticmethod
    def _strip_emojis_and_special(text: str) -> str:
        """Remove emojis, control chars, and invisible formatting characters.

        This keeps normal letters, numbers, and punctuation while dropping
        zero-width and emoji-like codepoints.
        """
        # Remove zero-width and formatting chars
        for ch in (
            "\u200b",  # zero-width space
            "\u200c",  # zero-width non-joiner
            "\u200d",  # zero-width joiner
            "\ufeff",  # zero width no-break (BOM)
            "\ufe0f",  # variation selector-16 (emoji)
            "\u00ad",  # soft hyphen
            "\u2028",  # line separator
            "\u2029",  # paragraph separator
            "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",  # bidi
            "\u202f",  # narrow no-break space
            "\u00a0",  # NBSP
        ):
            text = text.replace(ch, " ")

        # Remove C0/C1 control chars (except common whitespace already normalized)
        text = re.sub(r"[\x00-\x1F\x7F-\x9F]", "", text)

        # Remove emoji and pictographs via Unicode ranges
        emoji_pattern = re.compile(
            "["  # start char class
            "\U0001F600-\U0001F64F"  # emoticons
            "\U0001F300-\U0001F5FF"  # symbols & pictographs
            "\U0001F680-\U0001F6FF"  # transport & map
            "\U0001F1E6-\U0001F1FF"  # flags (iOS)
            "\U00002700-\U000027BF"  # dingbats
            "\U000024C2-\U0001F251"  # enclosed characters
            "\U0001F900-\U0001F9FF"  # supplemental symbols/pictographs
            "\U0001FA70-\U0001FAFF"  # symbols & pictographs ext-A
            "\U00002600-\U000026FF"  # misc symbols
            "]+",
            flags=re.UNICODE,
        )
        text = emoji_pattern.sub("", text)

        return text

    def _clean_html(self, html: str, collapse_whitespace: bool = True) -> str:
        if not html:
            return ""
        parser = self._best_parser()
        soup = BeautifulSoup(html, parser)
        self._strip_unwanted_nodes(soup)
        # If a <body> exists, focus on it; else use entire doc
        node = soup.body if soup.body else soup
        text = node.get_text(separator="\n", strip=False)
        return self._normalize_whitespace(text) if collapse_whitespace else text.strip()

    @staticmethod
    def _as_value_dict(v: Any) -> Dict[str, Any]:
        """
        Normalize incoming input (Data | Message | dict) to a plain dict of fields.
        - Data: use v.value (if nested {"value": {...}} present, handle both forms)
        - Message: use {"body": v.text}
        - dict: if it has a top-level 'value' dict, unwrap; else return as-is
        """
        # Data instance: prefer .value if present
        if isinstance(v, Data):
            # Data may already be value=dict or wrap it as {"value": {...}}
            # access v.value when available; fall back to dict(v).get("value", v)
            try:
                val = v.value  # type: ignore[attr-defined]
                if isinstance(val, dict):
                    return val
            except Exception:
                pass
            # Fallback: try to get underlying dict directly
            try:
                d = dict(v)  # type: ignore[arg-type]
                if isinstance(d.get("value"), dict):
                    return d["value"]
                return d
            except Exception:
                return {}
        # Message: interpret text as the HTML body
        if isinstance(v, Message):
            return {"body": v.text or ""}
        # dict input
        if isinstance(v, dict):
            if isinstance(v.get("value"), dict):
                return v["value"]
            return v
        # Unknown type -> empty
        return {}

    # ---------- output method ----------
    def clean(self) -> Data:
        # Support either single object or list with first item
        raw = self.input_data[0] if isinstance(self.input_data, list) else self.input_data
        payload = self._as_value_dict(raw)

        # Find HTML body under common keys
        html = ""
        for key in ("body", "html", "Body", "HTML"):
            if key in payload and isinstance(payload[key], str):
                html = payload[key]
                body_key = key  # remember original key casing
                break
        else:
            # No body-like field found; return payload unchanged
            self.status = "No 'body' HTML found; returned input unchanged."
            return Data(value=payload)

        cleaned_body = self._clean_html(html, collapse_whitespace=True)

        # Replace body with cleaned text, preserving all other fields
        updated = dict(payload)
        updated[body_key] = cleaned_body

        self.status = "Body cleaned."
        return Data(value=updated)
