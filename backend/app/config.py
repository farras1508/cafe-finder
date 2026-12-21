from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    user_agent: str = "CafeFinder/0.1 (learning project)"
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    nominatim_url: str = "https://nominatim.openstreetmap.org"
    cache_backend: str = "memory"          # "memory" or "redis"
    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "sqlite:///./cafes.db"
    frontend_origin: str = "http://localhost:5173"
    frontend_origin: str = "http://localhost:5173"
    searches_per_minute: int = 30          # per visitor (IP address); 0 turns the limit off


settings = Settings()