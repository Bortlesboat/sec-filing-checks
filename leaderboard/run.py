"""Collect one response per filing from a local model or a named free route."""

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
from .score import public_response

OLLAMA = "http://127.0.0.1:11434/api/"
OPENROUTER = "https://openrouter.ai/api/v1/"
HORDE = "https://oai.aihorde.net/v1/"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, body=None, key=None):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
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


def hosted(model, prompt, key):
    if not key:
        raise ValueError("Set OPENROUTER_API_KEY for a named free route")
    require_free(model, request(OPENROUTER + "models")["data"])
    body = {
        **chat_request(model, prompt),
        "reasoning": {"enabled": False, "exclude": True},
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
    choice = reply["choices"][0]
    return {
        "text": choice["message"].get("content") or "",
        "finish": choice["finish_reason"],
        "cost_usd": 0,
        "served_model": reply["model"],
        "backend": reply["provider"],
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


def collect(provider, model, path, *, plan=False, resume=False, key=None):
    batches = packets()
    meta = {"protocol": VERSION, "provider": provider, "model": model}
    if provider == "ollama":
        meta.update(installed_model(model))
    elif provider == "openrouter":
        require_free(model, request(OPENROUTER + "models")["data"])
    elif provider == "horde":
        horde_preflight(model)
    else:
        raise ValueError("Unknown provider")
    if plan:
        print(json.dumps({**meta, "requests": len(batches)}, indent=2))
        return
    if provider == "openrouter" and not key:
        raise ValueError("Set OPENROUTER_API_KEY for a named free route")
    if not path:
        raise ValueError("Provide --out with a new JSON path")
    if resume:
        run = json.loads(path.read_text(encoding="utf-8"))
        if any(run[k] != value for k, value in meta.items()):
            raise ValueError("The saved protocol or model differs")
        for acc, row in run["responses"].items():
            if row["prompt_sha256"] != batches[acc]["sha256"]:
                raise ValueError("Prompt changed since the run began")
    else:
        run = {**meta, "responses": {}}
        with path.open("x", encoding="utf-8") as out:
            json.dump(run, out, indent=2)
    for i, (acc, batch) in enumerate(batches.items(), 1):
        if acc in run["responses"]:
            continue
        if provider == "ollama":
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
        temp = path.with_suffix(path.suffix + ".part")
        with temp.open("x", encoding="utf-8") as out:
            json.dump(run, out, indent=2)
            out.write("\n")
        temp.replace(path)
        print(f"{i}/{len(batches)} {acc} {result['finish']}", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--ollama", metavar="TAG")
    group.add_argument("--openrouter", metavar="MODEL:free")
    group.add_argument("--horde", metavar="WORKER_MODEL")
    cli.add_argument("--plan", action="store_true", help="check availability without inference")
    cli.add_argument("--out", type=Path)
    cli.add_argument("--resume", action="store_true", help="skip saved requests after interruption")
    args = cli.parse_args()
    provider = next(p for p in ("ollama", "openrouter", "horde") if getattr(args, p))
    try:
        collect(
            provider,
            getattr(args, provider),
            args.out,
            plan=args.plan,
            resume=args.resume,
            key=os.getenv("OPENROUTER_API_KEY"),
        )
    except urllib.error.HTTPError as exc:
        # Avoid logging provider payloads, private request IDs and credentials.
        try:
            code = json.loads(exc.read(8192)).get("error", {}).get("code")
        except (AttributeError, ValueError):
            code = None
        label = code if isinstance(code, str) and re.fullmatch(r"[\w.-]{1,64}", code) else ""
        delay = exc.headers.get("Retry-After", "")
        hint = f" Retry after {delay} seconds." if delay.isdigit() else ""
        cli.error(f"HTTP {exc.code} {label}.{hint} Saved completions are preserved.")
    except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
