"""Reflex chatbot UI backed by the LiteLLM Chat Completions API."""
import logging
import os
from typing import Any
from urllib.parse import quote

import httpx
import reflex as rx

logger = logging.getLogger(__name__)
NO_MCP_SERVER = "No MCP server"


def _litellm_url() -> str:
    return os.getenv("LITELLM_URL", "http://litellm-staging.dummydomain.com").rstrip("/")


def _litellm_headers() -> dict[str, str]:
    api_key = os.getenv("LITELLM_API_KEY", "")
    if not api_key:
        raise RuntimeError("LITELLM_API_KEY is not configured")
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def _responses_input(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    return [
        {"type": "message", "role": message["role"], "content": message["content"]}
        for message in messages
    ]


def _response_text(payload: dict[str, Any]) -> str:
    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text

    output = payload.get("output")
    if isinstance(output, list):
        text_parts = []
        tool_names = []
        for item in output:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "message" and item.get("role") == "assistant":
                content = item.get("content")
                if isinstance(content, list):
                    text_parts.extend(
                        part["text"]
                        for part in content
                        if isinstance(part, dict)
                        and part.get("type") in {"output_text", "text"}
                        and isinstance(part.get("text"), str)
                    )
                elif isinstance(content, str):
                    text_parts.append(content)
            elif item.get("type") in {"mcp_call", "function_call"}:
                name = item.get("name")
                if isinstance(name, str):
                    tool_names.append(name)

        if text_parts:
            return "".join(text_parts)
        if tool_names:
            names = ", ".join(tool_names)
            raise ValueError(
                "LiteLLM returned MCP tool call(s) without a final answer "
                f"({names}). Check the LiteLLM and MCP server logs."
            )
    raise ValueError(
        "LiteLLM returned no assistant text. Check the LiteLLM and MCP server logs."
    )


def _extract_mcp_server_aliases(payload: Any) -> list[str]:
    if not isinstance(payload, list):
        raise ValueError("MCP server list must be a JSON array")

    aliases = []
    for server in payload:
        if not isinstance(server, dict):
            continue
        alias = server.get("alias") or server.get("server_name")
        if isinstance(alias, str) and alias.strip():
            aliases.append(alias.strip())
    return sorted(set(aliases))


def _mcp_tool(server_alias: str) -> dict[str, Any]:
    tool: dict[str, Any] = {
        "type": "mcp",
        "server_label": server_alias,
        "server_url": f"litellm_proxy/mcp/{quote(server_alias, safe='')}",
        "require_approval": "never",
    }
    if server_alias == "es_mcp":
        tool["allowed_tools"] = [
            f"{server_alias}-list_indices",
            f"{server_alias}-search",
        ]
    return tool


ELASTICSEARCH_MCP_INSTRUCTIONS = (
    "Use the selected Elasticsearch MCP server to answer log queries. If the "
    "user asks to find an index and then fetch logs, call list_indices first, "
    "then call search using the exact index name returned. Pass query_body as "
    "a valid Elasticsearch Query DSL object; do not put the index name inside "
    "query_body. For recent logs, use a structure like "
    '{"size":20,"sort":[{"@timestamp":{"order":"desc"}}],'
    '"query":{"range":{"@timestamp":{"gte":"now-5m","lte":"now"}}}} '
    "and adjust the interval to the user's request. If no filter is requested, "
    'use {"size":20,"query":{"match_all":{}}}. Do not stop after listing '
    "indices when the user also asked to fetch logs."
)


class ChatState(rx.State):
    """Conversation state isolated to the current browser session."""

    models: list[str] = []
    selected_model: str = ""
    mcp_servers: list[str] = [NO_MCP_SERVER]
    selected_mcp_server: str = NO_MCP_SERVER
    mcp_error_message: str = ""
    messages: list[dict[str, str]] = []
    draft: str = ""
    loading: bool = False
    error_message: str = ""

    async def load_models(self) -> None:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{_litellm_url()}/v1/models",
                    headers=_litellm_headers(),
                )
                response.raise_for_status()
                payload = response.json()
            models = [
                item["id"]
                for item in payload.get("data", [])
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            ]
            self.models = sorted(set(models))
            if not self.selected_model and self.models:
                self.selected_model = self.models[0]
            self.error_message = "" if self.models else "No models are available."
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError):
            logger.exception("Unable to load chatbot models")
            self.models = []
            self.error_message = "Unable to load models from LiteLLM."

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{_litellm_url()}/v1/mcp/server",
                    headers=_litellm_headers(),
                )
                response.raise_for_status()
                aliases = _extract_mcp_server_aliases(response.json())
            self.mcp_servers = [NO_MCP_SERVER, *aliases]
            if self.selected_mcp_server not in self.mcp_servers:
                self.selected_mcp_server = NO_MCP_SERVER
            self.mcp_error_message = (
                "" if aliases else "No MCP servers are available to this API key."
            )
        except (httpx.HTTPError, RuntimeError, ValueError):
            logger.exception("Unable to load chatbot MCP servers")
            self.mcp_servers = [NO_MCP_SERVER]
            self.selected_mcp_server = NO_MCP_SERVER
            self.mcp_error_message = "Unable to load MCP servers from LiteLLM."

    def select_model(self, model: str) -> None:
        if model in self.models:
            self.selected_model = model

    def select_mcp_server(self, server: str) -> None:
        if server in self.mcp_servers:
            self.selected_mcp_server = server

    def set_draft(self, draft: str) -> None:
        self.draft = draft

    def new_chat(self) -> None:
        self.messages = []
        self.draft = ""
        self.error_message = ""

    async def send_message(self) -> None:
        prompt = self.draft.strip()
        if self.loading:
            return
        if not prompt:
            self.error_message = "Enter a message before sending."
            return
        if not self.selected_model:
            self.error_message = "Select a model before sending."
            return

        user_message = {"role": "user", "content": prompt}
        conversation = [*self.messages, user_message]
        self.messages = conversation
        self.draft = ""
        self.error_message = ""
        self.loading = True
        try:
            request_body: dict[str, Any] = {
                "model": self.selected_model,
                "input": _responses_input(conversation),
                "stream": False,
            }
            if self.selected_mcp_server != NO_MCP_SERVER:
                request_body["tools"] = [_mcp_tool(self.selected_mcp_server)]
                if self.selected_mcp_server == "es_mcp":
                    request_body["instructions"] = ELASTICSEARCH_MCP_INSTRUCTIONS

            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{_litellm_url()}/v1/responses",
                    headers=_litellm_headers(),
                    json=request_body,
                )
                response.raise_for_status()
                assistant_text = _response_text(response.json())
            self.messages = [*conversation, {"role": "assistant", "content": assistant_text}]
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as exc:
            logger.exception("Chatbot request failed")
            self.messages = self.messages[:-1]
            self.error_message = (
                str(exc)
                if isinstance(exc, ValueError)
                and str(exc).startswith("LiteLLM returned")
                else "LiteLLM could not complete the request."
            )
        finally:
            self.loading = False


