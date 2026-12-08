"""Compatibility for the old Worker paths; no client/key or retry changes."""
LUNA = "gpt-6-luna"
RETIRED_TEXT_MODELS = frozenset({
    "gpt-4.1", "gpt-4.1-2025-04-14",
    "gpt-4o-mini", "gpt-4o-mini-2024-07-18",
})


def legacy_model(value):
    """Migrate only exact retired legacy runtime selectors."""
    model = str(value or "").strip()
    return LUNA if not model or model in RETIRED_TEXT_MODELS else model


def legacy_completion_limits(model, limit=None):
    if model == LUNA:
        # Luna otherwise defaults to medium reasoning, which can conflict with
        # legacy temperature and Chat Completions function-calling requests.
        return {"reasoning_effort": "none", **(
            {"max_completion_tokens": limit} if limit is not None else {})}
    return {"max_tokens": limit} if limit is not None else {}
