# NVIDIA NIM connection for Seepsight

Seepsight uses NVIDIA as an optional hosted intelligence layer in **Ask Seepsight**. Deterministic procurement calculations and saved source evidence remain authoritative. NVIDIA provides semantic retrieval and evidence-grounded Nemotron reasoning; it does not replace the procurement engine.

## 1. Configure the API key

1. Create an API key in the [NVIDIA API Catalog](https://build.nvidia.com/).
2. In Streamlit Community Cloud, open the Seepsight app's **Settings → Secrets**.
3. Add the key:

```toml
NVIDIA_API_KEY = "your-nvidia-api-key"
```

Keep the key only in Streamlit Secrets or another trusted server-side secret store. Never commit it, put it in browser code, or paste it into a chat.

The application default chat model is `nvidia/nemotron-3.5-lightning-30b-a3b`. `NVIDIA_NIM_MODEL` is optional and should only be set to a model currently available to the NVIDIA account. Do not copy retired model names from older setup notes.

## 2. Authorize company processing

A verified company owner must:

1. Sign in to the company's private Seepsight workspace.
2. Open **Settings**.
3. Read the **Ask Seepsight — NVIDIA processing** disclosure.
4. Select the authorization checkbox and **Authorize automatic NVIDIA processing**.

Authorization is recorded against the company workspace and accepting owner. If authorization cannot be verified, external processing is blocked.

## 3. Ask Seepsight

After owner authorization, open **Seepsight AI Agent** and ask a procurement question. For each question, Seepsight first produces its verified deterministic answer, retrieves relevant company-scoped evidence, and may send the question and bounded evidence to NVIDIA for semantic retrieval and Nemotron reasoning.

The complete uploaded dataset is not sent. Evidence context is bounded. NVIDIA responses that introduce unsupported numeric claims are withheld, and the verified Seepsight answer remains available if NVIDIA is unavailable or fails.

The NVIDIA API key stays server-side. Generated semantic embeddings are not persisted by Seepsight. NVIDIA's own service terms and request handling apply to information sent to its hosted service; company owners should review that disclosure before authorizing processing.

NVIDIA NIM is optional. Without a configured key or valid company authorization, the deterministic Seepsight answer continues to work. The separate **Ask Gemini Hybrid AI** page remains a distinct experience.

## Endpoint and model reference

The chat integration uses NVIDIA's OpenAI-compatible endpoint:

`https://integrate.api.nvidia.com/v1/chat/completions`

See the [NVIDIA LLM API reference](https://docs.api.nvidia.com/nim/reference/llm-apis) for current endpoint and model availability.