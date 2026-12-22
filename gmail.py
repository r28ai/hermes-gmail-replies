"""Charter's Gmail tools, sent through the Google sign-in Hermes keeps.

Charter knows Gmail: it builds the email Gmail expects and turns its answers into readable text.
Hermes holds the token: every request leaves through its OAuth service, so this plugin never has it.
"""

from __future__ import annotations

import asyncio
import contextvars
from collections.abc import Coroutine
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Any

import httpx
from charter import Tool, oauth_tool_factory
from charter.auth import StaticTokenProvider
from charter.packs.gmail.response_handlers import (
    extract_draft_text,
    extract_message_text,
    extract_thread_list,
    extract_thread_text,
)
from charter.packs.gmail.types import (
    DraftsCreateRequest,
    MessagesGetRequest,
    MessagesSendRequest,
    ThreadsGetRequest,
    ThreadsListRequest,
)
from charter.types import Path
from hermes_sdk import OAuthService
from pydantic import BaseModel, Field

CLIENT = "google"

# The pack's tools share one credential per process, which another plugin may have set. These are
# this plugin's own, built from the same schemas. Charter wants a token to put in the request;
# Hermes replaces it with the real one.
_gmail = oauth_tool_factory(
    pack="gmail",
    base_url="https://gmail.googleapis.com/",
    provider="google",
    credential_provider=StaticTokenProvider("held-by-hermes"),
    query_case="camel",
)


class SendAsListRequest(BaseModel):
    """API: https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.settings.sendAs/list"""

    userId: Annotated[str, Field("me"), Path()]


threads_list = _gmail(
    name="threads_list",
    args_schema=ThreadsListRequest,
    method="GET",
    url_template="gmail/v1/users/{userId}/threads",
    description="List Gmail threads.",
    response_handler=extract_thread_list,
)
threads_get = _gmail(
    name="threads_get",
    args_schema=ThreadsGetRequest,
    method="GET",
    url_template="gmail/v1/users/{userId}/threads/{id}",
    description="Read a Gmail thread.",
    response_handler=extract_thread_text,
)
messages_get = _gmail(
    name="messages_get",
    args_schema=MessagesGetRequest,
    method="GET",
    url_template="gmail/v1/users/{userId}/messages/{id}",
    description="Read one Gmail message.",
    response_handler=extract_message_text,
)
messages_send = _gmail(
    name="messages_send",
    args_schema=MessagesSendRequest,
    method="POST",
    url_template="gmail/v1/users/{userId}/messages/send",
    description="Send an email.",
    response_handler=extract_message_text,
)
drafts_create = _gmail(
    name="drafts_create",
    args_schema=DraftsCreateRequest,
    method="POST",
    url_template="gmail/v1/users/{userId}/drafts",
    description="Save a draft.",
    response_handler=extract_draft_text,
)
send_as_list = _gmail(
    name="send_as_list",
    args_schema=SendAsListRequest,
    method="GET",
    url_template="gmail/v1/users/{userId}/settings/sendAs",
    description="List the addresses the user can send from.",
)


# Hermes adds its own token and opens its own connection, and the body it hands back is decoded.
_HERMES_SETS = {"authorization", "host", "connection", "content-length", "accept-encoding"}
_NO_LONGER_TRUE = {"content-encoding", "content-length", "transfer-encoding"}


class _ThroughHermes(httpx.AsyncBaseTransport):
    """Hands each request to Hermes, which adds the token and sends it."""

    def __init__(self, oauth: OAuthService) -> None:
        self._oauth = oauth

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        content = await request.aread()
        answer = await asyncio.to_thread(
            self._oauth.request,
            CLIENT,
            request.method,
            str(request.url),
            content=content or None,
            headers=_without(_HERMES_SETS, request.headers),
        )
        return httpx.Response(
            answer.status, headers=_without(_NO_LONGER_TRUE, answer.headers), content=answer.body
        )


def _without(names: set[str], headers: Any) -> dict[str, str]:
    return {name: value for name, value in headers.items() if name.lower() not in names}


class Gmail:
    """One user's mailbox."""

    def __init__(self, oauth: OAuthService) -> None:
        self._transport = _ThroughHermes(oauth)

    async def call(self, tool: Tool, **arguments: Any) -> Any:
        async with httpx.AsyncClient(transport=self._transport) as client:
            return await tool.ainvoke(arguments, client=client)


def run(work: Coroutine[Any, Any, Any]) -> Any:
    """`work`'s result, from a tool or hook. Both are synchronous, and Hermes may call one from a
    thread whose event loop is already running."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(work)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(contextvars.copy_context().run, asyncio.run, work).result()
