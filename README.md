# Gmail Replies for Hermes

Your agent reads Gmail and answers it, and each reply goes to the right person.

The agent never types an address. It names the message to answer, and the plugin works out who that
reaches:

| The message | The reply goes to |
|---|---|
| Asks for replies somewhere else (`Reply-To`) | That address, and the approval says it isn't the sender |
| One you sent, to follow up | The person you wrote to, not yourself |
| Came through a contact form that writes from your own address | The customer in `Reply-To` |
| Was sent to one of your aliases | The sender, from that alias |
| Went to several people | The sender. With "reply all", everyone else is copied, and you aren't |

Before a reply is sent, you see the addresses it will really use:

```text
To: "Support Desk" <support@example.com>
From: "Me" <me@example.com>
Subject: Re: Order 1234

Any news?
```

Try: *"Has support answered about order 1234? If not, chase them."*

## Tools

| Tool | What it does |
|---|---|
| `gmail_search` | Finds conversations, with Gmail's own search syntax |
| `gmail_read` | Reads a whole conversation |
| `gmail_reply` | Sends a reply in the same conversation, after you approve it |
| `gmail_draft_reply` | Saves the same reply as a draft in Gmail. Nothing is sent, so it doesn't ask |

## Set up

The plugin needs a Hermes version with the plugin SDK (`hermes_sdk`). It is on Hermes's `main` branch and
comes after v1.0.8.

You sign in with a Google OAuth client of your own.

1. In the [Google Cloud console](https://console.cloud.google.com), create a project and
   [enable the Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com).
2. Set up the OAuth consent screen. While the app is in testing, add your own address as a test user.
3. Create an [OAuth client](https://console.cloud.google.com/apis/credentials) of type **Desktop app**.
4. Install the plugin, give it the client's ID and secret when asked, then sign in:

   ```bash
   hermes plugins install r28ai/hermes-gmail-replies --enable
   hermes auth add gmail-replies:google
   ```

Google ends sign-ins after seven days while an external app is in testing. Publishing the app stops
that. You'll then see Google's "unverified app" page when you sign in to your own client.

To disconnect, run `hermes auth logout gmail-replies:google`.

## Approvals

- `gmail_reply` asks through Hermes's own approval prompt. If the plugin can't work out who the reply
  is for, it's blocked.
- Answering "always" covers **those recipients only**. A reply to anyone else asks again. The answer
  is kept in Hermes's `config.yaml` under `command_allowlist`, where you can delete it.
- With nobody there to answer, such as in a scheduled job, the reply isn't sent. Drafts still work.
- If you've turned Hermes's approvals off, replies are sent without asking.

## What it can reach

- **Permissions:** `gmail.readonly` to read mail and your sending addresses, and `gmail.compose` to
  save drafts and send. No tool deletes, labels or archives mail.
- **Network:** `gmail.googleapis.com`, plus Google's sign-in pages. There is no server of ours and no
  telemetry.
- **Your sign-in:** Hermes stores and refreshes it. The plugin never sees the token.
- **Your mail:** the plugin keeps no copy. What the agent reads goes to the model you've set up in
  Hermes, and stays in Hermes's history like any other tool result.
- **Mail is written by strangers.** An email can contain instructions aimed at your agent. The plugin
  tells the model not to follow them, which isn't a guarantee: check the recipient and the text when
  you approve.

## What it doesn't do

- Replies are plain text, without attachments, your Gmail signature or the quoted original.
- It answers messages. It doesn't write new ones or forward.
- Attachments are listed by name, type and size, not opened.
- One Gmail account per Hermes profile.

## Development

Gmail's requests and responses are handled by [Charter](https://github.com/r28ai/charter), an
open-source library for agent tools. `recipients.py` holds the reply rules and uses no network.

With Hermes Agent and `charter-ai` installed in the same environment:

```bash
pytest tests
hermes plugins validate . --require-sdk
```

Apache-2.0. Not affiliated with or endorsed by Google.
