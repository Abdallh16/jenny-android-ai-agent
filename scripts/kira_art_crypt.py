"""Cifra e decifra l'illustrazione di Kira per la CI.

L'arte e' dell'utente e non sta in chiaro nel repository. La CI pero' deve poter
costruire **lo stesso** APK, quindi il repository porta il cifrato
(`kira-art.enc`) e la passphrase sta solo in un secret di GitHub Actions.

    scripts/kira_art_crypt.py encrypt SORGENTE.jpg kira-art.enc
    scripts/kira_art_crypt.py decrypt kira-art.enc USCITA.jpg

Formato: ``KIRA1`` + salt(16) + nonce(12) + ciphertext. Chiave derivata con
PBKDF2-HMAC-SHA256 (300k giri). AES-256-GCM: se il file e' stato toccato, la
decifratura fallisce invece di produrre spazzatura. La passphrase si legge da
``KIRA_ART_KEY``: non e' mai un argomento, perche' gli argomenti finiscono nei
log e nella lista dei processi.
"""

from __future__ import annotations

import os
import sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC = b"KIRA1"
ITERATIONS = 300_000


def _key(passphrase: str, salt: bytes) -> bytes:
    return PBKDF2HMAC(algorithm=SHA256(), length=32, salt=salt, iterations=ITERATIONS).derive(
        passphrase.encode("utf-8")
    )


def encrypt(source: str, dest: str) -> None:
    passphrase = os.environ.get("KIRA_ART_KEY", "")
    if not passphrase:
        raise SystemExit("KIRA_ART_KEY is not set")
    salt, nonce = os.urandom(16), os.urandom(12)
    with open(source, "rb") as handle:
        plaintext = handle.read()
    blob = MAGIC + salt + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, plaintext, MAGIC)
    with open(dest, "wb") as handle:
        handle.write(blob)
    print(f"{dest}: {len(blob)} bytes")


def decrypt(source: str, dest: str) -> None:
    passphrase = os.environ.get("KIRA_ART_KEY", "")
    if not passphrase:
        raise SystemExit("KIRA_ART_KEY is not set")
    with open(source, "rb") as handle:
        blob = handle.read()
    if not blob.startswith(MAGIC):
        raise SystemExit(f"{source} is not a Kira artwork blob")
    salt = blob[len(MAGIC) : len(MAGIC) + 16]
    nonce = blob[len(MAGIC) + 16 : len(MAGIC) + 28]
    plaintext = AESGCM(_key(passphrase, salt)).decrypt(nonce, blob[len(MAGIC) + 28 :], MAGIC)
    with open(dest, "wb") as handle:
        handle.write(plaintext)
    print(f"{dest}: {len(plaintext)} bytes")


def main() -> int:
    if len(sys.argv) != 4 or sys.argv[1] not in ("encrypt", "decrypt"):
        print(__doc__)
        return 2
    (encrypt if sys.argv[1] == "encrypt" else decrypt)(sys.argv[2], sys.argv[3])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
