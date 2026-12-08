import unittest

from chat import _extract_mcp_server_aliases, _mcp_tool, _response_text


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
                "server_label": "chat_mcp",
                "server_url": "litellm_proxy/mcp/es_mcp",
                "require_approval": "never",
                "allowed_tools": ["es_mcp-list_indices", "es_mcp-search"],
            },
        )

    def test_reports_mcp_tool_call_without_final_answer(self) -> None:
        payload = {
            "choices": [
                {
                    "finish_reason": "tool_calls",
                    "message": {
                        "content": None,
                        "tool_calls": [
                            {
                                "function": {"name": "es_mcp-search"},
                            }
                        ],
                    },
                }
            ]
        }

        with self.assertRaisesRegex(
            ValueError, "es_mcp-search.*Check the LiteLLM and MCP server logs"
        ):
            _response_text(payload)


if __name__ == "__main__":
    unittest.main()
