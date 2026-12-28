"""Collect one response per filing from a local model or a named hosted route."""

import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .protocol import LIMIT, SYSTEM, TEMPERATURE, VERSION, packets
from .providers import (
    ANTHROPIC_TEMPERATURE_MODELS,
    ANTHROPIC_VERSION,
    HOSTED,
    catalog,
    configure_chat,
    matches_served,
    openrouter_settings,
)
from .score import check_contributor, load_run, public_response, validate_run

OLLAMA = "http://127.0.0.1:11434/api/"
OPENROUTER = "https://openrouter.ai/api/v1/"
HORDE = "https://oai.aihorde.net/v1/"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, body=None, key=None, extra_headers=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    if extra_headers:
        headers.update(extra_headers)
    data = None if body is None else json.dumps(body).encode()
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with client.open(urllib.request.Request(url, data, headers), timeout=300) as response:
        return json.load(response, parse_float=Decimal)


def zero(value):
    try:
        return Decimal(str(value)) == 0
    except InvalidOperation:
        return False


def require_free(name, catalog):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+:free", name) or "latest" in name:
        raise ValueError("Choose one named, versioned model ending in :free")
    matches = [item for item in catalog if item["id"] == name]
    if len(matches) != 1:
        raise ValueError("Model missing or ambiguous in the current catalog")
    pricing = matches[0]["pricing"]
    if not {"prompt", "completion"} <= pricing.keys() or not all(map(zero, pricing.values())):
        raise ValueError("Could not verify zero prices for this model")
    return matches[0]


def openrouter_reasoning(model, catalog):
    entry = require_free(model, catalog)
    capabilities = entry.get("reasoning") or {}
    effort = openrouter_settings(model).get("reasoning_effort")
    if not effort:
        if capabilities.get("mandatory"):
            raise ValueError("This model requires reasoning. No reviewed setting for this route.")
        return {"enabled": False, "exclude": True}
    if capabilities.get("mandatory") is not True:
        raise ValueError("The model's reasoning requirement changed. Check the catalog.")
    if effort == "required":
        return {"enabled": True, "exclude": True}
    if effort not in (capabilities.get("supported_efforts") or []):
        raise ValueError("The model no longer advertises the requested reasoning effort")
    return {"effort": effort, "exclude": True}


def chat_request(model, prompt):
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "temperature": TEMPERATURE,
        "max_tokens": LIMIT,
        "stream": False,
    }


def horde_preflight(model):
    entries = request(HORDE + "models")["data"]
    if not any(
        m["id"] == model
        and m["top_provider"]["max_completion_tokens"] >= LIMIT
        and m["context_length"] >= 16384
        for m in entries
    ):
        raise ValueError("No matching Horde worker with room for the full prompt and reply")


def horde(model, prompt):
    body = chat_request(model, prompt)
    body["horde"] = {
        "include_reasoning": False,
        "max_context_length": 16384,
        "context_fit": "reject",
    }
    reply = request(HORDE + "chat/completions", body)
    if reply.get("x_horde", {}).get("context_adjustments"):
        raise ValueError("Volunteer server reported context adjustments")
    if reply.get("model") != model:
        raise ValueError("Returned model ID did not match the requested route")
    if not zero(reply.get("usage", {}).get("cost", 0)):
        raise ValueError("Unexpected charge on anonymous endpoint")
    choice = reply["choices"][0]
    return {
        "text": choice["message"].get("content") or "",
        "finish": choice["finish_reason"],
        "served_model": reply["model"],
        "backend": "AI Horde",
    }


def final_answer(reply):
    """Retain only the final text and finish status, never private reasoning or IDs."""
    choices = reply.get("choices")
    if not isinstance(choices, list) or len(choices) != 1:
        raise ValueError("Expected one completion")
    choice = choices[0]
    text = choice["message"].get("content")
    if text is None and choice["finish_reason"] in {"length", "content_filter"}:
        text = ""
    if not isinstance(text, str) or re.search(r"</?think(?:ing)?>", text, re.IGNORECASE):
        raise ValueError("Expected final answer text without private reasoning")
    return {"text": text, "finish": choice["finish_reason"]}


def hosted(model, prompt, key):
    if not key:
        raise ValueError("Set OPENROUTER_API_KEY for a named free route")
    reasoning = openrouter_reasoning(model, request(OPENROUTER + "models")["data"])
    body = {
        **chat_request(model, prompt),
        "reasoning": reasoning,
        "provider": {
            "allow_fallbacks": False,
            "max_price": {"prompt": 0, "completion": 0, "request": 0},
        },
    }
    reply = request(OPENROUTER + "chat/completions", body, key)
    if not zero(reply.get("usage", {}).get("cost")):
        raise ValueError("Missing or nonzero cost receipt. Stopping immediately.")
    # Some providers return the canonical model ID without the routing suffix.
    if reply.get("model") not in (model, model.removesuffix(":free")):
        raise ValueError("Response model differs from the requested model")
    return {
        **final_answer(reply),
        "cost_usd": 0,
        "served_model": reply["model"],
        "backend": reply["provider"],
    }


