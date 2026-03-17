from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    # Anthropic API Configuration
    ANTHROPIC_API_KEY: str
    ANTHROPIC_MODEL: str = "claude-haiku-4-5-20251001"
    
    # Docker Configuration
    DOCKER_IMAGE_NAME: str = "computer-use-demo:latest"
    DISPLAY_WIDTH: int = 1024
    DISPLAY_HEIGHT: int = 768
    DISPLAY_NUM: int = 1
    
    # Path on the actual HOST machine for workspaces (e.g. /Users/you/workspaces)
    HOST_WORKSPACE_PATH: Optional[str] = None
    
    # Database Configuration
    DATABASE_URL: str = "sqlite+aiosqlite:///./sessions.db"
    
    # WebSocket Configuration
    WS_HEARTBEAT_INTERVAL: int = 30

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
