import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / '.env')
DATA_DIR = Path(os.getenv('FITME_DATA_DIR', str(BASE_DIR / 'data')))
RESULT_DIR = Path(os.getenv('FITME_RESULT_DIR', str(BASE_DIR / 'results')))
UPLOAD_DIR = Path(os.getenv('FITME_UPLOAD_DIR', str(BASE_DIR / 'uploads')))
for directory in (DATA_DIR, RESULT_DIR, UPLOAD_DIR):
    directory.mkdir(parents=True, exist_ok=True)
MAX_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp'}
ALLOWED_PRESETS = {'school', 'casual', 'meeting'}
CORS_ORIGINS = [x.strip() for x in os.getenv('CORS_ORIGINS', 'http://localhost:8081').split(',') if x.strip()]


def validate_persistence_config():
    names = ('DATABASE_URL', 'SUPABASE_URL', 'SUPABASE_SECRET_KEY')
    present = [name for name in names if os.getenv(name, '').strip()]
    if present and len(present) != len(names):
        raise RuntimeError(f'Persistent storage requires all of: {", ".join(names)}')
