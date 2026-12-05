"""How ccc-mcp's own downloads check certificates: with the operating system's trust store.

Some Python installs (Homebrew's, python.org's before its certificate step) cannot find any root certificates and
refuse every site. The system's store (macOS Keychain, Windows certificate store, Linux's OpenSSL store) is there
on every machine, and also holds a company's own root when one is installed. Verification is never switched off."""

import os
import ssl
import sys


def certificate_env():
    """SSL_CERT_FILE for a program ccc-mcp starts that is not ccc-mcp itself, such as an MCP server.

    It is started with almost no environment, and on a Python that has no root certificates a server that downloads
    its program on first start then fails. The person's own setting is passed on; otherwise one is named only when
    Python finds none by itself."""
    if os.environ.get("SSL_CERT_FILE"):
        return {"SSL_CERT_FILE": os.environ["SSL_CERT_FILE"]}
    if sys.platform == "win32":                      # Python reads the Windows certificate store itself
        return {}
    paths = ssl.get_default_verify_paths()
    # Homebrew's certificate folder holds only a ".keepme", which is no certificate
    if paths.cafile or (paths.capath and any(not name.startswith(".") for name in os.listdir(paths.capath))):
        return {}
    if os.path.isfile("/etc/ssl/cert.pem"):          # macOS and several Linux systems
        return {"SSL_CERT_FILE": "/etc/ssl/cert.pem"}
    try:
        import certifi
    except ImportError:
        return {}
    return {"SSL_CERT_FILE": certifi.where()}


def tls_context():
    try:
        import truststore  # installed with mcp, and listed in this project's dependencies
    except ImportError:
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
