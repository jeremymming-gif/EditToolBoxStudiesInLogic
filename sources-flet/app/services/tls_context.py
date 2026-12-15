"""Verified HTTPS contexts for both source and bundled Python runtimes."""
from __future__ import annotations

import os
import ssl

__all__ = ["default_context"]


def default_context() -> ssl.SSLContext:
    """Prefer bundled certifi, then the system CA file; never disable verification.

    Intentionally uncached: CA/import failures can recover on the next request,
    and callers/tests can replace the certificate source without clearing state.
    """
    candidates = []
    try:
        import certifi

        candidates.append(certifi.where())
    except Exception:
        pass
    candidates.append("/etc/ssl/cert.pem")
    for cafile in candidates:
        try:
            if os.path.isfile(cafile):
                return ssl.create_default_context(cafile=cafile)
        except Exception:
            continue
    try:
        return ssl.create_default_context()
    except Exception:
        # A damaged default CA configuration must not crash the GUI. The final
        # context still requires a valid certificate and hostname (fails closed).
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        try:
            context.load_default_certs()
        except Exception:
            pass
        return context
