"""How ccc-mcp's own downloads check certificates: with the operating system's trust store.

Some Python installs (Homebrew's, python.org's before its certificate step) cannot find any root certificates and
refuse every site. The system's store (macOS Keychain, Windows certificate store, Linux's OpenSSL store) is there
on every machine, and also holds a company's own root when one is installed. Verification is never switched off."""

import ssl


def tls_context():
    try:
        import truststore  # installed with mcp, and listed in this project's dependencies
    except ImportError:
        return ssl.create_default_context()
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
