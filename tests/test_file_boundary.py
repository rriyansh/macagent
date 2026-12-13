from dataclasses import replace

import pytest

from app import safety


def test_case_variant_sibling_is_not_a_permitted_workspace(tmp_path, monkeypatch):
    root = tmp_path / "Workspace"
    sibling = tmp_path / "workspace"
    root.mkdir()
    try:
        sibling.mkdir()
    except FileExistsError:
        pytest.skip("test volume is case insensitive")
    allowed = root / "inside.txt"
    outsider = sibling / "outside.txt"
    monkeypatch.setattr(safety, "settings", replace(safety.settings, workspace=root, read_roots=()))
    monkeypatch.setattr(safety, "_deny_roots", lambda: [])
    assert safety.resolve_safe(str(allowed), write=True) == allowed
    with pytest.raises(safety.ToolError, match="outside allowed folders"):
        safety.resolve_safe(str(outsider), write=True)


def test_backup_failure_leaves_target_untouched(tmp_path, monkeypatch):
    target = tmp_path / "keep.txt"
    target.write_text("important")
    monkeypatch.setattr(safety, "backup_file", lambda path: None)
    with pytest.raises(safety.ToolError, match="backup failed"):
        safety.delete_target(target)
    assert target.read_text() == "important"


def test_delete_approval_does_not_cover_replacement_file(tmp_path, monkeypatch):
    import asyncio

    from app.tools import fs

    monkeypatch.setattr(safety, "settings", replace(safety.settings, workspace=tmp_path))
    monkeypatch.setattr(fs, "settings", replace(fs.settings, workspace=tmp_path))
    target = tmp_path / "report.txt"
    target.write_text("old")
    proposal = asyncio.run(fs.delete_path({"path":str(target)}))
    approval = proposal.split(":")[1]
    replacement = tmp_path / "replacement.txt"
    replacement.write_text("new")
    replacement.replace(target)
    reply = asyncio.run(safety.resolve_confirmation(approval, True))
    assert "target changed" in reply
    assert target.read_text() == "new"
