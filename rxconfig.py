"""Reflex configuration for the standalone chatbot."""
import reflex as rx

config = rx.Config(
    app_name="chatbot",
    frontend_port=3000,
    backend_port=3000,
)
