"""The tools end to end: Hermes's test host, Charter's tools, and a mailbox that answers as Gmail."""

import asyncio
import base64
import email
import email.policy
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from gmail_replies import plugin
from hermes_sdk import OAuthError, OAuthResponse, OAuthStatus, tool
from hermes_sdk.testing import FakeOAuth, FakeServices, TestHost

ALIASES = [
    {"sendAsEmail": "me@example.com", "displayName": "Me", "isPrimary": True, "isDefault": True},
    {"sendAsEmail": "shop@example.org", "displayName": "Shop", "verificationStatus": "accepted"},
    {"sendAsEmail": "new@example.net", "displayName": "", "verificationStatus": "pending"},
]


def raw_message(id_, labels=("INBOX",), text="Hello", **headers):
    named = [{"name": k.replace("_", "-").strip("-"), "value": v} for k, v in headers.items()]
    return {
        "id": id_,
        "threadId": "t1",
        "labelIds": list(labels),
        "snippet": "It&#39;s late",
        "payload": {
            "mimeType": "text/plain",
            "headers": named,
            "body": {"data": base64.urlsafe_b64encode(text.encode()).decode()},
        },
    }


INBOUND = raw_message(
    "in",
    ["INBOX", "UNREAD"],
    From_="Müller, Jörg <jorg@example.de>",
    To="me@example.com, bob@x.com",
    Subject="RE: Commande n° 12",
    Message_ID="<in@x>",
)
OUTBOUND = raw_message(
    "out",
    ["SENT"],
    From_="Me <me@example.com>",
    To="Support Desk <support@x.com>",
    Subject="Order 1234",
    Message_ID="<out@x>",
)


class Mailbox:
    """Gmail's API, as far as the plugin uses it."""

    def __init__(self, *messages):
        self.messages = {message["id"]: message for message in messages}
        self.sent, self.drafts, self.calls = [], [], []
        self.fails = {}
        self.aliases = ALIASES

    def __call__(self, *, client, method, url, content, headers, **_):
        assert client == "google"
        assert "authorization" not in {name.lower() for name in headers}
        path = urlsplit(url).path.removeprefix("/gmail/v1/users/me/")
        self.calls.append((method, path, parse_qs(urlsplit(url).query)))
        if path in self.fails:
            failure = self.fails[path]
            if isinstance(failure, Exception):
                raise failure
            return self.answer(failure, {"error": {"code": failure, "message": "no"}})
        if path == "settings/sendAs":
            return self.answer(200, {"sendAs": self.aliases})
        if path == "threads":
            return self.answer(200, {"threads": [{"id": "t1", "snippet": ""}]})
        if path == "threads/t1":
            return self.answer(200, {"id": "t1", "messages": list(self.messages.values())})
        if path == "messages/send":
            self.sent.append(json.loads(content))
            return self.answer(200, {"id": "new", "threadId": "t1", "labelIds": ["SENT"]})
        if path == "drafts":
            self.drafts.append(json.loads(content)["message"])
            return self.answer(200, {"id": "d1", "message": {"id": "new", "threadId": "t1"}})
        found = self.messages.get(path.removeprefix("messages/"))
        return self.answer(200, found) if found else self.answer(404, {"error": {"code": 404}})

    @staticmethod
    def answer(status, body):
        # Hermes hands back the decoded body with the headers Gmail sent.
        headers = {"content-type": "application/json", "content-encoding": "gzip"}
        return OAuthResponse(status, headers, json.dumps(body).encode())


def host_for(mailbox):
    oauth = FakeOAuth({"google": OAuthStatus("google", "signed_in")}, responder=mailbox)
    return TestHost(plugin, services=FakeServices(oauth=oauth))


def call(mailbox, name, **arguments):
    with host_for(mailbox) as host:
        result = host.call_tool(name, arguments)
    return json.loads(result) if isinstance(result, str) else result


def ask(mailbox, name="gmail_reply", **arguments):
    with host_for(mailbox) as host:
        [asked] = host.fire_hook(
            tool.before_call,
            {"tool_name": name, "args": arguments, "session_id": "s", "tool_call_id": "c"},
        )
    return asked


def on_the_wire(message):
    return email.message_from_bytes(
        base64.urlsafe_b64decode(message["raw"] + "=="), policy=email.policy.default
    )


