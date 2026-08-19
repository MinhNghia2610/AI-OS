"""TLS/SSL support for JARVIS server.

Provides:
- Self-signed certificate generation (using openssl CLI, no extra deps)
- Certificate storage and caching in ~/.aios/certs/
- Automatic renewal detection (expired certs are regenerated)
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

# Certificate directory relative to AIOS config home
_CERT_DIR = Path.home() / ".aios" / "certs"

# Default certificate paths
_DEFAULT_CERT_FILE = _CERT_DIR / "jarvis-cert.pem"
_DEFAULT_KEY_FILE = _CERT_DIR / "jarvis-key.pem"

# Self-signed cert validity in days (3 years)
_CERT_VALIDITY_DAYS = 1095


@dataclass
class TLSConfig:
    """TLS certificate configuration for the JARVIS server.

    Attributes:
        enabled: Whether TLS/HTTPS is enabled.
        cert_path: Path to the PEM certificate file.
            Auto-generated if not found.
        key_path: Path to the PEM private key file.
            Auto-generated if not found.
        auto_generate: Whether to auto-generate a self-signed
            certificate if the cert files don't exist.
    """

    enabled: bool = False
    cert_path: str = str(_DEFAULT_CERT_FILE)
    key_path: str = str(_DEFAULT_KEY_FILE)
    auto_generate: bool = True


def _check_openssl() -> bool:
    """Check if openssl is available on the system.

    Returns:
        True if openssl CLI is found, False otherwise.
    """
    try:
        result = subprocess.run(
            ["openssl", "version"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return result.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _check_cert_valid(cert_path: Path, key_path: Path) -> bool:
    """Check if an existing certificate is valid and not expired.

    Args:
        cert_path: Path to the certificate file.
        key_path: Path to the private key file.

    Returns:
        True if both files exist and the cert hasn't expired.
    """
    if not cert_path.exists() or not key_path.exists():
        return False

    # Verify the cert with openssl
    try:
        result = subprocess.run(
            ["openssl", "x509", "-in", str(cert_path), "-noout", "-checkend", "0"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            logger.warning("Existing certificate has expired — will regenerate")
            return False

        # Verify the key matches the cert
        result = subprocess.run(
            [
                "openssl",
                "x509",
                "-in",
                str(cert_path),
                "-noout",
                "-modulus",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        cert_modulus = result.stdout.strip()

        result = subprocess.run(
            [
                "openssl",
                "rsa",
                "-in",
                str(key_path),
                "-noout",
                "-modulus",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        key_modulus = result.stdout.strip()

        if cert_modulus and key_modulus and cert_modulus != key_modulus:
            logger.warning("Certificate and key do not match — will regenerate")
            return False

        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _generate_self_signed_cert(
    cert_path: Path,
    key_path: Path,
) -> bool:
    """Generate a self-signed certificate using openssl.

    Creates a PEM certificate + RSA private key valid for 3 years.
    The certificate uses the machine hostname as the Common Name.

    Args:
        cert_path: Output path for the PEM certificate file.
        key_path: Output path for the PEM private key file.

    Returns:
        True if generation succeeded, False otherwise.
    """
    import socket

    if not _check_openssl():
        logger.error(
            "Cannot generate TLS certificate: openssl is not installed. "
            "Install openssl or provide cert files manually."
        )
        return False

    hostname = socket.gethostname()
    # Ensure the cert directory exists
    cert_path.parent.mkdir(parents=True, exist_ok=True)

    # Build the subject string with hostname
    subject = f"/CN={hostname}/O=AIOS/O=JARVIS"

    # Generate private key
    try:
        subprocess.run(
            [
                "openssl",
                "genrsa",
                "-out",
                str(key_path),
                "2048",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
    except subprocess.CalledProcessError as e:
        logger.error("Failed to generate private key: %s", e.stderr.strip())
        return False
    except FileNotFoundError:
        logger.error("openssl command not found")
        return False

    # Set restrictive permissions on the private key
    try:
        key_path.chmod(0o600)
    except PermissionError:
        pass

    # Generate self-signed certificate
    try:
        subprocess.run(
            [
                "openssl",
                "req",
                "-new",
                "-x509",
                "-days",
                str(_CERT_VALIDITY_DAYS),
                "-key",
                str(key_path),
                "-out",
                str(cert_path),
                "-subj",
                subject,
                "-addext",
                f"subjectAltName=DNS:{hostname},DNS:localhost,IP:127.0.0.1",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
    except subprocess.CalledProcessError:
        # Fallback for older openssl versions that don't support -addext
        try:
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-new",
                    "-x509",
                    "-days",
                    str(_CERT_VALIDITY_DAYS),
                    "-key",
                    str(key_path),
                    "-out",
                    str(cert_path),
                    "-subj",
                    subject,
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
        except subprocess.CalledProcessError as e2:
            logger.error("Failed to generate certificate: %s", e2.stderr.strip())
            return False
        except FileNotFoundError:
            logger.error("openssl command not found")
            return False

    logger.info(
        "Generated self-signed TLS certificate: %s (valid for %d days)",
        cert_path,
        _CERT_VALIDITY_DAYS,
    )
    return True


def get_tls_config(
    enabled: bool = False,
    cert_path: str | None = None,
    key_path: str | None = None,
    auto_generate: bool = True,
) -> TLSConfig:
    """Get or generate TLS certificate configuration.

    If TLS is enabled and auto-generation is on, this will:
    1. Check if valid cert/key files exist at the given paths
    2. If not, generate new self-signed certificates
    3. Return the paths for use with uvicorn

    Args:
        enabled: Whether TLS should be enabled.
        cert_path: Path to an existing PEM certificate file.
            If None, uses the default path in ~/.aios/certs/.
        key_path: Path to an existing PEM private key file.
            If None, uses the default path in ~/.aios/certs/.
        auto_generate: Whether to auto-generate certs if missing.

    Returns:
        A TLSConfig with resolved cert/key paths.

    Raises:
        RuntimeError: If TLS is enabled but no valid certificate
            can be found or generated.
    """
    resolved_cert = Path(cert_path or str(_DEFAULT_CERT_FILE)).expanduser().resolve()
    resolved_key = Path(key_path or str(_DEFAULT_KEY_FILE)).expanduser().resolve()

    config = TLSConfig(
        enabled=enabled,
        cert_path=str(resolved_cert),
        key_path=str(resolved_key),
        auto_generate=auto_generate,
    )

    if not enabled:
        return config

    # Check if existing cert is valid
    if _check_cert_valid(resolved_cert, resolved_key):
        logger.info(
            "Using existing TLS certificate: %s",
            resolved_cert,
        )
        return config

    # Auto-generate if needed
    if auto_generate:
        logger.info("TLS certificate not found or expired — generating self-signed cert...")
        if _generate_self_signed_cert(resolved_cert, resolved_key):
            return config

        msg = (
            "Failed to generate TLS certificate. "
            "Ensure openssl is installed, or provide cert files at:\n"
            f"  Cert: {resolved_cert}\n"
            f"  Key:  {resolved_key}"
        )
        raise RuntimeError(msg)

    # Auto-generation disabled but files are missing
    if not resolved_cert.exists():
        msg = (
            f"TLS certificate not found: {resolved_cert}\n"
            "Set auto_generate=True or provide the cert file."
        )
        raise FileNotFoundError(msg)

    if not resolved_key.exists():
        msg = (
            f"TLS private key not found: {resolved_key}\n"
            "Set auto_generate=True or provide the key file."
        )
        raise FileNotFoundError(msg)

    return config


def check_tls_ready(config: TLSConfig) -> bool:
    """Verify that TLS certificate files are ready for use.

    Args:
        config: The TLS configuration to check.

    Returns:
        True if cert and key files exist and are valid.
    """
    if not config.enabled:
        return True
    cert_path = Path(config.cert_path).expanduser().resolve()
    key_path = Path(config.key_path).expanduser().resolve()
    return _check_cert_valid(cert_path, key_path)


def format_tls_url(host: str, port: int, tls_enabled: bool) -> str:
    """Format the server URL with the correct scheme.

    Args:
        host: The server host.
        port: The server port.
        tls_enabled: Whether TLS is enabled.

    Returns:
        The formatted URL with https:// or http:// scheme.
    """
    scheme = "https" if tls_enabled else "http"
    return f"{scheme}://{host}:{port}"


def format_ws_url(host: str, port: int, tls_enabled: bool) -> str:
    """Format the WebSocket URL with the correct scheme.

    Args:
        host: The server host.
        port: The server port.
        tls_enabled: Whether TLS is enabled.

    Returns:
        The formatted WebSocket URL with wss:// or ws:// scheme.
    """
    scheme = "wss" if tls_enabled else "ws"
    return f"{scheme}://{host}:{port}/ws"
