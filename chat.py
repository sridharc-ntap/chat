"""Reflex chatbot UI backed by the llm-api-router Responses API."""
import logging
import os
from typing import Any

import httpx
import reflex as rx

logger = logging.getLogger(__name__)


def _router_url() -> str:
    return os.getenv("LLM_API_ROUTER_API_URL", "http://localhost:8000").rstrip("/")


def _router_headers() -> dict[str, str]:
    api_key = os.getenv("LLM_API_ROUTER_API_KEY", "")
    if not api_key:
        raise RuntimeError("LLM_API_ROUTER_API_KEY is not configured")
    return {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }


def _response_text(payload: dict[str, Any]) -> str:
    output_text = payload.get("output_text")
    if isinstance(output_text, str) and output_text:
        return output_text

    parts: list[str] = []
    for item in payload.get("output", []):
        if not isinstance(item, dict):
            continue
        for content in item.get("content", []):
            if not isinstance(content, dict):
                continue
            text = content.get("text")
            if isinstance(text, str):
                parts.append(text)
    if parts:
        return "".join(parts)
    raise ValueError("Responses API returned no text output")


class ChatState(rx.State):
    """Conversation state isolated to the current browser session."""

    models: list[str] = []
    selected_model: str = ""
    messages: list[dict[str, str]] = []
    draft: str = ""
    loading: bool = False
    error_message: str = ""

    async def load_models(self) -> None:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(
                    f"{_router_url()}/v1/models",
                    headers=_router_headers(),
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
            self.error_message = "Unable to load models from the LLM router."

    def select_model(self, model: str) -> None:
        if model in self.models:
            self.selected_model = model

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
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{_router_url()}/v1/responses",
                    headers=_router_headers(),
                    json={
                        "model": self.selected_model,
                        "input": conversation,
                        "stream": False,
                    },
                )
                response.raise_for_status()
                assistant_text = _response_text(response.json())
            self.messages = [*conversation, {"role": "assistant", "content": assistant_text}]
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError):
            logger.exception("Chatbot request failed")
            self.messages = self.messages[:-1]
            self.error_message = "The router could not complete the request."
        finally:
            self.loading = False


def message_bubble(message: dict[str, str]) -> rx.Component:
    is_user = message["role"] == "user"
    return rx.hstack(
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
        justify=rx.cond(is_user, "end", "start"),
        width="100%",
    )


def chat_page() -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.vstack(
                rx.heading("LLM Chat", size="7"),
                rx.text("Chat with the models configured in llm-api-router.", color="gray"),
                align="start",
                spacing="1",
            ),
            rx.spacer(),
            rx.button("New chat", rx.icon("plus"), on_click=ChatState.new_chat, variant="soft"),
            width="100%",
            align="start",
        ),
        rx.hstack(
            rx.select(
                ChatState.models,
                value=ChatState.selected_model,
                on_change=ChatState.select_model,
                placeholder="Select a model",
                width="280px",
            ),
            rx.button("Clear history", on_click=ChatState.new_chat, variant="ghost"),
            width="100%",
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
                    rx.text("Start a conversation.", color="gray"),
                    flex="1",
                ),
            ),
            width="100%",
            flex="1",
            min_height="420px",
            padding="1.5em",
            border="1px solid var(--gray-a5)",
            border_radius="var(--radius-3)",
            align="stretch",
            overflow_y="auto",
        ),
        rx.form(
            rx.hstack(
                rx.text_area(
                    value=ChatState.draft,
                    on_change=ChatState.set_draft,
                    placeholder="Ask a question...",
                    rows="3",
                    flex="1",
                ),
                rx.button(
                    rx.cond(ChatState.loading, "Sending...", "Send"),
                    type="submit",
                    disabled=ChatState.loading,
                ),
                width="100%",
                align="end",
            ),
            on_submit=lambda _: ChatState.send_message(),
            width="100%",
        ),
        width="100%",
        max_width="960px",
        min_height="100vh",
        padding="2em",
        margin="auto",
        align="stretch",
    )


app = rx.App()
app.add_page(chat_page, route="/", on_load=ChatState.load_models)
