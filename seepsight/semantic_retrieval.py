"""Consent-gated NVIDIA semantic ranking for Ask Seepsight evidence.

This module is called only from the per-question NVIDIA consent path. It does
not persist embeddings or evidence. If the embedding endpoint is unavailable,
the caller can keep using the existing lexical retrieval context.
"""
import math
import os

import requests
import streamlit as st

EMBEDDINGS_URL = "https://integrate.api.nvidia.com/v1/embeddings"
EMBEDDING_MODEL = "nvidia/nemotron-3.5-embed-1b"
_MAX_PASSAGES = 48
_MAX_PASSAGE_CHARS = 3000
_MAX_SELECTED = 18


def _api_key():
    try:
        value = st.secrets.get("NVIDIA_API_KEY", "")
    except Exception:
        value = ""
    return str(value or os.getenv("NVIDIA_API_KEY", "")).strip()


def _embed(texts, input_type, api_key):
    if not texts:
        return []
    response = requests.post(
        EMBEDDINGS_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        json={
            "model": EMBEDDING_MODEL,
            "input": texts,
            "input_type": input_type,
            "encoding_format": "float",
            "truncate": "END",
        },
        timeout=(10, 60),
    )
    response.raise_for_status()
    payload = response.json()
    data = payload.get("data") or []
    data.sort(key=lambda item: item.get("index", 0))
    vectors = [item.get("embedding") for item in data]
    if len(vectors) != len(texts) or any(not isinstance(v, list) or not v for v in vectors):
        raise RuntimeError("NVIDIA semantic retrieval returned an incomplete embedding response.")
    return vectors


def _cosine(left, right):
    if len(left) != len(right):
        raise ValueError("Embedding dimensions did not match.")
    dot = sum(float(a) * float(b) for a, b in zip(left, right))
    left_norm = math.sqrt(sum(float(a) ** 2 for a in left))
    right_norm = math.sqrt(sum(float(b) ** 2 for b in right))
    if not left_norm or not right_norm:
        return 0.0
    return dot / (left_norm * right_norm)


def semantic_rank_context(question, context):
    """Return compact context with semantically ranked evidence rows.

    Only evidence lines are sent for passage embedding. Workspace scope is
    enforced by the caller's existing company-scoped retrieval before entry.
    No vectors or source records are stored.
    """
    original = str(context or "").strip()
    query = str(question or "").strip()
    if not original or not query:
        return original

    api_key = _api_key()
    if not api_key:
        raise RuntimeError("NVIDIA_API_KEY is not configured for semantic retrieval.")

    lines = original.splitlines()
    candidates = [
        (index, line.strip()[2:].strip())
        for index, line in enumerate(lines)
        if line.strip().startswith("- ") and len(line.strip()) > 4
    ][: _MAX_PASSAGES]
    if not candidates:
        return original

    passages = [text[:_MAX_PASSAGE_CHARS] for _, text in candidates]
    query_vectors = _embed([query[:1000]], "query", api_key)
    passage_vectors = _embed(passages, "passage", api_key)
    scored = [
        (_cosine(query_vectors[0], vector), index, passage)
        for (index, passage), vector in zip(candidates, passage_vectors)
    ]
    scored.sort(key=lambda item: item[0], reverse=True)
    selected = scored[:_MAX_SELECTED]
    selected_indexes = {index for _, index, _ in selected}

    # Keep company identity, currency, table headings, coverage warnings and
    # retrieval limitations. Replace the full row list with the best semantic
    # matches so the model receives a focused evidence pack.
    preserved = []
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("- "):
            continue
        if stripped and len(stripped) <= 1200:
            preserved.append((index, line))
    evidence_lines = [
        (index, "- " + passage)
        for score, index, passage in selected
    ]
    combined = sorted(preserved + evidence_lines, key=lambda item: item[0])
    result = "\n".join(line for _, line in combined)
    result += (
        "\n\nSemantic retrieval: NVIDIA "
        + EMBEDDING_MODEL
        + f" ranked {len(candidates)} candidate evidence rows; "
        + f"{len(selected_indexes)} highest-relevance rows were included. "
        + "This ranking prioritises evidence; it does not establish a finding by itself."
    )
    return result[:40000]
