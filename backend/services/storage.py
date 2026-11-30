from uuid import UUID, uuid4
from pathlib import Path
from fastapi import HTTPException, UploadFile
from config import ALLOWED_IMAGE_TYPES, ALLOWED_PRESETS, MAX_IMAGE_BYTES, RESULT_DIR, UPLOAD_DIR
from services import remote_storage


def save_result(data: bytes) -> str:
    result_id = str(uuid4())
    if remote_storage.enabled():
        remote_storage.upload(f'results/{result_id}.png', data, 'image/png')
    else:
        (RESULT_DIR / f'{result_id}.png').write_bytes(data)
    return result_id


def get_result_path(result_id: str) -> Path:
    try:
        safe_id = str(UUID(result_id))
    except ValueError:
        raise HTTPException(404, '결과가 없습니다.') from None
    path = RESULT_DIR / f'{safe_id}.png'
    if not path.is_file():
        raise HTTPException(404, '결과가 없습니다.')
    return path


def get_result_data(result_id: str) -> bytes:
    try:
        safe_id = str(UUID(result_id))
    except ValueError:
        raise HTTPException(404, '결과를 찾을 수 없습니다.') from None
    if remote_storage.enabled():
        try:
            return remote_storage.download(f'results/{safe_id}.png')
        except FileNotFoundError:
            raise HTTPException(404, '결과를 찾을 수 없습니다.') from None
    return get_result_path(safe_id).read_bytes()


async def create_upload_session(photo: UploadFile, preset: str) -> dict:
    try:
        if preset not in ALLOWED_PRESETS:
            raise HTTPException(400, '지원하지 않는 스타일 프리셋입니다.')
        extension = ALLOWED_IMAGE_TYPES.get(photo.content_type)
        if extension is None:
            raise HTTPException(400, 'JPG, PNG, WEBP 이미지만 업로드할 수 있습니다.')
        data = await photo.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, '파일 크기는 10MB 이하여야 합니다.')
        session_id = str(uuid4())
        filename = f'{session_id}{extension}'
        if remote_storage.enabled():
            remote_storage.upload(f'uploads/{filename}', data, photo.content_type)
        else:
            (UPLOAD_DIR / filename).write_bytes(data)
        return {'session_id': session_id, 'preset': preset, 'filename': filename,
                'message': '사진 업로드가 완료되었습니다.'}
    finally:
        await photo.close()
