"""Model providers for `ask`: a callable `complete(system, prompt)` that returns a `Completion`.

Anthropic and OpenAI adapters are included and import their SDK only when used (`pip install anthropic` or
`pip install openai`). Any other model works by passing a function with the same shape to `engine.ask`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass
class Completion:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


def anthropic_provider(model: str, max_tokens: int = 4096, api_key: str | None = None):
    try:
        import anthropic
    except ImportError as e:     # pragma: no cover
        raise RuntimeError("pip install anthropic to use an Anthropic model with `cellprose ask`") from e
    client = anthropic.Anthropic(api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"))

    def complete(system: str, prompt: str) -> Completion:
        r = client.messages.create(model=model, max_tokens=max_tokens, system=system,
                                   messages=[{"role": "user", "content": prompt}])
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        return Completion(text, r.usage.input_tokens, r.usage.output_tokens)
    return complete


def openai_provider(model: str, max_tokens: int = 4096, api_key: str | None = None):
    try:
        import openai
    except ImportError as e:     # pragma: no cover
        raise RuntimeError("pip install openai to use an OpenAI model with `cellprose ask`") from e
    client = openai.OpenAI(api_key=api_key or os.environ.get("OPENAI_API_KEY"))

    def complete(system: str, prompt: str) -> Completion:
        r = client.chat.completions.create(
            model=model, max_completion_tokens=max_tokens,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}])
        u = r.usage
        return Completion(r.choices[0].message.content or "", getattr(u, "prompt_tokens", 0),
                          getattr(u, "completion_tokens", 0))
    return complete


def get_provider(spec: str):
    """`anthropic:<model>` or `openai:<model>` (a bare model name starting with claude- or gpt- also works)."""
    kind, _, model = spec.partition(":")
    if not model:
        kind, model = ("anthropic" if spec.startswith("claude") else "openai"), spec
    if kind == "anthropic":
        return anthropic_provider(model)
    if kind == "openai":
        return openai_provider(model)
    raise ValueError(f"unknown provider {kind!r}; use anthropic:<model> or openai:<model>")