ANTHROPIC_STOP = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "refusal": "content_filter",
}


def anthropic_chat(model, prompt, connection):
    """Send one Messages API request to Anthropic and retain only final text.

    Claude 5.x models deprecate temperature. Haiku 5.5 supports disabling
    thinking; Sonnet 5.6 and Opus 5.6 require adaptive thinking, pinned to
    low effort with thinking blocks discarded before saving.
    """
    endpoint, key = connection
    effort = HOSTED["anthropic"].settings(model)["reasoning_effort"]
    body = {
        "model": model,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": LIMIT,
    }
    if model in ANTHROPIC_TEMPERATURE_MODELS:
        body["temperature"] = TEMPERATURE
    if effort == "none":
        body["thinking"] = {"type": "disabled"}
    else:
        body["thinking"] = {"type": "adaptive"}
        body["output_config"] = {"effort": effort}
    headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
    reply = request(endpoint, body, None, headers)
    if reply.get("error") or not matches_served("anthropic", model, reply.get("model")):
        raise ValueError("Missing completion or unexpected served model")
    blocks = reply.get("content")
    if not isinstance(blocks, list):
        raise TypeError("Expected content blocks in Anthropic response")
    parts = []
    for block in blocks:
        if not isinstance(block, dict):
            raise TypeError("Unexpected content block in Anthropic response")
        kind = block.get("type")
        if kind in {"thinking", "redacted_thinking"}:
            if effort == "none":
                raise ValueError("Expected final answer text without private reasoning")
            continue
        if kind == "text":
            if not isinstance(block.get("text"), str):
                raise TypeError("Expected text string in Anthropic response")
            parts.append(block["text"])
    text = "".join(parts)
    if re.search(r"</?think(?:ing)?>", text, re.IGNORECASE):
        raise ValueError("Expected final answer text without private reasoning")
    finish = ANTHROPIC_STOP.get(reply.get("stop_reason"))
    if not finish:
        raise ValueError("Unexpected Anthropic stop_reason")
    return {
        "text": text,
        "finish": finish,
        "served_model": reply["model"],
        "backend": HOSTED["anthropic"].name,
    }


def account_chat(provider, model, prompt, connection):
    """Send only to the chosen account. Never infer a zero charge from missing usage."""
    if provider == "anthropic":
        return anthropic_chat(model, prompt, connection)
    endpoint, key = connection
    body = configure_chat(provider, chat_request(model, prompt))
    reply = request(endpoint, body, key)
    if reply.get("error") or not matches_served(provider, model, reply.get("model")):
        raise ValueError("Missing completion or unexpected served model")
    for fields in (reply, reply.get("usage") or {}):
        for field in ("cost", "cost_usd"):
            if field in fields and not zero(fields[field]):
                raise ValueError("Provider reported a charge or an invalid cost. Check billing.")
    return {
        **final_answer(reply),
        "served_model": reply["model"],
        "backend": HOSTED[provider].name,
    }


def installed_model(model):
    if "cloud" in model.lower() or "remote" in model.lower():
        raise ValueError("Only locally installed Ollama weights are supported")
    matches = [m for m in request(OLLAMA + "tags")["models"] if m["name"] == model]
    if len(matches) != 1:
        raise ValueError("Use an exact locally installed name from ollama list")
    m = matches[0]
    config = request(OLLAMA + "show", {"model": model})
    if any(entry.get(k) for entry in [m, config] for k in ("remote_host", "remote_model")):
        raise ValueError("Remote Ollama model rejected")
    if not m["size"] or not m["details"].get("quantization_level"):
        raise ValueError("No local weight information")
    return {
        "runtime": request(OLLAMA + "version")["version"],
        "digest": m["digest"],
        "quantization": m["details"]["quantization_level"],
    }


def local(model, prompt):
    reply = request(
        OLLAMA + "generate",
        {
            "model": model,
            "system": SYSTEM,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "options": {"temperature": TEMPERATURE, "num_ctx": 16384, "num_predict": LIMIT},
        },
    )
    if reply["model"] != model or not reply["done"]:
        raise ValueError("Incomplete response or unexpected model")
    return {"text": reply["response"], "finish": reply["done_reason"]}


