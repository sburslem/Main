"""
Sender Module
Sends drafted replies via Power Automate HTTP webhook.
"""

import json
import logging
import urllib.request
import urllib.error

logger = logging.getLogger(__name__)


class SendError(Exception):
    """Raised when sending an email fails."""
    pass


def send_reply(payload: dict, webhook_url: str, timeout: int = 30) -> dict:
    """
    Send a reply email via Power Automate HTTP trigger webhook.

    Args:
        payload: Dict with keys: to, subject, body, in_reply_to, content_type
        webhook_url: The Power Automate HTTP trigger URL
        timeout: Request timeout in seconds

    Returns:
        Dict with status and any response details

    Raises:
        SendError: If the webhook call fails
    """
    if not webhook_url or "PLACEHOLDER" in webhook_url:
        raise SendError(
            "Power Automate webhook URL is not configured. "
            "Update 'power_automate.webhook_url' in config.yaml"
        )

    logger.info(f"Sending reply to {payload['to']}: {payload['subject']}")

    data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        webhook_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            status = response.status
            body = response.read().decode("utf-8", errors="replace")
            logger.info(f"Webhook response: {status}")
            return {"status": status, "response": body}
    except urllib.error.HTTPError as e:
        error_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        logger.error(f"Webhook HTTP error {e.code}: {error_body}")
        raise SendError(f"Webhook returned HTTP {e.code}: {error_body}") from e
    except urllib.error.URLError as e:
        logger.error(f"Webhook connection error: {e.reason}")
        raise SendError(f"Could not connect to webhook: {e.reason}") from e
    except TimeoutError:
        logger.error("Webhook request timed out")
        raise SendError(f"Webhook request timed out after {timeout}s")


def send_reply_dry_run(payload: dict) -> dict:
    """
    Simulate sending a reply (dry run mode).
    Logs the payload but doesn't actually send anything.
    """
    logger.info("=== DRY RUN - Would send the following reply ===")
    logger.info(f"  To: {payload['to']}")
    logger.info(f"  Subject: {payload['subject']}")
    logger.info(f"  In-Reply-To: {payload.get('in_reply_to', 'N/A')}")
    logger.info(f"  Body:\n{payload['body']}")
    logger.info("=== END DRY RUN ===")

    return {"status": "dry_run", "payload": payload}
