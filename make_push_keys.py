"""Create a new local Web Push private key. Never overwrite an existing key."""
import base64
import os
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

if __name__=="__main__":
    key=ec.generate_private_key(ec.SECP256R1())
    private=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption())
    with os.fdopen(os.open("push-private.pem",os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
        f.write(private)
    public=key.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
    print("VAPID_PRIVATE=push-private.pem")
    print("VAPID_PUBLIC="+base64.urlsafe_b64encode(public).decode().rstrip("="))
