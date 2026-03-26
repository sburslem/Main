# Power Automate Flow Setup Guide

This guide walks you through creating the Power Automate flow that sends reply emails from the agent.

## What This Flow Does

Receives an HTTP request (webhook) from the Python agent and sends an Outlook email reply.

## Step-by-Step Setup

### 1. Create a New Flow

1. Go to [Power Automate](https://make.powerautomate.com)
2. Click **+ Create** > **Instant cloud flow**
3. Name it: `Email Agent - Send Reply`
4. Select trigger: **When an HTTP request is received**
5. Click **Create**

### 2. Configure the HTTP Trigger

In the HTTP trigger step, paste this JSON schema:

```json
{
    "type": "object",
    "properties": {
        "to": { "type": "string" },
        "subject": { "type": "string" },
        "body": { "type": "string" },
        "in_reply_to": { "type": "string" },
        "content_type": { "type": "string" }
    },
    "required": ["to", "subject", "body"]
}
```

### 3. Add "Send an Email (V2)" Action

1. Click **+ New step**
2. Search for **Office 365 Outlook**
3. Select **Send an email (V2)**
4. Configure the fields:
   - **To**: Select `to` from Dynamic content
   - **Subject**: Select `subject` from Dynamic content
   - **Body**: Select `body` from Dynamic content

### 4. (Optional) Add Reply-To Threading

If you want the reply to appear as a thread in Outlook:

1. After the Send email action, click **Show advanced options**
2. In **Importance**, leave as Normal
3. To thread replies properly, you can add a **Compose** action before sending:
   - Use the Microsoft Graph API via an HTTP action instead of "Send an email"
   - POST to: `https://graph.microsoft.com/v1.0/me/messages/{in_reply_to}/reply`
   - Body: `{ "comment": "{body}" }`

### 5. Save and Get the Webhook URL

1. Click **Save**
2. Go back to the HTTP trigger step
3. Copy the **HTTP POST URL** - it will look like:
   ```
   https://prod-XX.westeurope.logic.azure.com/workflows/abc123.../triggers/manual/paths/invoke?api-version=...
   ```

### 6. Update the Agent Config

Paste the URL into `config.yaml`:

```yaml
power_automate:
  webhook_url: "https://prod-XX.westeurope.logic.azure.com/workflows/..."
```

## Testing the Flow

You can test manually using curl:

```bash
curl -X POST "YOUR_WEBHOOK_URL" \
  -H "Content-Type: application/json" \
  -d '{
    "to": "your.email@company.com",
    "subject": "Re: Test",
    "body": "This is a test reply from the email agent."
  }'
```

## Security Notes

- The webhook URL contains an authentication token - treat it like a password
- Do NOT commit the webhook URL to version control
- Consider using environment variables instead:
  ```yaml
  power_automate:
    webhook_url: ${POWER_AUTOMATE_WEBHOOK_URL}
  ```

## Troubleshooting

| Issue | Solution |
|-------|----------|
| 401 Unauthorized | Webhook URL may have expired - regenerate it in Power Automate |
| 404 Not Found | Flow may be turned off - check flow status in Power Automate |
| Timeout | Check flow run history for errors in Power Automate |
| Email not received | Check spam folder; verify the "to" address is correct |
