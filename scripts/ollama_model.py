#!/usr/bin/env python3
"""Recommend a conservative local Qwen3 tag and optionally inspect its metadata."""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

GiB = 1024 ** 3
MODELS = ("qwen3:1.7b", "qwen3:4b", "qwen3:8b", "qwen3:14b")
MODEL_ENDPOINT = "http://127.0.0.1:11434/api/show"
METADATA_LIMIT = 1024 * 1024


def choose_model(ram_gib: float) -> str:
    if not math.isfinite(ram_gib) or ram_gib <= 0:
        raise ValueError("RAM must be a positive finite number of GiB.")
    if ram_gib < 8:
        return MODELS[0]
    if ram_gib < 16:
        return MODELS[1]
    if ram_gib < 32:
        return MODELS[2]
    return MODELS[3]


def mac_ram_gib() -> float:
    if sys.platform != "darwin":
        raise ValueError("RAM detection requires macOS; supply --ram-gib for a dry run.")
    try:
        output = subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "hw.memsize"], text=True, timeout=2
        )
        return int(output.strip()) / GiB
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise ValueError("Could not read Mac memory; supply --ram-gib to continue.") from error


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_tools(model: str) -> bool:
    if model not in MODELS:
        raise ValueError("Select a supported Qwen3 tag.")
    request = Request(
        MODEL_ENDPOINT,
        data=json.dumps({"model": model}).encode(),
        headers={"Content-Type": "application/json", "Accept-Encoding": "identity"},
        method="POST",
    )
    opener = build_opener(ProxyHandler({}), _NoRedirects())
    try:
        with opener.open(request, timeout=4) as response:
            raw = response.read(METADATA_LIMIT + 1)
        if len(raw) > METADATA_LIMIT:
            raise ValueError("Ollama metadata exceeds the inspection limit.")
        payload = json.loads(raw)
        advertised = payload.get("capabilities") if isinstance(payload, dict) else None
        if not isinstance(advertised, list):
            raise ValueError("Ollama did not report capabilities; update Ollama before checking.")
        return "tools" in advertised
    except (URLError, OSError) as error:
        raise ValueError("Could not inspect that local tag. Check Ollama and the installed model.") from error


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ram-gib", type=float, help="Override RAM for sizing or dry-run examples.")
    parser.add_argument("--model", choices=MODELS, help="Select a specific supported tag to inspect.")
    parser.add_argument("--tag-only", action="store_true", help="Print only the recommended tag.")
    parser.add_argument("--check", action="store_true", help="Check the installed model's local metadata.")
    args = parser.parse_args()
    if args.check and args.tag_only:
        parser.error("--check and --tag-only cannot be combined")
    try:
        model = args.model or choose_model(args.ram_gib if args.ram_gib is not None else mac_ram_gib())
        if args.tag_only:
            print(model)
        elif args.check:
            if not check_tools(model):
                print(f"{model}: Ollama did not advertise tool calling.", file=sys.stderr)
                return 1
            print(f"{model}: Ollama advertises tool calling; no tools were run.")
        else:
            print(f"Suggested local model: {model}")
            print(f"If you want to download it, run: ollama pull {model}")
            print(f"Then inspect capabilities: python3 scripts/ollama_model.py --check --model {model}")
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
