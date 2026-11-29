import io
from fastapi import HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError
from config import ALLOWED_IMAGE_TYPES, MAX_IMAGE_BYTES


async def validated_image(upload: UploadFile) -> tuple[str, bytes, str]:
    try:
        data = await upload.read(MAX_IMAGE_BYTES + 1)
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, '사진은 각각 10MB 이하로 선택해 주세요.')
        if upload.content_type not in ALLOWED_IMAGE_TYPES:
            raise HTTPException(415, 'JPG, PNG, WEBP 사진만 지원합니다.')
        with Image.open(io.BytesIO(data)) as picture:
            if picture.format not in {'JPEG', 'PNG', 'WEBP'}:
                raise HTTPException(415, '지원하지 않는 이미지입니다.')
            picture.verify()
        return (f'image{ALLOWED_IMAGE_TYPES[upload.content_type]}', data, upload.content_type)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(400, '손상되었거나 너무 큰 이미지입니다.') from None
    finally:
        await upload.close()
