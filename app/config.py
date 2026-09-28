from pathlib import Path
from pydantic import computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

class Settings(BaseSettings):
    DB_HOST: str
    DB_PORT: int
    DB_USER: str
    DB_PASSWORD: str
    DB_NAME: str
    SECRET_KEY: str | None = None
    ATTACHMENT_ROOT: str | None = None
    BACKUP_ROOT: str | None = None
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[1] / '.env',
                                     env_file_encoding='utf-8')

    @computed_field
    @property
    def database_url(self) -> str:
        return URL.create('mysql+pymysql', username=self.DB_USER, password=self.DB_PASSWORD,
                          host=self.DB_HOST, port=self.DB_PORT, database=self.DB_NAME,
                          query={'charset': 'utf8mb4'}).render_as_string(hide_password=False)

settings = Settings()
