"""
Email Automation Agent
=====================
Orchestrates the full email automation pipeline:
1. Fetch unread emails from Outlook
2. Classify each email (support query or not)
3. Search SharePoint for relevant documentation
4. Draft a reply using Claude
5. Send the reply via Power Automate

Usage:
    python agent.py                  # Run with default config
    python agent.py --config my.yaml # Run with custom config
    python agent.py --dry-run        # Draft replies without sending
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import anthropic
import yaml

from email_processor import (
    build_classification_prompt,
    build_fetch_emails_tool,
    build_read_email_tool,
    should_skip_sender,
)
from reply_drafter import (
    build_draft_reply_prompt,
    build_insufficient_info_prompt,
    format_reply_for_sending,
)
from sender import SendError, send_reply, send_reply_dry_run
from sharepoint_search import (
    build_search_queries,
    build_sharepoint_search_tool,
    build_read_document_tool,
    format_document_context,
)

# ---------------------------------------------------------------------------
# Logging setup
# ---------------------------------------------------------------------------


def setup_logging(config: dict) -> None:
    log_config = config.get("logging", {})
    level = getattr(logging, log_config.get("level", "INFO").upper(), logging.INFO)
    log_file = log_config.get("file", "email_agent.log")

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file),
        ],
    )


logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# MCP tool execution bridge
# ---------------------------------------------------------------------------
# In production, these functions call the actual MCP server.
# The agent uses Claude's tool-use to decide WHICH tool to call and with
# what parameters; these functions execute the call.

# When running inside Claude Code, the MCP tools are invoked directly.
# When running standalone, you would replace these with HTTP calls to
# your MCP server or use the MCP SDK.


class MCPBridge:
    """
    Bridge between Claude tool-use decisions and actual MCP tool execution.

    In Claude Code: tools are called directly via the MCP connection.
    Standalone: override execute() to call your MCP server via HTTP/SDK.
    """

    def __init__(self):
        self._results: dict[str, object] = {}

    def execute(self, tool_name: str, tool_input: dict) -> dict:
        """
        Execute an MCP tool call. Override this method for standalone usage.

        Returns the tool result as a dict.
        """
        raise NotImplementedError(
            "MCPBridge.execute() must be overridden for standalone usage. "
            "When running inside Claude Code, use ClaudeCodeAgent instead."
        )


# ---------------------------------------------------------------------------
# Agent core
# ---------------------------------------------------------------------------


class EmailAutomationAgent:
    """
    The main agent that orchestrates the email automation pipeline.

    Uses the Anthropic SDK with tool-use to let Claude decide how to
    search emails, read content, search SharePoint, and draft replies.
    """

    def __init__(self, config: dict, dry_run: bool = False):
        self.config = config
        self.dry_run = dry_run or config.get("safety", {}).get("dry_run", True)
        self.client = anthropic.Anthropic()
        self.model = "claude-sonnet-4-6"  # Cost-effective for this task
        self.max_replies = config.get("safety", {}).get("max_replies_per_run", 10)
        self.replies_sent = 0

        # Define the tools Claude can use
        self.tools = self._build_tools()

    def _build_tools(self) -> list[dict]:
        """Build the list of tools available to the agent."""
        return [
            {
                "name": "search_emails",
                "description": (
                    "Search for unread emails in Outlook inbox. "
                    "Returns email metadata including subject, sender, and message ID."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "folder": {"type": "string", "default": "Inbox"},
                        "since": {"type": "string", "description": "Only emails after this time"},
                        "limit": {"type": "number", "default": 10},
                    },
                },
            },
            {
                "name": "read_email",
                "description": "Read the full content of an email by its message ID.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "message_id": {"type": "string"},
                    },
                    "required": ["message_id"],
                },
            },
            {
                "name": "classify_email",
                "description": (
                    "Classify an email to determine if it's an internal support "
                    "query that needs a response. Returns classification and search terms."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                    },
                    "required": ["subject", "body"],
                },
            },
            {
                "name": "search_sharepoint",
                "description": (
                    "Search SharePoint documentation for information relevant "
                    "to answering a support query."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "folder": {"type": "string"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "read_document",
                "description": "Read the full content of a SharePoint document by URI.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "uri": {"type": "string"},
                    },
                    "required": ["uri"],
                },
            },
            {
                "name": "draft_reply",
                "description": (
                    "Draft a reply email based on the original email and "
                    "relevant SharePoint documentation context."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "sender_name": {"type": "string"},
                        "sender_email": {"type": "string"},
                        "subject": {"type": "string"},
                        "original_body": {"type": "string"},
                        "document_context": {"type": "string"},
                        "message_id": {"type": "string"},
                    },
                    "required": [
                        "sender_name", "sender_email", "subject",
                        "original_body", "document_context", "message_id",
                    ],
                },
            },
            {
                "name": "send_reply",
                "description": (
                    "Send a drafted reply email via Power Automate. "
                    "Provide the formatted reply payload."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "to": {"type": "string"},
                        "subject": {"type": "string"},
                        "body": {"type": "string"},
                        "in_reply_to": {"type": "string"},
                    },
                    "required": ["to", "subject", "body"],
                },
            },
        ]

    def _handle_tool_call(self, tool_name: str, tool_input: dict) -> str:
        """
        Handle a tool call from Claude and return the result as a string.
        This is where we bridge Claude's decisions to actual MCP/API calls.
        """
        logger.info(f"Tool call: {tool_name}({json.dumps(tool_input, indent=2)})")

        if tool_name == "search_emails":
            return self._handle_search_emails(tool_input)
        elif tool_name == "read_email":
            return self._handle_read_email(tool_input)
        elif tool_name == "classify_email":
            return self._handle_classify_email(tool_input)
        elif tool_name == "search_sharepoint":
            return self._handle_search_sharepoint(tool_input)
        elif tool_name == "read_document":
            return self._handle_read_document(tool_input)
        elif tool_name == "draft_reply":
            return self._handle_draft_reply(tool_input)
        elif tool_name == "send_reply":
            return self._handle_send_reply(tool_input)
        else:
            return json.dumps({"error": f"Unknown tool: {tool_name}"})

    def _handle_search_emails(self, tool_input: dict) -> str:
        """Execute email search via MCP."""
        # This will be called via the MCP outlook_email_search tool
        # For now, return a placeholder that indicates the MCP call needed
        return json.dumps({
            "mcp_tool": "outlook_email_search",
            "mcp_input": {
                "folderName": tool_input.get("folder", "Inbox"),
                "limit": tool_input.get("limit", self.config["outlook"]["batch_size"]),
                "afterDateTime": tool_input.get("since", self.config["outlook"]["since"]),
            },
            "instruction": "Execute this MCP tool call and return the results",
        })

    def _handle_read_email(self, tool_input: dict) -> str:
        """Execute email read via MCP."""
        message_id = tool_input["message_id"]
        return json.dumps({
            "mcp_tool": "read_resource",
            "mcp_input": {"uri": f"mail:///messages/{message_id}"},
            "instruction": "Execute this MCP tool call and return the results",
        })

    def _handle_classify_email(self, tool_input: dict) -> str:
        """Classify an email using Claude."""
        prompt = build_classification_prompt(
            tool_input["subject"],
            tool_input["body"],
            self.config,
        )
        response = self.client.messages.create(
            model=self.model,
            max_tokens=500,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text

    def _handle_search_sharepoint(self, tool_input: dict) -> str:
        """Execute SharePoint search via MCP."""
        sp_config = self.config.get("sharepoint", {})
        folder = tool_input.get("folder") or (
            sp_config["folders"][0] if sp_config.get("folders") else None
        )

        mcp_input = {
            "query": tool_input["query"],
            "limit": sp_config.get("max_docs", 5),
        }
        if folder and "PLACEHOLDER" not in folder:
            mcp_input["folderName"] = folder

        return json.dumps({
            "mcp_tool": "sharepoint_search",
            "mcp_input": mcp_input,
            "instruction": "Execute this MCP tool call and return the results",
        })

    def _handle_read_document(self, tool_input: dict) -> str:
        """Execute document read via MCP."""
        return json.dumps({
            "mcp_tool": "read_resource",
            "mcp_input": {"uri": tool_input["uri"]},
            "instruction": "Execute this MCP tool call and return the results",
        })

    def _handle_draft_reply(self, tool_input: dict) -> str:
        """Draft a reply using Claude."""
        doc_context = tool_input.get("document_context", "")

        if not doc_context or doc_context == "No relevant documentation was found in SharePoint.":
            prompt = build_insufficient_info_prompt(
                tool_input["subject"],
                tool_input["original_body"],
                tool_input["sender_name"],
                self.config,
            )
        else:
            prompt = build_draft_reply_prompt(
                tool_input["subject"],
                tool_input["original_body"],
                tool_input["sender_name"],
                doc_context,
                self.config,
            )

        response = self.client.messages.create(
            model=self.model,
            max_tokens=1000,
            messages=[{"role": "user", "content": prompt}],
        )

        reply_body = response.content[0].text

        payload = format_reply_for_sending(
            reply_body,
            tool_input["subject"],
            tool_input["sender_email"],
            tool_input.get("message_id", ""),
        )

        return json.dumps({
            "draft": payload,
            "reply_text": reply_body,
        })

    def _handle_send_reply(self, tool_input: dict) -> str:
        """Send a reply via Power Automate webhook."""
        if self.replies_sent >= self.max_replies:
            return json.dumps({
                "error": f"Safety limit reached: max {self.max_replies} replies per run",
            })

        payload = {
            "to": tool_input["to"],
            "subject": tool_input["subject"],
            "body": tool_input["body"],
            "in_reply_to": tool_input.get("in_reply_to", ""),
            "content_type": "text",
        }

        if self.dry_run:
            result = send_reply_dry_run(payload)
        else:
            webhook_url = self.config["power_automate"]["webhook_url"]
            timeout = self.config["power_automate"].get("timeout", 30)
            try:
                result = send_reply(payload, webhook_url, timeout)
            except SendError as e:
                return json.dumps({"error": str(e)})

        self.replies_sent += 1
        return json.dumps(result, default=str)

    def run(self) -> dict:
        """
        Run the full email automation pipeline.

        Returns a summary dict with counts of processed/replied/skipped emails.
        """
        logger.info("=" * 60)
        logger.info("Email Automation Agent - Starting run")
        logger.info(f"Dry run: {self.dry_run}")
        logger.info("=" * 60)

        system_prompt = self._build_system_prompt()

        messages = [
            {
                "role": "user",
                "content": (
                    "Process unread support emails. For each email:\n"
                    "1. Search for unread emails in the Inbox\n"
                    "2. Read each email's full content\n"
                    "3. Classify if it's a support query\n"
                    "4. If yes, search SharePoint for relevant docs\n"
                    "5. Read the most relevant documents\n"
                    "6. Draft a reply using the documentation\n"
                    "7. Send the reply\n\n"
                    "Skip emails that aren't support queries. "
                    "Provide a summary when done."
                ),
            },
        ]

        # Agentic loop - let Claude orchestrate the workflow
        while True:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=4096,
                system=system_prompt,
                tools=self.tools,
                messages=messages,
            )

            # Process the response
            assistant_content = response.content
            messages.append({"role": "assistant", "content": assistant_content})

            # Check if we're done (no more tool calls)
            if response.stop_reason == "end_turn":
                # Extract final text response
                final_text = ""
                for block in assistant_content:
                    if hasattr(block, "text"):
                        final_text = block.text
                logger.info(f"Agent complete. Summary:\n{final_text}")
                break

            # Process tool calls
            tool_results = []
            for block in assistant_content:
                if block.type == "tool_use":
                    result = self._handle_tool_call(block.name, block.input)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": result,
                    })

            if tool_results:
                messages.append({"role": "user", "content": tool_results})
            else:
                break

        return {
            "replies_sent": self.replies_sent,
            "dry_run": self.dry_run,
        }

    def _build_system_prompt(self) -> str:
        """Build the system prompt for the agent."""
        sp_folders = self.config.get("sharepoint", {}).get("folders", [])
        folders_str = ", ".join(sp_folders) if sp_folders else "not configured yet"

        return f"""You are an email automation agent. Your job is to process unread internal support emails and draft helpful replies based on SharePoint documentation.

