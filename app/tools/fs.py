from __future__ import annotations

import asyncio
import csv
import io
import os
from pathlib import Path
from typing import Any

from ..config import settings
from ..llm import ollama
from ..safety import ToolError, delete_target, deletion_identity, queue_confirmation, rel, resolve_safe
from .base import Tool, prop

SKIP_DIRS = {"node_modules", "__pycache__", ".git", ".venv"}
MAX_READ_BYTES = 2_000_000
Args = dict[str, Any]


def _size(p: Path) -> str:
    try:
        n = float(p.stat().st_size)
    except OSError:
        return "?"
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f}{unit}" if unit == "B" else f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"


def _tree(root: Path, depth: int, limit: int = 200) -> str:
    lines: list[str] = []

    def walk(d: Path, level: int) -> None:
        try:
            entries = sorted(d.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except PermissionError:
            lines.append("  " * level + "[permission denied]")
            return
        for p in entries:
            if p.name.startswith("."):
                continue
            if len(lines) >= limit:
                lines.append("... truncated")
                return
            if p.is_dir() and not p.is_symlink():
                lines.append(f"{'  ' * level}{p.name}/")
                if level + 1 < depth:
                    walk(p, level + 1)
            else:
                lines.append(f"{'  ' * level}{p.name} ({_size(p)})")

    walk(root, 0)
    return "\n".join(lines) or "(empty)"


def _extract(path: Path, limit: int) -> str:
    if not path.is_file():
        raise ToolError(f"not a file: {rel(path)}")
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        parts: list[str] = []
        total = 0
        for page in PdfReader(str(path)).pages[:40]:
            text = page.extract_text() or ""
            parts.append(text)
            total += len(text)
            if total >= limit:
                break
        out = "\n".join(parts).strip()
        if not out:
            raise ToolError("PDF has no extractable text (scanned?)")
        return out[:limit]
    if path.suffix.lower() == ".csv":
        rows: list[str] = []
        with path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            for i, row in enumerate(reader):
                if i >= 200:
                    rows.append(f"... truncated at {i} rows")
                    break
                rows.append(" | ".join(row))
        return "\n".join(rows)[:limit]
    with path.open("rb") as f:
        raw = f.read(MAX_READ_BYTES)
    if b"\x00" in raw[:4096]:
        raise ToolError("binary file; cannot read as text")
    return raw.decode("utf-8", errors="replace")[:limit]


def _search(root: Path, query: str, ext: str) -> list[str]:
    q, e = query.lower(), ext.lower().lstrip(".")
    hits: list[str] = []
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS]
        for name in (*dirnames, *filenames):
            scanned += 1
            low = name.lower()
            if q in low and (not e or low.endswith("." + e)):
                hits.append(rel(Path(dirpath) / name))
                if len(hits) >= 50:
                    return hits
            if scanned > 20000:
                return hits
    return hits


async def list_dir(a: Args) -> str:
    p = resolve_safe(a.get("path") or ".")
    if not p.is_dir():
        raise ToolError(f"not a directory: {rel(p)}")
    depth = max(1, min(int(a.get("depth") or 2), 4))
    return f"{rel(p)}/\n" + await asyncio.to_thread(_tree, p, depth)


async def search_files(a: Args) -> str:
    root = resolve_safe(a.get("path") or ".")
    if not root.is_dir():
        raise ToolError(f"not a directory: {rel(root)}")
    query, ext = a.get("query") or "", a.get("ext") or ""
    if not query and not ext:
        raise ToolError("provide query and/or ext")
    hits = await asyncio.to_thread(_search, root, query, ext)
    return "\n".join(hits) if hits else "no matches"


async def read_file(a: Args) -> str:
    p = resolve_safe(a["path"])
    limit = max(200, min(int(a.get("max_chars") or 6000), 12000))
    text = await asyncio.to_thread(_extract, p, limit)
    return f"{rel(p)}:\n{text}"


async def summarize_file(a: Args) -> str:
    p = resolve_safe(a["path"])
    text = await asyncio.to_thread(_extract, p, 10000)
    chunks = [text[i : i + 3000] for i in range(0, len(text), 3000)][:4]
    focus = (a.get("focus") or "").strip()
    system = "Summarize the text faithfully in at most 5 short bullet points. Do not add facts."
    if focus:
        system += f" Focus on: {focus}."
    parts = [await ollama.complete(c, system, 220) for c in chunks]
    merged = parts[0]
    if len(parts) > 1:
        merged = await ollama.complete("\n".join(parts), "Merge these partial summaries into one summary of at most 6 bullet points.", 300)
    note = " (first ~10k characters only)" if len(text) >= 10000 else ""
    return f"Summary of {rel(p)}{note}:\n{merged}"


async def summarize_folder(a: Args) -> str:
    p = resolve_safe(a.get("path") or ".")
    if not p.is_dir():
        raise ToolError(f"not a directory: {rel(p)}")
    depth = max(1, min(int(a.get("depth") or 2), 4))
    tree = await asyncio.to_thread(_tree, p, depth)
    focus = (a.get("focus") or "").strip()
    system = "Summarize the contents of this folder structure faithfully in at most 6 short bullet points. Describe what kinds of files and subfolders are present. Do not invent file contents."
    if focus:
        system += f" Focus on: {focus}."
    summary = await ollama.complete(tree, system, 300)
    return f"Folder summary of {rel(p)}:\n{summary}\n\n{tree}"


