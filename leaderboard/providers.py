"""Named chat endpoints whose free access depends on the contributor's account."""

import os
import re
from dataclasses import dataclass

# Pin settings by route so the scorer can validate logs without a live catalog.
# "required" means the model offers no selectable level of effort.
OPENROUTER_REASONING = {
    "recursive/flint-v1.1:free": "required",
    "z-ai/glm-5.3:free": "low",
    "prime-intellect/intellect-4:free": "low",
    "liquid/lfm-3-1.7b:free": "required",
}


def openrouter_settings(model):
    effort = OPENROUTER_REASONING.get(model)
    return {"reasoning_effort": effort} if effort else {}


@dataclass(frozen=True)
class Provider:
    name: str
    endpoint: str
    key_env: str
    models: dict[str, str]  # Exact model ID -> requested reasoning effort
    interval: float
    access: str = "free-tier"

    @property
    def environment(self):
        names = [self.key_env]
        if "{account}" in self.endpoint:
            names.append("CLOUDFLARE_ACCOUNT_ID")
        return names

    def settings(self, model):
        if model not in self.models:
            raise ValueError(f"Unknown {self.name} model. See --list-hosted")
        return {"declared_access": self.access, "reasoning_effort": self.models[model]}

    def connection(self, confirmation):
        # These APIs can also bill paid accounts. Never infer entitlement from a key.
        if confirmation != self.access:
            if self.access == "paid-api":
                raise ValueError(
                    f"Check billing or credits first. Only use --confirm-{self.access} when "
                    f"authorized to run paid {self.name} API requests"
                )
            raise ValueError(
                f"Check billing first. Only use --confirm-{self.access} with a "
                f"{self.name} account that cannot incur charges"
            )
        endpoint = self.endpoint
        if "{account}" in endpoint:
            account = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
            if not re.fullmatch(r"[0-9a-fA-F]{32}", account):
                raise ValueError("Set CLOUDFLARE_ACCOUNT_ID to the account's 32 hex digits")
            endpoint = endpoint.format(account=account)
        key = os.getenv(self.key_env, "")
        if not re.fullmatch(r"[!-~]+", key):
            raise ValueError(f"Set {self.key_env} in the local environment")
        return endpoint, key


ANTHROPIC_VERSION = "2023-06-01"
# Models that still accept the temperature parameter in the Messages API.
ANTHROPIC_TEMPERATURE_MODELS = frozenset(
    {
        "claude-sonnet-4-6",
        "claude-opus-4-6",
        "claude-opus-4-5-20251101",
        "claude-haiku-4-5-20251001",
    }
)

HOSTED = {
    "anthropic": Provider(
        "Anthropic",
        "https://api.anthropic.com/v1/messages",
        "ANTHROPIC_API_KEY",
        {
            "claude-opus-5-6": "low",
            "claude-sonnet-5-6": "low",
            "claude-opus-5-5": "low",
            "claude-sonnet-5-5": "low",
            "claude-haiku-5-5": "none",
            "claude-opus-5": "none",
            "claude-sonnet-5": "none",
            "claude-opus-4-8": "none",
            "claude-opus-4-7": "none",
            "claude-sonnet-4-6": "none",
            "claude-opus-4-6": "none",
            "claude-opus-4-5-20251101": "none",
            "claude-haiku-4-5-20251001": "none",
        },
        1.0,
        access="paid-api",
    ),
    "cloudflare": Provider(
        "Cloudflare Workers AI",
        "https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions",
        "CLOUDFLARE_API_TOKEN",
        {
            "@cf/mistralai/mistral-small-3.1-24b-instruct": "provider-default",
            "@cf/ibm-granite/granite-4.0-h-micro": "provider-default",
            "@cf/meta/llama-3.3-70b-instruct-fp8-fast": "provider-default",
            "@cf/google/gemma-4-26b-a4b-it": "provider-default",
        },
        3.2,
    ),
    "groq": Provider(
        "Groq",
        "https://api.groq.com/openai/v1/chat/completions",
        "GROQ_API_KEY",
        {
            "qwen/qwen3.8-27b": "none",
            "openai/gpt-oss-20b": "low",
            "openai/gpt-oss-120b": "low",
        },
        21,
    ),
    "gemini": Provider(
        "Gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "GEMINI_API_KEY",
        {"gemini-3.1-flash-lite": "minimal"},
        13,
    ),
    "cerebras": Provider(
        "Cerebras (trial)",
        "https://api.cerebras.ai/v1/chat/completions",
        "CEREBRAS_API_KEY",
        {"qwen-3.8-27b": "none", "gpt-oss-120b": "low"},
        13,
        access="trial",
    ),
}


def catalog():
    return {
        "--" + route: {
            "models": list(spec.models),
            "environment": spec.environment,
            "requires": "--confirm-" + spec.access,
        }
        for route, spec in HOSTED.items()
    }


def configure_chat(route, body):
    """Apply provider-specific parameter names to one fixed protocol request."""
    effort = HOSTED[route].settings(body["model"])["reasoning_effort"]
    if effort != "provider-default":
        body["reasoning_effort"] = effort
    if route in {"groq", "cerebras"}:
        body["max_completion_tokens"] = body.pop("max_tokens")
    if route == "groq":
        body["include_reasoning"] = False
    if route == "cerebras" and effort == "low":
        body["reasoning_format"] = "parsed"
    return body


def served_ids(route, model):
    # Google may return the resource name rather than its bare model ID.
    return {model, "models/" + model} if route == "gemini" else {model}


def matches_served(route, model, served):
    if not isinstance(served, str) or not served:
        return False
    if served in served_ids(route, model):
        return True
    return bool(route == "anthropic" and re.fullmatch(re.escape(model) + r"-\d{8}", served))
