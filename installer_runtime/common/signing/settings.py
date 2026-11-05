"""Validate platform-specific signing fields and expose only redacted settings."""
from __future__ import annotations
import base64
import datetime as dt
import re
from urllib.parse import urlparse
from .credentials import CredentialStore

PUBLIC = {'certificate_mode', 'identity', 'certificate_name', 'certificate_subject', 'certificate_expires',
          'notary_mode', 'apple_id', 'team_id', 'key_id', 'issuer_id', 'api_key_name', 'timestamp_url',
          'key_source', 'gpg_key_id', 'gpg_key_name'}
SECRETS = {'certificate_data', 'certificate_password', 'apple_password', 'api_key_data', 'gpg_private_key', 'gpg_passphrase'}
DEFAULTS = {'macos': {'certificate_mode': 'system', 'notary_mode': 'none'},
            'windows': {'certificate_mode': 'system', 'timestamp_url': 'http://timestamp.digicert.com'},
            'linux': {'key_source': 'system'}}


def public_settings(store: CredentialStore):
    values = store.load()
    return {'platform': store.system, 'configured': bool(values),
            'values': {**DEFAULTS[store.system], **{k: v for k, v in values.items() if k in PUBLIC}},
            'saved': {key: bool(values.get(key)) for key in SECRETS}}


def decode_file(data: str, label: str, limit=4 * 1024 * 1024):
    try:
        raw = base64.b64decode(data, validate=True)
    except (ValueError, TypeError):
        raise ValueError('Choose a valid ' + label + ' file.') from None
    if not raw or len(raw) > limit:
        raise ValueError(label + ' is empty or exceeds the allowed size.')
    return raw


def validate_certificate(values):
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import ExtendedKeyUsageOID
    from cryptography import x509
    raw = decode_file(values.get('certificate_data', ''), 'PKCS#12 certificate')
    try:
        key, certificate, chain = pkcs12.load_key_and_certificates(raw, (values.get('certificate_password') or '').encode() or None)
    except Exception:
        raise ValueError('The certificate could not be opened. Check the P12/PFX file and its password.') from None
    if key is None or certificate is None:
        raise ValueError('The certificate must include its private signing key.')
    now = dt.datetime.now(dt.timezone.utc)
    if not certificate.not_valid_before_utc <= now < certificate.not_valid_after_utc:
        raise ValueError('The signing certificate is expired or not yet valid.')
    try:
        if ExtendedKeyUsageOID.CODE_SIGNING not in certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value:
            raise ValueError('Choose a certificate issued for code signing.')
    except x509.ExtensionNotFound:
        raise ValueError('Choose a certificate issued for code signing.') from None
    values['certificate_subject'] = certificate.subject.rfc4514_string()
    values['certificate_expires'] = certificate.not_valid_after_utc.isoformat()


def save_settings(store: CredentialStore, payload):
    old = store.load()
    values = dict(DEFAULTS[store.system], **old)
    supplied = payload.get('values', {})
    if not isinstance(supplied, dict):
        raise ValueError('Enter signing settings.')
    for key in PUBLIC | SECRETS:
        if key not in supplied:
            continue
        value = supplied[key]
        if not isinstance(value, str) or '\0' in value:
            raise ValueError('Signing fields must contain valid text.')
        if len(value) > 6 * 1024 * 1024:
            raise ValueError('Signing field exceeds the allowed size.')
        if key in SECRETS and not value and not (key == 'certificate_password' and supplied.get('certificate_data')):
            continue  # Empty password/file fields retain saved credentials.
        values[key] = value if key in SECRETS else value.strip()
    if store.system in {'macos', 'windows'}:
        mode = values.get('certificate_mode')
        if mode == 'file':
            values.pop('identity', None)
            validate_certificate(values)
        elif mode == 'system':
            for unused in ['certificate_data', 'certificate_password', 'certificate_name', 'certificate_subject', 'certificate_expires']:
                values.pop(unused, None)
            identity = values.get('identity', '')
            if not identity or identity.startswith('-') or '\n' in identity or '\r' in identity:
                raise ValueError('Choose a signing certificate identity.')
            if store.system == 'windows' and not re.fullmatch(r'[A-Fa-f0-9]{40}', identity.replace(' ', '')):
                raise ValueError('Enter the certificate thumbprint from the Windows certificate store.')
            values['identity'] = identity.replace(' ', '') if store.system == 'windows' else identity
        else:
            raise ValueError('Choose a system certificate or import a P12/PFX certificate.')
    if store.system == 'macos':
        mode = values.get('notary_mode', 'none')
        if mode == 'apple-id':
            if not all(values.get(k) for k in ['apple_id', 'team_id', 'apple_password']):
                raise ValueError('Apple ID notarization requires Apple ID, Team ID and an app-specific password.')
            if not re.fullmatch(r'[A-Za-z0-9]{10}', values['team_id']):
                raise ValueError('Enter the 10-character Apple Developer Team ID.')
        elif mode == 'api-key':
            if not all(values.get(k) for k in ['key_id', 'issuer_id', 'api_key_data']):
                raise ValueError('Notarization requires the App Store Connect key ID, issuer ID and private P8 key.')
            import uuid
            try: uuid.UUID(values['issuer_id'])
            except ValueError: raise ValueError('Enter a valid App Store Connect issuer ID.') from None
            if not re.fullmatch(r'[A-Za-z0-9]{10}', values['key_id']):
                raise ValueError('Enter the 10-character App Store Connect key ID.')
            from cryptography.hazmat.primitives.serialization import load_pem_private_key
            try: load_pem_private_key(decode_file(values['api_key_data'], 'P8 private key', 65536), password=None)
            except Exception: raise ValueError('Choose a valid unencrypted App Store Connect P8 private key.') from None
        elif mode != 'none':
            raise ValueError('Choose a notarization method.')
    elif store.system == 'windows':
        url = urlparse(values.get('timestamp_url', ''))
        if url.scheme not in {'https', 'http'} or not url.netloc or url.username or url.password:
            raise ValueError('Enter an HTTP or HTTPS timestamp service URL without credentials.')
    else:
        if values.get('key_source') not in {'system', 'file'}:
            raise ValueError('Choose an existing GPG key or import a private key.')
        key = re.sub(r'\s', '', values.get('gpg_key_id', ''))
        if not re.fullmatch(r'[A-Fa-f0-9]{16,64}', key):
            raise ValueError('Enter the full GPG signing-key fingerprint.')
        values['gpg_key_id'] = key
        if values['key_source'] == 'file':
            raw = decode_file(values.get('gpg_private_key', ''), 'GPG private key')
            if b'BEGIN PGP PRIVATE KEY BLOCK' not in raw:
                raise ValueError('Choose an ASCII-armored GPG private key, not a public key.')
    if store.system == 'macos':
        unused = (['key_id', 'issuer_id', 'api_key_data', 'api_key_name'] if values['notary_mode'] != 'api-key' else [])
        unused += (['apple_id', 'team_id', 'apple_password'] if values['notary_mode'] != 'apple-id' else [])
        for key in unused:
            values.pop(key, None)
    if store.system == 'linux' and values.get('key_source') == 'system':
        values.pop('gpg_private_key', None)
        values.pop('gpg_key_name', None)
    store.save(values)
    return public_settings(store)
