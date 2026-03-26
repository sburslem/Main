"""
Reply Drafter Module
Uses Claude to draft email replies based on the original email and SharePoint documentation.
"""

import logging

logger = logging.getLogger(__name__)


def build_draft_reply_prompt(
    email_subject: str,
    email_body: str,
    sender_name: str,
    document_context: str,
    config: dict,
) -> str:
    """Build the prompt for Claude to draft an email reply."""
    reply_config = config.get("reply", {})
    tone = reply_config.get("tone", "professional and friendly")
    instructions = reply_config.get("instructions", "")
    sign_off = reply_config.get("sign_off", "Support Team")
    max_length = reply_config.get("max_length", 300)

    return f"""You are an internal support assistant. Draft a reply to the following email using the provided documentation as your knowledge base.

TONE: {tone}
MAX LENGTH: approximately {max_length} words

ADDITIONAL INSTRUCTIONS:
{instructions}

---
ORIGINAL EMAIL:
From: {sender_name}
Subject: {email_subject}

{email_body}
---

RELEVANT DOCUMENTATION FROM SHAREPOINT:
{document_context}
---

RULES:
1. Answer the question(s) directly using information from the documentation above.
2. If the documentation doesn't contain enough information to fully answer, say what you can and offer to escalate or find out more.
3. Do NOT make up information that isn't in the documentation.
4. Be helpful, concise, and accurate.
5. Use a {tone} tone.
6. Address the sender by their first name.
7. Sign off as: {sign_off}

Draft the reply email body only (no subject line, no email headers). Start with a greeting."""


def build_insufficient_info_prompt(
    email_subject: str,
    email_body: str,
    sender_name: str,
    config: dict,
) -> str:
    """Build a prompt for when no relevant documentation was found."""
    reply_config = config.get("reply", {})
    tone = reply_config.get("tone", "professional and friendly")
    sign_off = reply_config.get("sign_off", "Support Team")

    return f"""You are an internal support assistant. Draft a brief reply to acknowledge this email and let the sender know you're looking into their question.

TONE: {tone}

ORIGINAL EMAIL:
From: {sender_name}
Subject: {email_subject}

{email_body}

RULES:
1. Acknowledge their question warmly.
2. Let them know the team is looking into it and will get back to them soon.
3. If appropriate, ask a clarifying question.
4. Address the sender by their first name.
5. Sign off as: {sign_off}

Draft the reply email body only (no subject line, no email headers). Start with a greeting."""


def format_reply_for_sending(
    reply_body: str,
    original_subject: str,
    recipient_email: str,
    message_id: str,
) -> dict:
    """
    Format the drafted reply into the payload expected by the
    Power Automate webhook.
    """
    # Add "Re: " prefix if not already present
    subject = original_subject
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    return {
        "to": recipient_email,
        "subject": subject,
        "body": reply_body,
        "in_reply_to": message_id,
        "content_type": "text",
    }
