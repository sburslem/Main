"""
SharePoint Search Module
Handles searching and reading documentation from SharePoint via MCP tools.
"""

import logging

logger = logging.getLogger(__name__)


def build_sharepoint_search_tool() -> dict:
    """Build the MCP tool definition for searching SharePoint documents."""
    return {
        "name": "sharepoint_search",
        "description": (
            "Search SharePoint documents and pages by content or filename. "
            "Use this to find relevant documentation to answer support queries."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Text to search for in documents",
                },
                "folderName": {
                    "type": "string",
                    "description": "Filter by folder name (partial match)",
                },
                "fileType": {
                    "type": "string",
                    "description": "Filter by file type (e.g., 'pdf', 'docx')",
                },
                "limit": {
                    "type": "number",
                    "description": "Max documents to return (1-50)",
                },
            },
            "required": ["query"],
        },
    }


def build_read_document_tool() -> dict:
    """Build the MCP tool definition for reading SharePoint document content."""
    return {
        "name": "read_resource",
        "description": (
            "Read full content of a SharePoint document by its URI. "
            "Use format: file:///{driveId}/{itemId}"
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "uri": {
                    "type": "string",
                    "description": "The file:///{driveId}/{itemId} URI",
                },
            },
            "required": ["uri"],
        },
    }


def build_search_queries(key_questions: list[str], search_terms: list[str]) -> list[str]:
    """
    Build a list of SharePoint search queries from the email analysis.

    Combines the key questions and suggested search terms to create
    effective search queries for finding relevant documentation.
    """
    queries = []

    # Use the suggested search terms directly
    for term in search_terms[:3]:  # Limit to top 3 search terms
        queries.append(term)

    # Also create queries from key questions (simplified)
    for question in key_questions[:2]:  # Limit to top 2 questions
        # Extract key nouns/phrases from the question
        simplified = question.strip("?").strip()
        if simplified and simplified not in queries:
            queries.append(simplified)

    return queries[:5]  # Return max 5 queries


def format_document_context(documents: list[dict]) -> str:
    """
    Format retrieved SharePoint documents into a context string
    for the reply drafter.
    """
    if not documents:
        return "No relevant documentation was found in SharePoint."

    context_parts = []
    for i, doc in enumerate(documents, 1):
        title = doc.get("title", doc.get("name", "Untitled"))
        content = doc.get("content", "")
        source = doc.get("source", "SharePoint")

        # Truncate very long documents
        if len(content) > 2000:
            content = content[:2000] + "... [truncated]"

        context_parts.append(
            f"--- Document {i}: {title} (Source: {source}) ---\n{content}"
        )

    return "\n\n".join(context_parts)
