from cryptography.fernet import Fernet
from app.config import get_settings


def encrypt_token(token: str) -> str:
    return Fernet(get_settings().fernet_key.encode()).encrypt(token.encode()).decode()


def decrypt_token(token: str) -> str:
    return Fernet(get_settings().fernet_key.encode()).decrypt(token.encode()).decode()
