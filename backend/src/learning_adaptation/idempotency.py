from hashlib import sha256


def key_digest(value: str, error: type[Exception], reason: str) -> bytes:
    if isinstance(value, str):
        encoded = value.encode()
        if 1 <= len(encoded) <= 256:
            return sha256(encoded).digest()
    raise error(reason)