def message_bubble(message: dict[str, str]) -> rx.Component:
    is_user = message["role"] == "user"
    return rx.hstack(
        rx.box(
            rx.vstack(
                rx.text(
                    rx.cond(is_user, "You", "Assistant"),
                    size="1",
                    weight="bold",
                    color="gray",
                ),
                rx.text(message["content"], white_space="pre-wrap"),
                align="start",
                spacing="1",
            ),
            max_width="85%",
            padding="0.85em 1em",
            border_radius="16px",
            background=rx.cond(is_user, "var(--accent-a3)", "var(--gray-a3)"),
        ),
        justify=rx.cond(is_user, "end", "start"),
        width="100%",
    )


def chat_page() -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.heading("LLM Chat", size="7"),
            rx.spacer(),
            rx.button("New chat", rx.icon("plus"), on_click=ChatState.new_chat, variant="soft"),
            width="100%",
            align="center",
        ),
        rx.cond(
            ChatState.error_message,
            rx.callout(ChatState.error_message, color_scheme="red", width="100%"),
        ),
        rx.vstack(
            rx.cond(
                ChatState.messages,
                rx.foreach(ChatState.messages, message_bubble),
                rx.center(
                    rx.vstack(
                        rx.icon("messages-square", size=32, color="var(--gray-9)"),
                        rx.text("Start a conversation", color="gray", weight="medium"),
                        rx.text("Choose a model and send a message to get started.", color="gray"),
                        align="center",
                        spacing="2",
                    ),
                    flex="1",
                ),
            ),
            width="100%",
            flex="1",
            min_height="520px",
            padding="1.75em",
            border="1px solid var(--gray-a6)",
            border_radius="20px",
            background="var(--color-panel)",
            align="stretch",
            overflow_y="auto",
        ),
        rx.form(
            rx.vstack(
                rx.hstack(
                    rx.select(
                        ChatState.models,
                        value=ChatState.selected_model,
                        on_change=ChatState.select_model,
                        placeholder="Select a model",
                        width="280px",
                    ),
                    rx.select(
                        ChatState.mcp_servers,
                        value=ChatState.selected_mcp_server,
                        on_change=ChatState.select_mcp_server,
                        width="280px",
                    ),
                    rx.spacer(),
                    rx.button(
                        "Clear history",
                        rx.icon("trash-2"),
                        on_click=ChatState.new_chat,
                        variant="ghost",
                        color_scheme="gray",
                    ),
                    width="100%",
                    align="center",
                ),
                rx.cond(
                    ChatState.mcp_error_message,
                    rx.text(ChatState.mcp_error_message, color="red", size="2"),
                ),
                rx.text(
                    "Selected MCP tools run automatically with this API key's permissions.",
                    color="gray",
                    size="1",
                ),
                rx.hstack(
                    rx.text_area(
                        value=ChatState.draft,
                        on_change=ChatState.set_draft,
                        placeholder="Ask a question...",
                        rows="4",
                        enter_key_submit=~ChatState.loading,
                        flex="1",
                        resize="vertical",
                    ),
                    rx.button(
                        rx.cond(ChatState.loading, "Sending...", "Send"),
                        type="submit",
                        disabled=ChatState.loading,
                        size="3",
                    ),
                    width="100%",
                    align="end",
                ),
                width="100%",
                spacing="3",
            ),
            on_submit=lambda _: ChatState.send_message(),
            width="100%",
            padding="1.25em",
            border="1px solid var(--gray-a6)",
            border_radius="20px",
            background="var(--color-panel)",
            box_shadow="0 8px 24px var(--gray-a3)",
        ),
        width="100%",
        max_width="1200px",
        min_height="100vh",
        padding="2em 1.5em",
        margin="auto",
        align="stretch",
        spacing="5",
    )


app = rx.App()
app.add_page(chat_page, route="/", on_load=ChatState.load_models)
