"""Desktop-owned Reviewed/Trusted/Unrestricted Shell authorization policy."""
import json

import pytest

from execution import shell_authorization as auth
from execution.shell_interpreters import SHELLS


def test_missing_policy_defaults_to_reviewed_and_never_auto_authorizes(tmp_path):
    state = auth.snapshot(tmp_path)
    assert state["mode"] == state["effective_mode"] == "reviewed"
    assert state["config_sha256"] is None
    request = auth.request_authorization(tmp_path, root="workspace", shell="powershell")
    assert request["authorization_mode_at_request"] == "reviewed"
    assert request["authorization_policy_sha256_at_request"] is None
    assert request["authorization_grant_id_at_request"] is None


def test_trusted_policy_is_time_limited_scoped_and_captures_policy_identity(tmp_path):
    state = auth.set_policy(
        tmp_path, mode="trusted", expected_sha256=None,
        duration_seconds=3600, allowed_roots=["workspace", "project"],
    )
    assert state["mode"] == state["effective_mode"] == "trusted"
    assert state["allowed_roots"] == ["project", "workspace"]
    assert state["allowed_shells"] == sorted(SHELLS)
    assert state["remaining_seconds"] in range(3598, 3601)
    request = auth.request_authorization(tmp_path, root="workspace", shell="git-bash")
    assert request["authorization_mode_at_request"] == "trusted"
    assert request["authorization_policy_sha256_at_request"] == state["config_sha256"]
    assert request["authorization_grant_id_at_request"] == state["grant_id"]
    outside_scope = auth.request_authorization(tmp_path, root="other", shell="git-bash")
    assert outside_scope["authorization_mode_at_request"] == "reviewed"
    assert outside_scope["authorization_grant_id_at_request"] is None
    auth.assert_policy_current(
        tmp_path, mode="trusted", policy_sha256=state["config_sha256"],
        grant_id=state["grant_id"], root="workspace", shell="powershell",
    )
    with pytest.raises(PermissionError, match="outside"):
        auth.assert_policy_current(
            tmp_path, mode="trusted", policy_sha256=state["config_sha256"],
            grant_id=state["grant_id"], root="other", shell="powershell",
        )


@pytest.mark.parametrize("roots", [[], ["pla"], ["workspace", "workspace"], ["../private"]])
def test_trusted_policy_rejects_invalid_root_scopes(tmp_path, roots):
    with pytest.raises(ValueError):
        auth.set_policy(tmp_path, mode="trusted", expected_sha256=None,
                        duration_seconds=900, allowed_roots=roots)
    assert auth.snapshot(tmp_path)["mode"] == "reviewed"


def test_trusted_policy_expires_to_reviewed_without_silent_extension(tmp_path, monkeypatch):
    now = auth.time.time()
    state = auth.set_policy(tmp_path, mode="trusted", expected_sha256=None,
                            duration_seconds=900, allowed_roots=["workspace"])
    monkeypatch.setattr(auth.time, "time", lambda: now + 901)
    expired = auth.snapshot(tmp_path)
    assert expired["mode"] == "trusted"
    assert expired["expired"] is True
    assert expired["effective_mode"] == "reviewed"
    assert expired["remaining_seconds"] == 0
    assert auth.request_authorization(tmp_path, root="workspace", shell="powershell")[
        "authorization_mode_at_request"
    ] == "reviewed"
    with pytest.raises(PermissionError, match="changed or expired"):
        auth.assert_policy_current(
            tmp_path, mode="trusted", policy_sha256=state["config_sha256"],
            grant_id=state["grant_id"], root="workspace", shell="powershell",
        )


def test_unrestricted_requires_explicit_desktop_confirmation_and_stays_until_revoked(tmp_path):
    with pytest.raises(ValueError, match="explicit confirmation"):
        auth.set_policy(tmp_path, mode="unrestricted", expected_sha256=None)
    state = auth.set_policy(tmp_path, mode="unrestricted", expected_sha256=None,
                            confirm_unrestricted=True)
    assert state["mode"] == state["effective_mode"] == "unrestricted"
    assert state["expires_at"] is None
    assert state["allowed_roots"] == []
    assert state["allowed_shells"] == sorted(SHELLS)
    request = auth.request_authorization(tmp_path, root="any-configured-root", shell="cmd")
    assert request["authorization_mode_at_request"] == "unrestricted"
    auth.assert_policy_current(
        tmp_path, mode="unrestricted", policy_sha256=state["config_sha256"],
        grant_id=state["grant_id"], root="any-configured-root", shell="cmd",
    )
    reviewed = auth.set_policy(tmp_path, mode="reviewed", expected_sha256=state["config_sha256"])
    assert reviewed["mode"] == "reviewed"
    with pytest.raises(PermissionError, match="changed or expired"):
        auth.assert_policy_current(
            tmp_path, mode="unrestricted", policy_sha256=state["config_sha256"],
            grant_id=state["grant_id"], root="workspace", shell="powershell",
        )


def test_policy_updates_require_current_digest_and_corrupt_policy_fails_closed(tmp_path):
    state = auth.set_policy(tmp_path, mode="unrestricted", expected_sha256=None,
                            confirm_unrestricted=True)
    with pytest.raises(ValueError, match="changed"):
        auth.set_policy(tmp_path, mode="reviewed", expected_sha256="0" * 64)
    path = tmp_path / "config" / auth.POLICY_FILENAME
    path.write_text(json.dumps({"version": 1, "mode": "unrestricted"}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="invalid"):
        auth.snapshot(tmp_path)


def test_corrupt_policy_can_only_be_repaired_to_reviewed(tmp_path):
    path = tmp_path / "config" / auth.POLICY_FILENAME
    path.parent.mkdir(parents=True)
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(RuntimeError):
        auth.snapshot(tmp_path)
    repaired = auth.repair_to_reviewed(tmp_path)
    assert repaired["mode"] == repaired["effective_mode"] == "reviewed"
    assert repaired["changed_by"] == "desktop_local_ui"

