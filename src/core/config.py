from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    DATABASE_URL: str
    JWT_SECRET: str
    JWT_ALGORITHM: str
    REDIS_URL: str = "redis://localhost:6379"
    SUPERADMIN_EMAIL: str
    SUPERADMIN_PASSWORD: str
    DEMO_PASSWORD:str
    
    model_config = SettingsConfigDict(
    env_file=".env",
    env_file_encoding= "utf-8",
    extra="ignore"
    
    )
   


Config = Settings()
