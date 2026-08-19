"""End-to-end encryption for AIOS Cloud sync.

Provides AES-256-GCM encryption for sync data at rest and in transit.
Uses HKDF for key derivation from a user-supplied passphrase,
ensuring the encryption key never needs to be stored on disk.

Security properties:
- AES-256-GCM: authenticated encryption with integrity verification
- HKDF-SHA256: key derivation with 100k PBKDF2 iterations
- Unique nonce per encryption (random 12-byte IV)
- AAD (Additional Authenticated Data) binds encrypted data to its context
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

# AES-GCM constants
_NONCE_SIZE = 12  # 96-bit nonce (recommended for GCM)
_KEY_SIZE = 32  # 256-bit AES key
_PBKDF2_ITERATIONS = 100_000
_SALT_SIZE = 16


@dataclass
class EncryptedPayload:
    """An encrypted data payload with all material needed for decryption.

    Attributes:
        ciphertext: The encrypted data (base64-encoded).
        nonce: The 12-byte IV used for encryption (base64-encoded).
        salt: The PBKDF2 salt (base64-encoded, only set if key was derived).
        tag: The GCM authentication tag (base64-encoded).
    """

    ciphertext: str
    nonce: str
    salt: str = ""
    tag: str = ""


class EncryptionError(Exception):
    """Raised when encryption or decryption fails."""


def derive_key(
    passphrase: str,
    salt: bytes | None = None,
    iterations: int = _PBKDF2_ITERATIONS,
) -> tuple[bytes, bytes]:
    """Derive a 256-bit AES key from a passphrase using PBKDF2-HMAC-SHA256.

    Args:
        passphrase: The user's sync passphrase.
        salt: Optional salt (16 random bytes generated if None).
        iterations: PBKDF2 iterations (default: 100,000).

    Returns:
        Tuple of (key, salt) where key is 32 bytes and salt is 16 bytes.
    """
    if salt is None:
        salt = os.urandom(_SALT_SIZE)
    key = hashlib.pbkdf2_hmac(
        "sha256",
        passphrase.encode("utf-8"),
        salt,
        iterations,
        dklen=_KEY_SIZE,
    )
    return key, salt


def encrypt(
    data: dict[str, Any] | str,
    key: bytes | str,
    aad: bytes | None = None,
) -> EncryptedPayload:
    """Encrypt data with AES-256-GCM.

    Args:
        data: Data to encrypt (dict or string). Dicts are JSON-serialized.
        key: 32-byte AES key, or a passphrase string (will be derived).
        aad: Optional Additional Authenticated Data (bound to ciphertext).

    Returns:
        EncryptedPayload with ciphertext, nonce, salt (if derived), and tag.

    Raises:
        EncryptionError: If encryption fails.
    """
    try:
        # Import cryptography library
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: PLC0415
    except ImportError as e:
        msg = "cryptography library required: pip install aios[cloud]"
        raise EncryptionError(msg) from e

    try:
        # Handle key derivation if passphrase provided
        salt: bytes | None = None
        if isinstance(key, str):
            key_bytes, salt = derive_key(key)
        else:
            key_bytes = key

        # Serialize data
        if isinstance(data, dict):
            plaintext = json_dumps(data).encode("utf-8")
        else:
            plaintext = data.encode("utf-8")

        # Encrypt with AES-GCM
        nonce = os.urandom(_NONCE_SIZE)
        aesgcm = AESGCM(key_bytes)

        # Build AAD with context
        context = aad if aad else b"aios-sync-v1"
        ciphertext = aesgcm.encrypt(nonce, plaintext, context)

        # Extract tag (last 16 bytes of ciphertext in GCM mode)
        tag = ciphertext[-16:]
        actual_ct = ciphertext[:-16]

        payload = EncryptedPayload(
            ciphertext=base64.b64encode(actual_ct).decode("utf-8"),
            nonce=base64.b64encode(nonce).decode("utf-8"),
            salt=base64.b64encode(salt).decode("utf-8") if salt else "",
            tag=base64.b64encode(tag).decode("utf-8"),
        )

        logger.debug("Encrypted %d bytes of data", len(plaintext))
        return payload

    except Exception as e:
        msg = f"Encryption failed: {e}"
        raise EncryptionError(msg) from e


def decrypt(
    payload: EncryptedPayload,
    key: bytes | str,
    aad: bytes | None = None,
) -> dict[str, Any] | str:
    """Decrypt data encrypted with AES-256-GCM.

    Args:
        payload: The EncryptedPayload from a previous encrypt() call.
        key: 32-byte AES key, or the same passphrase used for encryption.
        aad: Additional Authenticated Data (must match what was used for encryption).

    Returns:
        The original data (dict if JSON, str otherwise).

    Raises:
        EncryptionError: If decryption fails (wrong key, tampered data).
    """
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: PLC0415
    except ImportError as e:
        msg = "cryptography library required: pip install aios[cloud]"
        raise EncryptionError(msg) from e

    try:
        # Handle key derivation
        if isinstance(key, str):
            salt = base64.b64decode(payload.salt) if payload.salt else None
            key_bytes, _ = derive_key(key, salt)
        else:
            key_bytes = key

        # Decode components
        nonce = base64.b64decode(payload.nonce)
        ciphertext = base64.b64decode(payload.ciphertext)
        tag = base64.b64decode(payload.tag)

        # Reconstruct full ciphertext with tag
        full_ciphertext = ciphertext + tag

        # Build AAD (must match encryption)
        context = aad if aad else b"aios-sync-v1"

        # Decrypt
        aesgcm = AESGCM(key_bytes)
        plaintext = aesgcm.decrypt(nonce, full_ciphertext, context)

        # Attempt to parse as JSON first
        decoded = plaintext.decode("utf-8")
        try:
            from json import loads as json_loads  # noqa: PLC0415

            return json_loads(decoded)  # type: ignore[no-any-return]
        except (ValueError, TypeError):
            return decoded

    except Exception as e:
        msg = f"Decryption failed: {e}"
        raise EncryptionError(msg) from e


def encrypt_entry(
    key: str,
    value: Any,
    encryption_key: bytes,
    namespace: str = "default",
) -> EncryptedPayload:
    """Encrypt a sync entry with namespace-bound AAD.

    The AAD binds the encrypted data to its key and namespace,
    preventing ciphertext from being moved to a different context.

    Args:
        key: The sync entry key.
        value: The value to encrypt.
        encryption_key: 32-byte AES key.
        namespace: The sync namespace.

    Returns:
        EncryptedPayload for the entry value.
    """
    aad = f"aios-sync:{namespace}:{key}".encode()
    return encrypt(value, encryption_key, aad=aad)


def decrypt_entry(
    payload: EncryptedPayload,
    encryption_key: bytes,
    key: str,
    namespace: str = "default",
) -> Any:
    """Decrypt a sync entry with namespace-bound AAD verification.

    Args:
        payload: The encrypted payload.
        encryption_key: 32-byte AES key.
        key: The sync entry key (must match encryption).
        namespace: The sync namespace (must match encryption).

    Returns:
        The decrypted value.
    """
    aad = f"aios-sync:{namespace}:{key}".encode()
    return decrypt(payload, encryption_key, aad=aad)


def generate_sync_key() -> bytes:
    """Generate a new random 256-bit sync encryption key.

    Returns:
        32 bytes of cryptographically secure random data.
    """
    return os.urandom(_KEY_SIZE)


def key_to_passphrase(key: bytes) -> str:
    """Convert a 256-bit key to a human-readable base64 passphrase.

    Args:
        key: 32-byte AES key.

    Returns:
        A base64-encoded passphrase string (without padding).
    """
    return base64.b64encode(key).decode("utf-8").rstrip("=")


def passphrase_to_key(passphrase: str) -> bytes:
    """Convert a base64 passphrase back to a 256-bit key.

    Args:
        passphrase: The base64-encoded passphrase.

    Returns:
        32-byte AES key.
    """
    # Add padding if needed
    padding = 4 - (len(passphrase) % 4)
    if padding != 4:
        passphrase += "=" * padding
    return base64.b64decode(passphrase)


def json_dumps(data: dict[str, Any]) -> str:
    """JSON serialize with sorted keys for deterministic output."""
    import json  # noqa: PLC0415

    return json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
