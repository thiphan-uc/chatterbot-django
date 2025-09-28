from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = "dev"
DEBUG = True

INSTALLED_APPS = [
    "django.contrib.contenttypes",  # minimal for management command discovery
    "chatbot",
]

# Django DB not used by ChatterBot; keep a tiny sqlite to satisfy Django
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "dj.sqlite3",
    }
}
