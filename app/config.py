import os
from dotenv import load_dotenv

load_dotenv()

DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
DB_HOST = os.getenv("DB_HOST")
DB_NAME = os.getenv("DB_NAME")
DB_PORT = os.getenv("DB_PORT")
DB_URL = os.getenv("DB_URL")
UPLOAD_DIR = os.getenv("UPLOAD_DIR")
JWT_SECRET = os.getenv("JWT_SECRET", "")

ALLOW_SELF_REGISTRATION = os.getenv("ALLOW_SELF_REGISTRATION", "false").strip().lower() in {
    "1", "true", "yes", "on"
}
LOGIN_MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
LOGIN_WINDOW_SECONDS = int(os.getenv("LOGIN_WINDOW_SECONDS", "60"))
LOGIN_MAX_LENGTH = 200
PASSWORD_MAX_LENGTH = 100

REPORT_ORGANIZATION = os.getenv("REPORT_ORGANIZATION", "")
REPORT_RESPONSIBLE = os.getenv("REPORT_RESPONSIBLE", "")
REPORT_PERIOD_START = os.getenv("REPORT_PERIOD_START", "")
REPORT_PERIOD_END = os.getenv("REPORT_PERIOD_END", "")
REPORT_COMMISSION = [
    part.strip()
    for part in os.getenv("REPORT_COMMISSION", "").split(";")
    if part.strip()
]

WEAK_SECRETS = {
    "", "secret", "jwt_secret", "changeme", "change-me",
    "change_me", "test", "password", "123456",
    "change_me_local_secret_0123456789",
    "change_me_generate_a_random_64_hex_string",
}
MIN_SECRET_LENGTH = 32


def validate_config() -> None:
    if JWT_SECRET.strip().lower() in WEAK_SECRETS or len(JWT_SECRET) < MIN_SECRET_LENGTH:
        raise RuntimeError(
            "JWT_SECRET не задан или слишком простой: нужен минимум "
            f"{MIN_SECRET_LENGTH} символов случайной строки в переменной JWT_SECRET"
        )

