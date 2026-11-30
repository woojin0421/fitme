import logging
import os

from fastapi import APIRouter, HTTPException
from services.database import connect

router = APIRouter(tags=['health'])
logger = logging.getLogger(__name__)


@router.get('/health')
def health():
    if os.getenv('DATABASE_URL', '').strip():
        try:
            with connect('auth') as db:
                db.execute('SELECT 1').fetchone()
            with connect('wardrobe') as db:
                db.execute('SELECT 1').fetchone()
        except Exception as e:
            logger.exception('Database health check failed: %s', e)
            raise HTTPException(503, f'Persistent storage error: {e}') from None
    return {'status': 'ok', 'service': 'fitme'}
