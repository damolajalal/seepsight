# NVIDIA NIM connection for Seepsight

Seepsight uses NVIDIA NIM as an optional specialist review layer in **Ask Seepsight**. The procurement engine remains responsible for verified findings, calculations and source evidence. NVIDIA receives only the evidence retrieved for a question after the user explicitly consents and reviews the context.

## 1. Create an NVIDIA API key

1. Sign in to the [NVIDIA API Catalog](https://build.nvidia.com/).
2. Open [API Keys](https://build.nvidia.com/settings).
3. Generate a key and copy it once.

Never commit the key to GitHub, paste it into source code, or share it in a chat.

## 2. Add the key to Streamlit Cloud

Open the Seepsight app in Streamlit Community Cloud, then open **Settings → Secrets** and add:

```toml
NVIDIA_API_KEY = "your-nvidia-api-key"
NVIDIA_NIM_MODEL = "nvidia/llama-3.3-nemotron-super-49b-v1.5"
```

Save the secrets and allow the app to restart. `NVIDIA_NIM_MODEL` is optional; the application uses the listed Nemotron model by default. Keep the API key only in Streamlit Secrets or a trusted server-side secret store.

## 3. Use NVIDIA in Seepsight

1. Sign in to the company workspace and open **Ask Seepsight**.
2. Find **NVIDIA NIM specialist review**.
3. Enter a procurement question and tick the consent box.
4. Select **Prepare NVIDIA review**.
5. Review the exact retrieved evidence shown by Seepsight.
6. Select **Send reviewed evidence to NVIDIA NIM**.

The key stays on the server and is never sent to the browser. The application sends bounded, question-specific retrieved evidence rather than the full uploaded dataset. Responses containing numeric claims not found in the reviewed evidence are withheld.

NVIDIA NIM uses the hosted OpenAI-compatible chat completions endpoint at `https://integrate.api.nvidia.com/v1/chat/completions`. See the [NVIDIA LLM API reference](https://docs.api.nvidia.com/nim/reference/llm-apis) for available models and API details.

NVIDIA NIM is optional. If the key is not configured, Seepsight's existing analysis and Gemini experience continue to work.