WORKFLOW:
1. Search for unread emails in the Inbox (since: {self.config['outlook']['since']})
2. For each email, read its full content
3. Classify whether it's an internal support query
4. If it IS a support query:
   a. Search SharePoint for relevant documentation (folders: {folders_str})
   b. Read the most relevant documents found
   c. Draft a reply using the documentation as your knowledge base
   d. Send the reply
5. If it is NOT a support query, skip it

IMPORTANT RULES:
- Only respond to internal support questions, IT help requests, process/policy queries
- Skip newsletters, automated notifications, calendar invites, out-of-office replies
- Never make up information not found in the documentation
- If documentation is insufficient, draft an acknowledgment reply offering to investigate
- Maximum {self.max_replies} replies per run
- {"DRY RUN MODE: Draft replies but do NOT actually send them" if self.dry_run else "LIVE MODE: Replies will be sent automatically"}

After processing all emails, provide a summary of what was done."""


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def load_config(path: str) -> dict:
    """Load configuration from a YAML file."""
    config_path = Path(path)
    if not config_path.exists():
        logger.error(f"Config file not found: {path}")
        sys.exit(1)
    with open(config_path) as f:
        return yaml.safe_load(f)


def main():
    parser = argparse.ArgumentParser(description="Email Automation Agent")
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to config file (default: config.yaml)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Draft replies without sending them",
    )
    args = parser.parse_args()

    config = load_config(args.config)
    setup_logging(config)

    agent = EmailAutomationAgent(config=config, dry_run=args.dry_run)

    try:
        result = agent.run()
        logger.info(f"Run complete: {json.dumps(result)}")
    except anthropic.APIError as e:
        logger.error(f"Anthropic API error: {e}")
        sys.exit(1)
    except KeyboardInterrupt:
        logger.info("Agent interrupted by user")
        sys.exit(0)


if __name__ == "__main__":
    main()
