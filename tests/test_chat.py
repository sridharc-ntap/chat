import unittest

from chat import (
    _extract_mcp_server_aliases,
    _mcp_tool,
    _response_text,
    _responses_input,
)


class McpServerHelpersTest(unittest.TestCase):
    def test_extracts_unique_server_aliases(self) -> None:
        payload = [
            {"alias": "es_mcp", "server_name": "elasticsearch"},
            {"server_name": "metrics_mcp"},
            {"alias": "es_mcp"},
            {"server_id": "unusable-without-alias-or-name"},
        ]

        self.assertEqual(
            _extract_mcp_server_aliases(payload),
            ["es_mcp", "metrics_mcp"],
        )

    def test_rejects_non_array_server_response(self) -> None:
        with self.assertRaises(ValueError):
            _extract_mcp_server_aliases({"data": []})

    def test_scopes_chat_mcp_tool_to_selected_server(self) -> None:
        self.assertEqual(
            _mcp_tool("es_mcp"),
            {
                "type": "mcp",
                "server_label": "es_mcp",
                "server_url": "litellm_proxy/mcp/es_mcp",
                "require_approval": "never",
                "allowed_tools": ["es_mcp-list_indices", "es_mcp-search"],
            },
        )

    def test_reports_mcp_tool_call_without_final_answer(self) -> None:
        payload = {
            "output": [
                {
                    "type": "mcp_call",
                    "name": "es_mcp-search",
                }
            ]
        }

        with self.assertRaisesRegex(
            ValueError, "es_mcp-search.*Check the LiteLLM and MCP server logs"
        ):
            _response_text(payload)

    def test_extracts_responses_api_output_text(self) -> None:
        payload = {
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "Found logs."}],
                }
            ]
        }

        self.assertEqual(_response_text(payload), "Found logs.")

    def test_converts_chat_history_to_responses_input(self) -> None:
        messages = [
            {"role": "user", "content": "List indices"},
            {"role": "assistant", "content": "Found one index."},
        ]

        self.assertEqual(
            _responses_input(messages),
            [
                {"type": "message", "role": "user", "content": "List indices"},
                {
                    "type": "message",
                    "role": "assistant",
                    "content": "Found one index.",
                },
            ],
        )


if __name__ == "__main__":
    unittest.main()
