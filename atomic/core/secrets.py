"""Secrets in the OS credential store, with a file only the owner can read where there is none."""
from __future__ import annotations

import json
import os
from pathlib import Path

SERVICE = "atomic"


class Secrets:
    def __init__(self, root: Path):
        self.file = root / "secrets.json"
        self.backend = "file"
        if os.environ.get("ATOMIC_SECRETS") != "file":
            try:
                import keyring
                from keyring.backends import fail
                kr = keyring.get_keyring()
                if not isinstance(kr, fail.Keyring) and "null" not in type(kr).__name__.lower():
                    self._kr = keyring
                    self.backend = "keyring"
            except Exception:
                pass

    @property
    def note(self) -> str:
        if self.backend == "keyring":
            return "Secrets are kept in your system's credential store."
        return f"No system credential store was found, so secrets are kept in {self.file}, readable only by you."

    def _read_file(self) -> dict:
        try:
            return json.loads(self.file.read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def _write_file(self, data: dict) -> None:
        self.file.touch(mode=0o600, exist_ok=True)
        os.chmod(self.file, 0o600)
        self.file.write_text(json.dumps(data), "utf-8")

    # An index of names lets settings list what is stored without reading values.
    def _index(self) -> list[str]:
        return self._read_file().get("__index__", []) if self.backend == "file" else json.loads(self._kr.get_password(SERVICE, "__index__") or "[]")

    def _set_index(self, names: list[str]) -> None:
        if self.backend == "file":
            data = self._read_file()
            data["__index__"] = names
            self._write_file(data)
        else:
            self._kr.set_password(SERVICE, "__index__", json.dumps(names))

    def get(self, name: str) -> str | None:
        if self.backend == "keyring":
            return self._kr.get_password(SERVICE, name)
        return self._read_file().get(name)

    def set(self, name: str, value: str) -> None:
        if self.backend == "keyring":
            self._kr.set_password(SERVICE, name, value)
        else:
            data = self._read_file()
            data[name] = value
            self._write_file(data)
        idx = self._index()
        if name not in idx:
            self._set_index(idx + [name])

    def delete(self, name: str) -> None:
        if self.backend == "keyring":
            try:
                self._kr.delete_password(SERVICE, name)
            except Exception:
                pass
        else:
            data = self._read_file()
            data.pop(name, None)
            self._write_file(data)
        self._set_index([n for n in self._index() if n != name])

    def names(self) -> list[str]:
        return self._index()
