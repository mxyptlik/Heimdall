"""The text of an API key: hard to guess, easy to recognise, and checkable without a database."""

import secrets
import string
import zlib

START = "hdk_"
"""Lets a leaked key be recognised for what it is, by people and by scanners."""
_LETTERS = string.digits + string.ascii_letters
_RANDOM, _CHECK = 43, 6
"""43 letters hold 256 random bits."""


def make_secret() -> str:
    body = START + "".join(secrets.choice(_LETTERS) for _ in range(_RANDOM))
    return body + _checksum(body)


def mistyped(secret: str) -> bool:
    """Whether this looks like one of ours but cannot be."""
    return secret.startswith(START) and _checksum(secret[:-_CHECK]) != secret[-_CHECK:]


def _checksum(text: str) -> str:
    left, found = zlib.crc32(text.encode("utf-8", "replace")), ""
    for _ in range(_CHECK):
        left, at = divmod(left, len(_LETTERS))
        found = _LETTERS[at] + found
    return found
