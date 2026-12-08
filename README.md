# LiteLLM Chat

This standalone Reflex application provides a browser chatbot backed by the
LiteLLM OpenAI-compatible API.

## Configuration

Set the LiteLLM URL and API key before starting the app:

```bash
export LITELLM_URL=http://localhost:4000
export LITELLM_API_KEY='<litellm-api-key>'
```

The key is read only by the server-side Reflex state handler. It is not placed
in browser state, rendered into the page, or logged.

## Run locally

```bash
cd chat
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
reflex run
```

Open `http://localhost:3000`. The app loads the available models from
`GET /v1/models`. Selecting a model applies it to subsequent requests.
It also lists MCP servers available to the configured API key from
`GET /v1/mcp/server`. Selecting a server adds its MCP tool to chat requests,
scoped to that server. For the `es_mcp` server, chat limits the available tools
to index listing and search so log queries do not select unrelated mapping or
shard operations.

Each message sends the complete current conversation to
`POST /v1/responses` as the `input` value, preserving context across turns.
When an MCP server is selected, LiteLLM automatically executes any tools the
model chooses to call, using the configured API key and that server's
permissions. For `es_mcp`, the app directs the model to list indices before
searching and to use the returned index name in a valid Elasticsearch query.
Select only MCP servers you trust.
`New chat` and `Clear history` remove the conversation from the current browser
session. No conversation history is stored in a database.

## Kubernetes and GitOps

The Helm chart is under `helm/`. The staging Argo CD application is
`gitops/apps/chat/staging.yaml` and deploys the app into the `chat-staging`
namespace. It connects to LiteLLM in `litellm-staging` and exposes the app
through the nginx Ingress at `chat-staging.dummydomain.com`.
The staging values configure Reflex to use the Ingress origin for its API and
deploy URLs, so browser WebSocket traffic stays on the Ingress port instead of
connecting directly to the container's port 3000.
Chat connects to LiteLLM through the internal
`staging-litellm-gateway.litellm-staging.svc.cluster.local:4000` service rather
than the public LiteLLM Ingress.

Kubernetes Secrets are namespace-scoped. Before syncing the Argo CD application,
create a chat-specific Secret in `chat-staging` containing a LiteLLM API key
(preferably a virtual key with only the permissions the app needs):

```bash
kubectl -n chat-staging create secret generic chat-litellm-api-key \
  --from-literal=api-key='<litellm-api-key>'
```

Configure `litellm.url` and the Secret name/key in `helm/values.yaml` or in
environment-specific Helm values. The Reflex app is loaded through the
`chatbot/` package; keep the app root free of `__init__.py` so Reflex can
resolve that entrypoint correctly.