def test_answering_my_own_message_reaches_the_other_person():
    mailbox = Mailbox(OUTBOUND)
    result = call(mailbox, "gmail_reply", message_id="out", body="Any news?")
    assert result["to"] == ['"Support Desk" <support@x.com>']
    [sent] = mailbox.sent
    wire = on_the_wire(sent)
    assert sent["threadId"] == "t1"
    assert wire["To"] == "Support Desk <support@x.com>"
    assert wire["From"] == "Me <me@example.com>"
    assert wire["Subject"] == "Re: Order 1234"
    assert wire["In-Reply-To"] == wire["References"] == "<out@x>"
    assert wire.get_content().strip() == "Any news?"


def test_a_name_with_a_comma_and_an_accent_is_one_recipient():
    mailbox = Mailbox(INBOUND)
    call(mailbox, "gmail_reply", message_id="in", body="Merci à vous")
    raw = base64.urlsafe_b64decode(mailbox.sent[0]["raw"] + "==").decode("ascii")
    assert "<jorg@example.de>" in raw
    [recipient] = on_the_wire(mailbox.sent[0])["To"].addresses
    assert (recipient.display_name, recipient.addr_spec) == ("Müller, Jörg", "jorg@example.de")
    assert on_the_wire(mailbox.sent[0])["Subject"] == "RE: Commande n° 12"


@pytest.mark.parametrize(
    ("name", "main_is_default", "written_to", "sender"),
    [
        # Gmail names the sender itself only when the message doesn't.
        ("", True, "me@example.com", None),
        ("Me", True, "me@example.com", "Me <me@example.com>"),
        # Left out here, the reply would go from the default address, not the one written to.
        ("", False, "me@example.com", "me@example.com"),
        ("", True, "shop@example.org", "shop@example.org"),
    ],
)
def test_the_sender_is_left_to_gmail_only_for_the_main_address_without_a_name(
    name, main_is_default, written_to, sender
):
    mailbox = Mailbox(raw_message("in", From_="ada@x.com", To=written_to, Subject="Hi"))
    main = {"sendAsEmail": "me@example.com", "displayName": name, "isPrimary": True}
    shop = {"sendAsEmail": "shop@example.org", "verificationStatus": "accepted"}
    (main if main_is_default else shop)["isDefault"] = True
    mailbox.aliases = [main, shop]
    result = call(mailbox, "gmail_reply", message_id="in", body="Hi")
    assert on_the_wire(mailbox.sent[0])["From"] == sender
    assert written_to in result["from"]


def test_a_draft_is_saved_and_nothing_is_sent():
    mailbox = Mailbox(INBOUND)
    result = call(mailbox, "gmail_draft_reply", message_id="in", body="Hi", reply_all=True)
    assert (result["sent"], result["draft_id"], result["cc"]) == (False, "d1", ["bob@x.com"])
    assert mailbox.sent == []
    assert on_the_wire(mailbox.drafts[0])["Cc"] == "bob@x.com"


def test_the_user_approves_the_recipient_that_will_be_used():
    asked = ask(Mailbox(OUTBOUND), message_id="out", body="Any news?\n")
    assert asked == {
        "action": "approve",
        "message": 'To: "Support Desk" <support@x.com>\n'
        'From: "Me" <me@example.com>\n'
        "Subject: Re: Order 1234\n"
        "\n"
        "Any news?",
        "rule_key": "gmail_reply:support@x.com",
    }


def test_always_for_one_person_does_not_cover_another():
    keys = {
        ask(Mailbox(INBOUND), message_id="in", body="Hi", reply_all=everyone)["rule_key"]
        for everyone in (False, True)
    }
    assert keys == {"gmail_reply:jorg@example.de", "gmail_reply:bob@x.com,jorg@example.de"}


def test_the_approval_says_when_the_reply_goes_to_someone_else():
    original = raw_message(
        "in", From_="Ada <ada@x.com>", Reply_To="pay@y.com", To="me@example.com", Subject="Bill"
    )
    shown = ask(Mailbox(original), message_id="in", body="x" * 1100)["message"]
    assert shown.startswith('To: pay@y.com\n(not the sender, "Ada" <ada@x.com>, who set')
    assert shown.endswith("(+100 characters)")


