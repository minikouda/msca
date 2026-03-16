from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    # Anthropic API Configuration
    ANTHROPIC_API_KEY: str
    
    # Docker Configuration
    DOCKER_IMAGE_NAME: str = "computer-use-demo:latest"
    DISPLAY_WIDTH: int = 1024
    DISPLAY_HEIGHT: int = 768
    DISPLAY_NUM: int = 1
    
    # Database Configuration
    DATABASE_URL: str = "sqlite+aiosqlite:///./sessions.db"
    
    # WebSocket Configuration
    WS_HEARTBEAT_INTERVAL: int = 30

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
print(f"DEBUG: Loaded API Key length: {len(settings.ANTHROPIC_API_KEY)}")
print(f"DEBUG: Masked Key: {settings.ANTHROPIC_API_KEY[:10]}...{settings.ANTHROPIC_API_KEY[-5:]}")
