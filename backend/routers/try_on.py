from io import BytesIO

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from starlette.datastructures import Headers

from services.wardrobe import CATEGORIES, get_reference
from services.try_on import generate_try_on

router = APIRouter(prefix='/try-on', tags=['try-on'])


@router.post('')
async def try_on(person_photo: UploadFile = File(...), cloth_photo: UploadFile = File(...)):
    return await generate_try_on(person_photo, cloth_photo)


@router.post('/outfit')
async def try_on_outfit(
    person_photo: UploadFile = File(...),
    item_ids: list[str] = Form(...),
):
    item_ids = [part.strip() for value in item_ids for part in value.split(',')]
    if not 2 <= len(item_ids) <= 3 or not all(item_ids):
        raise HTTPException(422, '상품 ID를 2개 또는 3개 입력해 주세요.')
    references = [await run_in_threadpool(get_reference, item_id) for item_id in item_ids]
    categories = [item['category'] for item, _ in references]
    if len(set(categories)) != len(categories) or not {'top', 'bottom'} <= set(categories):
        raise HTTPException(422, '상의와 하의는 각각 하나씩, 아우터는 최대 하나를 선택해 주세요.')
    references.sort(key=lambda row: CATEGORIES.index(row[0]['category']))
    filename, data, mime = references[0][1]
    cloth = UploadFile(BytesIO(data), filename=filename, headers=Headers({'content-type': mime}))
    result = await generate_try_on(person_photo, cloth, [ref for _, ref in references[1:]])
    return {**result, 'item_ids': [item['id'] for item, _ in references]}


@router.post('/item')
async def try_on_item(person_photo: UploadFile = File(...), item_id: str = Form(...)):
    item, (filename, data, mime) = await run_in_threadpool(get_reference, item_id)
    garment = UploadFile(BytesIO(data), filename=filename, headers=Headers({'content-type': mime}))
    result = await generate_try_on(person_photo, garment)
    return {**result, 'item_ids': [item['id']]}
