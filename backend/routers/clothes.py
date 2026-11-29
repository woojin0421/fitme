import logging
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from services import wardrobe
from services.images import validated_image
from services.style_model import predict_styles
from routers.auth import Style

router = APIRouter(prefix='/clothes', tags=['clothes'])
logger = logging.getLogger(__name__)


@router.get('')
def list_clothes(category: Literal['top', 'bottom', 'outer'] | None = None):
    items = wardrobe.list_clothes()
    return {'items': [item for item in items if category is None or item['category'] == category]}


@router.post('', status_code=201)
async def upload_clothes(
    photo: UploadFile | None = File(None),
    name: str = Form(..., min_length=1, max_length=160),
    category: Literal['top', 'bottom', 'outer'] = Form(...),
    public: bool = Form(False),
    reference_id: str | None = Form(None),
    style: Style | None = Form(None),
):
    if reference_id:
        _, image = await run_in_threadpool(wardrobe.get_reference, reference_id)
    elif photo:
        image = await validated_image(photo)
    else:
        raise HTTPException(422, '상품이나 옷 사진을 선택해 주세요.')
    name = name.strip()
    if not name:
        raise HTTPException(422, '옷 이름을 입력해 주세요.')
    try:
        if style:
            prediction = {'predicted_styles': [style], 'style_scores': {style: 1.0}}
        else:
            prediction = await run_in_threadpool(predict_styles, image[1])
    except (ImportError, OSError, RuntimeError):
        logger.exception('Style inference failed')
        raise HTTPException(503, '스타일 모델을 실행할 수 없습니다.') from None
    return await run_in_threadpool(wardrobe.register, name, category, public, image, prediction)


@router.get('/{item_id}/image')
def clothes_image(item_id: str):
    _, (_, data, mime) = wardrobe.get_reference(item_id)
    return Response(data, media_type=mime, headers={'X-Content-Type-Options': 'nosniff'})
