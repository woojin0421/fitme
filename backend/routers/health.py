import os

from fastapi import APIRouter, HTTPException
from services.database import connect

router = APIRouter(tags=['health'])


@router.get('/health')
def health():
    if os.getenv('DATABASE_URL', '').strip():
        try:
            with connect('auth') as db:
                db.execute('SELECT 1').fetchone()
            with connect('wardrobe') as db:
                db.execute('SELECT 1').fetchone()
        except Exception:
            raise HTTPException(503, 'Persistent storage is unavailable') from None
    return {'status': 'ok', 'service': 'fitme'}
