"""Apply a named launcher preset locally, without granting app actions."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from .phone_app_catalog import BUNDLE, local_app_catalog

WANTED = (
    "Antigravity", "App Store", "Apps", "Automator", "Books", "Brave Browser",
    "Calculator", "Calendar", "ChatGPT", "Chess", "Claude", "Clock", "Contacts",
    "DeepSeek Harness", "Dictionary", "Discord", "DOSBox", "Elmedia Video Player",
    "FaceTime", "Find My", "Font Book", "Freeform", "Games", "GitHub Copilot",
    "GitHub Desktop", "Home", "Image Capture", "iPhone Mirroring", "Journal",
    "Mail", "Maps", "Messages", "Mission Control", "Music", "Notes", "Ollama",
    "Passwords", "Phone", "Photo Booth", "Photos", "Podcasts", "Visual Studio Code",
)

ALIASES = {"Brave": "Brave Browser", "Code": "Visual Studio Code",
           "VS Code": "Visual Studio Code", "Apple Notes": "Notes",
           "Elmedia Player": "Elmedia Video Player"}
ENTRY = re.compile(r"(?m)^[ \t]*(?:export[ \t]+)?PHONE_LAUNCH_APPS[ \t]*=[^\n]*(?:\n|$)")


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def resolve(apps: tuple[tuple[str, str], ...]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    names = {_key(name): name for name in WANTED}
    names.update({_key(alias): name for alias, name in ALIASES.items()})
    matches: dict[str, set[str]] = {}
    for bundle, label in apps:
        name = names.get(_key(label))
        if name and len(bundle) <= 140 and BUNDLE.fullmatch(bundle):
            matches.setdefault(name, set()).add(bundle)
    # An ambiguous display name never silently authorizes two different apps.
    chosen = {next(iter(ids)) for ids in matches.values() if len(ids) == 1}
    return tuple(sorted(chosen)), tuple(name for name in WANTED if len(matches.get(name, ())) != 1)


def write_preset(env: Path, bundles: tuple[str, ...]) -> None:
    old = env.read_text(encoding="utf-8")
    clean = ENTRY.sub("", old).rstrip("\n")
    tmp: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=env.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(clean + "\nPHONE_LAUNCH_APPS=" + ",".join(bundles) + "\n")
        os.replace(tmp, env)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def main() -> None:
    apps, truncated, _ = local_app_catalog(refresh=True)
    bundles, missing = resolve(apps)
    if not bundles:
        raise SystemExit("No unambiguous preset matches. .env unchanged; run this on your Mac.")
    env = Path(__file__).resolve().parents[1] / ".env"
    if not env.is_file():
        raise SystemExit("Set up Mac Agent's .env first. No changes made.")
    write_preset(env, bundles)
    print(f"Added {len(bundles)} detected apps to the launch-only preset.")
    if missing:
        print("Not found or ambiguous: " + ", ".join(missing))
    if truncated:
        print("App discovery reached its scan limit.")


if __name__ == "__main__":
    main()