def collect(
    provider,
    model,
    path,
    *,
    plan=False,
    resume=False,
    key=None,
    confirmation=None,
    contributor=None,
):
    batches = packets()
    meta = {"protocol": VERSION, "provider": provider, "model": model}
    spec = HOSTED.get(provider)
    if contributor is not None:
        check_contributor(contributor)
        meta["contributor"] = contributor
    if confirmation and (not spec or confirmation != spec.access):
        raise ValueError("The account confirmation does not match this route")
    if provider == "ollama":
        meta.update(installed_model(model))
    elif provider == "openrouter":
        openrouter_reasoning(model, request(OPENROUTER + "models")["data"])
        meta.update(openrouter_settings(model))
    elif provider == "horde":
        horde_preflight(model)
    elif spec:
        meta.update(spec.settings(model))
    else:
        raise ValueError("Unknown provider")
    if plan:
        details = {**meta, "requests": len(batches)}
        if spec:
            details.update(
                check="offline model list only",
                environment=spec.environment,
                requires="--confirm-" + spec.access,
                max_output_tokens=LIMIT * len(batches),
                interval_seconds=spec.interval,
            )
        print(json.dumps(details, indent=2))
        return
    if provider == "openrouter" and not key:
        raise ValueError("Set OPENROUTER_API_KEY for a named free route")
    if not path:
        raise ValueError("Provide --out with a new JSON path")
    connection = spec.connection(confirmation) if spec else None
    temp = path.with_suffix(path.suffix + ".part")
    if temp.exists():
        raise ValueError("Inspect the interrupted .part file before resuming")
    if resume:
        run = load_run(path)
        if {k: v for k, v in run.items() if k != "responses"} != meta:
            raise ValueError("The saved run settings differ")
        known = {acc: batch for acc, batch in batches.items() if acc in run["responses"]}
        validate_run(run, known)
    else:
        run = {**meta, "responses": {}}
        with path.open("x", encoding="utf-8") as out:
            json.dump(run, out, indent=2)
    for i, (acc, batch) in enumerate(batches.items(), 1):
        if acc in run["responses"]:
            continue
        if spec:
            if run["responses"]:
                time.sleep(spec.interval)
            result = account_chat(provider, model, batch["prompt"], connection)
        elif provider == "ollama":
            result = local(model, batch["prompt"])
        else:
            if run["responses"]:
                time.sleep(3.2)
            if provider == "openrouter":
                result = hosted(model, batch["prompt"], key)
            else:
                result = horde(model, batch["prompt"])
        if result["finish"] not in {"stop", "length", "content_filter"}:
            raise ValueError("No completion received. Check the service before resuming.")
        run["responses"][acc] = {
            "prompt_sha256": batch["sha256"],
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **public_response(result, batch["questions"]),
        }
        with temp.open("x", encoding="utf-8") as out:
            json.dump(run, out, indent=2)
            out.write("\n")
        temp.replace(path)
        print(f"{i}/{len(batches)} {acc} {result['finish']}", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--ollama", metavar="TAG")
    group.add_argument("--openrouter", metavar="MODEL:free")
    group.add_argument("--horde", metavar="WORKER_MODEL")
    for route, spec in HOSTED.items():
        group.add_argument("--" + route, metavar="MODEL", help=spec.name)
    group.add_argument(
        "--list-hosted", action="store_true", help="list account-based routes offline"
    )
    access = cli.add_mutually_exclusive_group()
    access.add_argument(
        "--confirm-free-tier",
        dest="confirmation",
        action="store_const",
        const="free-tier",
        help="I checked this account cannot bill overages",
    )
    access.add_argument(
        "--confirm-trial",
        dest="confirmation",
        action="store_const",
        const="trial",
        help="I checked this is a trial with paid usage disabled",
    )
    access.add_argument(
        "--confirm-paid-api",
        dest="confirmation",
        action="store_const",
        const="paid-api",
        help="I checked billing or credits for this paid API account",
    )
    cli.add_argument("--contributor", help="optional public GitHub handle for attribution")
    cli.add_argument("--plan", action="store_true", help="check the route without inference")
    cli.add_argument("--out", type=Path)
    cli.add_argument("--resume", action="store_true", help="skip saved requests after interruption")
    args = cli.parse_args()
    if args.list_hosted:
        print(json.dumps(catalog(), indent=2))
        return
    provider = next(p for p in ("ollama", "openrouter", "horde", *HOSTED) if getattr(args, p))
    try:
        collect(
            provider,
            getattr(args, provider),
            args.out,
            plan=args.plan,
            resume=args.resume,
            key=os.getenv("OPENROUTER_API_KEY")
            if provider == "openrouter" and not args.plan
            else None,
            confirmation=args.confirmation,
            contributor=args.contributor,
        )
    except urllib.error.HTTPError as exc:
        # Avoid logging provider payloads, private request IDs and credentials.
        delay = exc.headers.get("Retry-After", "")
        hint = f" Retry after {delay} seconds." if re.fullmatch(r"[0-9]{1,7}", delay) else ""
        cli.error(f"HTTP {exc.code}.{hint} Saved completions are preserved. Use --resume.")
    except (OSError, KeyError, IndexError, AttributeError, TypeError, UnicodeError):
        cli.error("Connection, response or file error. Check saved replies before resuming.")
    except ValueError as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
