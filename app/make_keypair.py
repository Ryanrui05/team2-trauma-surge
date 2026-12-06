"""Make the RSA key pair for the read-only Snowflake service user TRAUMA_APP.

  python app/make_keypair.py            -> writes rsa_key.p8 (PRIVATE, never commit) and prints
                                           the public key to paste into warehouse/08_reader_role.sql
"""
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

out = Path("rsa_key.p8")
if out.exists():
    raise SystemExit(f"{out} already exists; delete it first if you really want a new key.")

key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
out.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
pub = key.public_key().public_bytes(serialization.Encoding.PEM,
                                    serialization.PublicFormat.SubjectPublicKeyInfo).decode()
body = "".join(line for line in pub.splitlines() if "-----" not in line)
print(f"Private key written to {out.resolve()}  (keep it out of git and out of screenshots)\n")
print("Run in Snowflake:\n")
print(f"ALTER USER TRAUMA_APP SET RSA_PUBLIC_KEY = '{body}';")