def test_a_reply_with_nobody_to_reach_is_blocked_before_the_question():
    asked = ask(Mailbox(raw_message("in", ["DRAFT"], To="ada@x.com")), message_id="in", body="Hi")
    assert asked["action"] == "block"


@pytest.mark.parametrize("name", ["gmail_draft_reply", "gmail_search", "terminal"])
def test_nothing_else_asks(name):
    assert ask(Mailbox(INBOUND), name, message_id="in", body="Hi") is None


def test_search_says_who_wrote_and_about_what():
    draft = raw_message("d", ["DRAFT"], From_="me@example.com", To="ada@x.com")
    [found] = call(Mailbox(OUTBOUND, INBOUND, draft), "gmail_search")["conversations"]
    assert found["subject"] == "Order 1234"
    assert found["unread"] is True
    assert found["latest"]["message_id"] == "in"
    assert found["latest"]["from"] == '"Müller, Jörg" <jorg@example.de>'
    assert found["latest"]["snippet"] == "It's late"


def test_read_returns_every_message_as_text():
    read = call(Mailbox(OUTBOUND, INBOUND), "gmail_read", thread_id="t1")
    assert [m["text"] for m in read["messages"]] == ["Hello", "Hello"]
    assert read["messages"][0]["sent_by_user"] is True


@pytest.mark.parametrize(
    ("failure", "said"),
    [
        (OAuthError("not signed in", "sign_in_required"), "hermes auth add gmail-replies:google"),
        (401, "hermes auth add gmail-replies:google"),
        (404, "no message or conversation"),
        (429, "limiting requests"),
    ],
)
def test_a_failure_says_what_to_do(failure, said):
    mailbox = Mailbox(INBOUND)
    mailbox.fails["messages/in"] = failure
    result = call(mailbox, "gmail_reply", message_id="in", body="Hi")
    assert said in result.message
    assert "may have been sent" not in result.message
    assert mailbox.sent == []


@pytest.mark.parametrize("failure", [OAuthError("timed out", "failed"), 503])
def test_a_lost_answer_to_a_send_is_not_called_a_failure(failure):
    mailbox = Mailbox(INBOUND)
    mailbox.fails["messages/send"] = failure
    result = call(mailbox, "gmail_reply", message_id="in", body="Hi")
    assert "may have been sent" in result.message
    assert [path for _, path, _ in mailbox.calls].count("messages/send") == 1


@pytest.mark.parametrize(
    ("header", "message", "said"),
    [
        (
            'Bearer realm="https://accounts.google.com/", error="insufficient_scope"',
            "Request had insufficient authentication scopes.",
            "missing a permission",
        ),
        ("", "Gmail API has not been used in project 1 before.", "403: Gmail API has not been"),
    ],
)
def test_a_403_says_whether_the_sign_in_or_the_project_is_at_fault(header, message, said):
    def refuse(**_):
        body = json.dumps({"error": {"code": 403, "message": message}}).encode()
        return OAuthResponse(403, {"www-authenticate": header} if header else {}, body)

    result = call(refuse, "gmail_search")
    assert said in result.message
    assert "{" not in result.message


def test_header_names_are_read_in_any_case():
    # Gmail returns each name as the sender's mail server spelled it.
    original = raw_message(
        "in", FROM="ada@x.com", To="me@example.com", CC="bob@x.com", Subject="Hi"
    )
    original["payload"]["headers"] += [
        {"name": "Reply-to", "value": "desk@x.com"},
        {"name": "Message-Id", "value": "<in@x>"},
    ]
    mailbox = Mailbox(original)
    result = call(mailbox, "gmail_reply", message_id="in", body="Hi", reply_all=True)
    assert (result["to"], result["cc"]) == (["desk@x.com"], ["bob@x.com"])
    wire = base64.urlsafe_b64decode(mailbox.sent[0]["raw"])
    assert email.message_from_bytes(wire)["In-Reply-To"] == "<in@x>"


def test_a_tool_works_from_a_thread_with_a_running_loop():
    async def inside():
        return call(Mailbox(INBOUND), "gmail_read", thread_id="t1")

    assert asyncio.run(inside())["thread_id"] == "t1"
