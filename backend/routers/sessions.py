from fastapi import APIRouter, File, Form, UploadFile
from services.storage import create_upload_session

router = APIRouter(prefix='/sessions', tags=['sessions'])


@router.post('')
async def create_session(photo: UploadFile = File(...), preset: str = Form(...)):
    return await create_upload_session(photo, preset)
