"""Hash-stamped evidence dossier.

The stamp is SHA-256 of canonical JSON with the hash field removed.
Canonical JSON has sorted keys, no extra whitespace, and no binary floats.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


class FloatInDossier(ValueError):
    """A binary float would make the stamp depend on formatting."""


def _reject_floats(node: Any) -> None:
    if isinstance(node, bool):
        return
    if isinstance(node, float):
        raise FloatInDossier("dossier values must be strings, ints, lists, or objects")
    if isinstance(node, dict):
        for value in node.values():
            _reject_floats(value)
    elif isinstance(node, list):
        for value in node:
            _reject_floats(value)


def canonicalize(node: Any) -> str:
    _reject_floats(node)
    return json.dumps(node, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def stamp(dossier: dict[str, Any]) -> dict[str, Any]:
    body = {key: value for key, value in dossier.items() if key != "content_sha256"}
    digest = hashlib.sha256(canonicalize(body).encode("utf-8")).hexdigest()
    stamped = dict(body)
    stamped["content_sha256"] = digest
    return stamped


def verify(dossier: dict[str, Any]) -> bool:
    claimed = dossier.get("content_sha256")
    if not isinstance(claimed, str) or len(claimed) != 64:
        return False
    body = {key: value for key, value in dossier.items() if key != "content_sha256"}
    try:
        digest = hashlib.sha256(canonicalize(body).encode("utf-8")).hexdigest()
    except FloatInDossier:
        return False
    return digest == claimed
