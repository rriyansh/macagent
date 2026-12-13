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
