from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse
from services.storage import get_result_path
from routers.auth import database, session

router = APIRouter(prefix='/results', tags=['results'])


@router.get('/{result_id}')
def result_image(result_id: str, authorization: str | None = Header(None)):
    path = get_result_path(result_id)
    result_id = path.stem
    with database() as db:
        owner = db.execute('SELECT email FROM fittings WHERE result_id = ?', (result_id,)).fetchone()
        public = db.execute('SELECT 1 FROM snaps WHERE result_id = ?', (result_id,)).fetchone()
        if owner and not public and (not authorization or session(db, authorization)[1] != owner[0]):
            raise HTTPException(404, '피팅 이미지를 찾을 수 없어요.')
    return FileResponse(path, media_type='image/png',
                        headers={'Cache-Control': 'no-store'})
