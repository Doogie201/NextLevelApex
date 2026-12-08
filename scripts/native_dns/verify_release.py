#!/usr/bin/env python3
"""Verify a detached release signature in an isolated PGPy tool environment."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

SIGNER = "28645AC9776EC4C00BCE2AFC0FE641E7235E2EC6"
KEY_SHA256 = "f7d2a107c4e258f5451002e94ea6ea61aeaa622dbfab03f9f393642915c2fd22"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("signature", type=Path)
    parser.add_argument("key", type=Path)
    args = parser.parse_args()
    if hashlib.sha256(args.key.read_bytes()).hexdigest() != KEY_SHA256:
        raise SystemExit("REFUSED: signing-key body does not match reviewed pin")

    # Optional dependencies live only in the separately pinned verifier venv.
    import pgpy  # type: ignore[import-not-found]
    from pgpy.constants import HashAlgorithm  # type: ignore[import-not-found]

    key, _ = pgpy.PGPKey.from_file(str(args.key))
    signature = pgpy.PGPSignature.from_file(str(args.signature))
    if str(key.fingerprint) != SIGNER or key.is_expired or any(key.revocation_signatures):
        raise SystemExit("REFUSED: pinned primary key is absent, expired or revoked")
    if signature.signer != SIGNER[-16:]:
        raise SystemExit("REFUSED: signature is not directly from the pinned primary key")
    if signature.hash_algorithm not in (
        HashAlgorithm.SHA256,
        HashAlgorithm.SHA384,
        HashAlgorithm.SHA512,
    ):
        raise SystemExit("REFUSED: unsupported release-signature hash algorithm")
    if not key.verify(args.binary.read_bytes(), signature):
        raise SystemExit("REFUSED: detached executable signature is invalid")
    print(f"Detached binary signature verified against pinned primary key {SIGNER}")


if __name__ == "__main__":
    main()
