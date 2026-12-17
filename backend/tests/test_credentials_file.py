"""Linux fallback credential file. The real OS keyring is replaced, so tests never read or change stored credentials."""
import os
import stat
import sys

from app import security


def test_credentials_fall_back_to_owner_only_file(monkeypatch):
    monkeypatch.setattr(security, "keyring", None)  # never touch the real credential store
    monkeypatch.setenv("GEMINI_API_KEY", "")
    security.set_credential("gemini_api_key", "  AIzaTESTVALUE1234567890  ")
    assert security.get_credential("gemini_api_key") == "AIzaTESTVALUE1234567890"
    assert security.credential_source("gemini_api_key") == "file"
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(security._file()).st_mode) == 0o600
    security.delete_credential("gemini_api_key")
    assert security.get_credential("gemini_api_key") is None
    assert not security._file().exists()
