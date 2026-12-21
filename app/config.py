from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    database_url: str = 'sqlite:///./threads_factory.db'
    fernet_key: str = ''
    threads_client_id: str = ''
    threads_client_secret: str = ''
    threads_redirect_uri: str = 'http://127.0.0.1:8000/accounts/callback'
    admin_user: str = 'admin'
    admin_pass: str = ''
    llm_base_url: str = 'https://api.openai.com/v1'
    llm_api_key: str = ''
    llm_model: str = ''


@lru_cache
def get_settings() -> Settings:
    return Settings()