async def make_dir(a: Args) -> str:
    p = resolve_safe(a["path"], write=True)
    await asyncio.to_thread(p.mkdir, parents=True, exist_ok=True)
    return f"Created folder {rel(p)}"


async def write_file(a: Args) -> str:
    p = resolve_safe(a["path"], write=True)
    content = str(a.get("content", ""))
    append = bool(a.get("append"))
    if len(content.encode()) > 1_000_000:
        raise ToolError("content too large (1MB limit)")
    if p.is_dir():
        raise ToolError(f"{rel(p)} is a folder")

    def _write() -> None:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a" if append else "w", encoding="utf-8") as f:
            f.write(content)

    await asyncio.to_thread(_write)
    return f"{'Appended to' if append else 'Wrote'} {rel(p)} ({len(content)} chars) [file: {rel(p)}]"


async def move_path(a: Args) -> str:
    src = resolve_safe(a["src"], write=True)
    dst = resolve_safe(a["dst"], write=True)
    if src == settings.workspace:
        raise ToolError("cannot move the workspace root")
    if not src.exists():
        raise ToolError(f"not found: {rel(src)}")
    if dst.exists():
        raise ToolError(f"destination exists: {rel(dst)}")

    def _move() -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)

    await asyncio.to_thread(_move)
    return f"Moved {rel(src)} -> {rel(dst)}"


async def delete_path(a: Args) -> str:
    p = resolve_safe(a["path"], write=True)
    if p == settings.workspace:
        raise ToolError("cannot delete the workspace root")
    if not p.exists():
        raise ToolError(f"not found: {rel(p)}")
    identity = deletion_identity(p)
    return queue_confirmation(f"Delete {rel(p)}", lambda: delete_target(p, identity))


TOOLS = [
    Tool("list_dir", "USE when user asks to list files, folders, or directory contents. Returns a tree view of the workspace or subfolder. Optional 'depth' (1-4) controls recursion depth. DO NOT use for reading file contents (use read_file) or searching (use search_files).", {"path": prop("string", "folder, default workspace"), "depth": prop("integer", "1-4")}, (), "scanning folder", list_dir),
    Tool("search_files", "USE when user asks to find files by name or extension across allowed directories. This is the deep file search tool — use it when user mentions a filename without a path. Optional 'query' (name contains), 'ext' (extension), 'path' (folder to search). DO NOT use for reading file contents.", {"query": prop("string", "name contains"), "ext": prop("string", "extension e.g. pdf"), "path": prop("string", "folder to search")}, (), "searching files", search_files),
    Tool("read_file", "USE when user asks to read the contents of a text, PDF, Markdown, code, or CSV file. Requires 'path' argument. Optional 'max_chars' to limit output. DO NOT use for searching (use search_files) or writing (use write_file).", {"path": prop("string", "file path"), "max_chars": prop("integer", "limit")}, ("path",), "reading file", read_file),
    Tool("summarize_file", "USE when user asks to summarize a file's contents. Uses LLM to generate concise summary. Requires 'path'. Optional 'focus' to guide summary. DO NOT use for reading full file (use read_file).", {"path": prop("string", "file path"), "focus": prop("string", "optional focus")}, ("path",), "summarizing", summarize_file),
    Tool("summarize_folder", "USE when user asks to summarize a folder's contents. Generates tree + LLM summary. Optional 'depth' (1-4) and 'focus'. DO NOT use for listing (use list_dir) or reading individual files.", {"path": prop("string", "folder path, default workspace"), "depth": prop("integer", "1-4"), "focus": prop("string", "optional focus")}, (), "summarizing folder", summarize_folder),
    Tool("make_dir", "USE when user asks to create a new folder/directory in the workspace. Requires 'path'. DO NOT use for creating files (use write_file).", {"path": prop("string", "folder path")}, ("path",), "creating folder", make_dir),
    Tool("write_file", "USE when user asks to create, overwrite, or append to a file in the workspace. Requires 'path' and 'content'. Optional 'append' (boolean) to append instead of overwrite. DO NOT use for reading (use read_file) or moving (use move_path).", {"path": prop("string", "file path"), "content": prop("string", "text"), "append": prop("boolean", "append instead of overwrite")}, ("path", "content"), "writing file", write_file),
    Tool("move_path", "USE when user asks to move or rename a file/folder within the workspace. Requires 'src' and 'dst'. DO NOT use for copying (no copy tool) or deleting (use delete_path).", {"src": prop("string", "source"), "dst": prop("string", "destination")}, ("src", "dst"), "moving", move_path),
    Tool("delete_path", "USE when user asks to delete a file or folder in the workspace. Requires 'path'. HIGH RISK — requires iPhone approval before execution. Files are backed up to ~/.macagent/backups/ before deletion. DO NOT use for moving (use move_path).", {"path": prop("string", "target")}, ("path",), "requesting delete", delete_path, risk_level="high"),
]
