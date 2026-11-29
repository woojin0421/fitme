from fastapi import APIRouter
from fastapi.responses import FileResponse
from services.storage import get_result_path

router = APIRouter(prefix='/results', tags=['results'])


@router.get('/{result_id}')
def result_image(result_id: str):
    return FileResponse(get_result_path(result_id), media_type='image/png',
                        headers={'Cache-Control': 'no-store'})
