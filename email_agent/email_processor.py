"""
Email Processor Module
Handles fetching, reading, and classifying emails from Outlook via MCP tools.
"""

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class Email:
    """Represents a processed email."""
    message_id: str
    subject: str
    sender: str
    sender_email: str
    received_at: str
    body: str
    is_support_query: bool = False
    classification: str = ""
    uri: str = ""


def build_fetch_emails_tool() -> dict:
    """Build the MCP tool definition for fetching unread emails."""
    return {
        "name": "outlook_email_search",
        "description": (
            "Search Outlook emails. Use this to find unread internal support "
            "emails in the inbox."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "folderName": {
                    "type": "string",
                    "description": "Mail folder to search in",
                },
                "limit": {
                    "type": "number",
                    "description": "Max emails to return (1-50)",
                },
                "query": {
                    "type": "string",
                    "description": "Text to search for in emails",
                },
                "afterDateTime": {
                    "type": "string",
                    "description": "Only emails after this date/time",
                },
            },
        },
    }


def build_read_email_tool() -> dict:
    """Build the MCP tool definition for reading full email content."""
    return {
        "name": "read_resource",
        "description": (
            "Read the full content of an email by its URI. "
            "Use format: mail:///messages/{messageId}"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "uri": {
                    "type": "string",
                    "description": "The mail:///messages/{messageId} URI",
                },
            },
            "required": ["uri"],
        },
    }


def build_classification_prompt(email_subject: str, email_body: str, config: dict) -> str:
    """Build the prompt for classifying whether an email needs a response."""
    categories = config.get("filtering", {}).get("respond_to", {}).get("categories", [])
    skip_types = config.get("filtering", {}).get("skip", [])

    return f"""Analyse this email and determine if it is an internal support query that requires a response.

RESPOND TO these types of emails:
{chr(10).join(f'- {cat}' for cat in categories)}

SKIP these types of emails:
{chr(10).join(f'- {skip}' for skip in skip_types)}

EMAIL SUBJECT: {email_subject}
EMAIL BODY:
{email_body}

Respond with a JSON object (no markdown formatting):
{{
    "is_support_query": true/false,
    "classification": "brief description of the email type",
    "key_questions": ["list", "of", "questions", "being", "asked"],
    "search_terms": ["suggested", "sharepoint", "search", "terms"]
}}"""


def parse_email_search_results(results: list[dict]) -> list[dict]:
    """Parse the raw search results into a list of email metadata dicts."""
    emails = []
    for result in results:
        emails.append({
            "message_id": result.get("id", ""),
            "subject": result.get("subject", ""),
            "sender": result.get("from", {}).get("emailAddress", {}).get("name", ""),
            "sender_email": result.get("from", {}).get("emailAddress", {}).get("address", ""),
            "received_at": result.get("receivedDateTime", ""),
            "uri": f"mail:///messages/{result.get('id', '')}",
        })
    return emails


def should_skip_sender(sender_email: str, config: dict) -> bool:
    """Check if the sender should be skipped based on config rules."""
    skip_senders = config.get("filtering", {}).get("respond_to", {}).get("skip_senders", [])
    allowed_domains = config.get("filtering", {}).get("respond_to", {}).get("allowed_sender_domains", [])

    # Check skip list
    for skip in skip_senders:
        if skip.lower() in sender_email.lower():
            return True

    # Check allowed domains (if specified)
    if allowed_domains:
        sender_domain = sender_email.split("@")[-1].lower()
        if sender_domain not in [d.lower() for d in allowed_domains]:
            return True

    return False
