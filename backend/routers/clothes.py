import logging
import json
import os
import time
from uuid import uuid4
from base64 import b64encode
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib.error import URLError
from typing import Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from services import wardrobe
from services.database import connect as db_connect
from services.images import uploaded_photo, validated_image
from services.background_removal import remove_background_simple
from services.style_model import predict_styles
from routers.auth import Style

router = APIRouter(prefix='/clothes', tags=['clothes'])
logger = logging.getLogger(__name__)


def search_web_image(data: bytes, key: str):
    request = Request('https://vision.googleapis.com/v1/images:annotate',
        data=json.dumps({'requests': [{'image': {'content': b64encode(data).decode()},
            'features': [{'type': 'WEB_DETECTION', 'maxResults': 12}]}]}).encode(),
        headers={'Content-Type': 'application/json', 'X-Goog-Api-Key': key})
    try:
        with urlopen(request, timeout=20) as response:
            result = json.load(response)['responses'][0]
    except (URLError, TimeoutError, ValueError, KeyError, IndexError):
        raise HTTPException(502, '이미지 검색에 실패했어요. 잠시 후 다시 시도해 주세요.') from None
    if result.get('error'):
        raise HTTPException(502, '이미지 검색 서비스에서 사진을 처리하지 못했어요.')
    matches = []
    seen = set()
    for page in result.get('webDetection', {}).get('pagesWithMatchingImages', []):
        url = page.get('url', '')
        title = page.get('pageTitle', '').strip()
        if not title or urlsplit(url).scheme != 'https' or url in seen:
            continue
        images = page.get('fullMatchingImages') or page.get('partialMatchingImages') or []
        image = next((x['url'] for x in images if x.get('url', '').startswith('https://')), None)
        seen.add(url)
        matches.append({'title': title, 'url': url, 'image_url': image, 'exact_image': bool(page.get('fullMatchingImages'))})
    return {'matches': matches}


@router.post('/search-by-photo')
async def search_by_photo(photo: UploadFile = File(...)):
    key = os.getenv('GOOGLE_VISION_API_KEY', '').strip()
    if not key:
        raise HTTPException(503, '사진 검색 API가 아직 연결되지 않았어요.')
    _, data, _ = await validated_image(photo)
    return await run_in_threadpool(search_web_image, data, key)


@router.get('')
def list_clothes(category: Literal['top', 'bottom', 'outer'] | None = None):
    items = wardrobe.list_clothes()
    with db_connect('wardrobe') as db:
        counts = dict(db.execute('SELECT item_id, COUNT(*) FROM clothes_comments GROUP BY item_id').fetchall())
    res = []
    for item in items:
        if category is None or item['category'] == category:
            item_copy = dict(item)
            item_copy['comment_count'] = counts.get(item['id'], 0)
            res.append(item_copy)
    return {'items': res}


@router.post('', status_code=201)
async def upload_clothes(
    photo: UploadFile | None = File(None),
    name: str = Form(..., min_length=1, max_length=160),
    category: Literal['top', 'bottom', 'outer'] = Form(...),
    public: bool = Form(False),
    reference_id: str | None = Form(None),
    style: Style | None = Form(None),
    brand: str | None = Form(None, max_length=80),
    price: int | None = Form(None, ge=0),
    photo_base64: list[str] | None = Form(None),
):
    if reference_id:
        _, image = await run_in_threadpool(wardrobe.get_reference, reference_id)
    elif photo or photo_base64:
        image = await validated_image(uploaded_photo(photo, photo_base64))
        # Remove background & center onto clean white catalog background
        processed_data, processed_mime = await run_in_threadpool(remove_background_simple, image[1])
        image = (image[0], processed_data, processed_mime)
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
    item = await run_in_threadpool(
        wardrobe.register, name, category, public, image, prediction,
        brand.strip() if brand else None, price,
    )
    return item


@router.patch('/{item_id}')
async def update_clothes(
    item_id: str,
    name: str | None = Form(None, max_length=160),
    brand: str | None = Form(None, max_length=80),
    price: int | None = Form(None, ge=0),
):
    with db_connect('wardrobe') as db:
        row = db.execute('SELECT metadata FROM clothes WHERE id = ?', (item_id,)).fetchone()
    if row is None:
        raise HTTPException(404, '해당 의류를 찾을 수 없습니다.')
    meta = json.loads(row[0])
    if name is not None and name.strip():
        meta['name'] = name.strip()
    if brand is not None:
        meta['brand'] = brand.strip() or None
    if price is not None:
        meta['price'] = price
    with db_connect('wardrobe') as db:
        db.execute('UPDATE clothes SET metadata = ? WHERE id = ?',
                   (json.dumps(meta, ensure_ascii=False), item_id))
    return wardrobe.normalize_upload(meta)


@router.get('/{item_id}/comments')
def list_comments(item_id: str):
    with db_connect('wardrobe') as db:
        rows = db.execute('SELECT id, author, text FROM clothes_comments WHERE item_id = ? ORDER BY created DESC',
                          (item_id,)).fetchall()
    return {'items': [{'id': rid, 'author': author, 'text': text} for rid, author, text in rows]}


@router.post('/{item_id}/comments', status_code=201)
def add_comment(item_id: str, text: str = Form(..., min_length=1, max_length=300)):
    clean = text.strip()
    if not clean:
        raise HTTPException(422, '댓글 내용을 입력해 주세요.')
    entry = {'id': str(uuid4()), 'author': '사용자', 'text': clean}
    with db_connect('wardrobe') as db:
        db.execute('INSERT INTO clothes_comments VALUES (?, ?, ?, ?, ?)',
                   (entry['id'], item_id, entry['author'], clean, int(time.time())))
    return entry


@router.get('/{item_id}/image')
def clothes_image(item_id: str):
    _, (_, data, mime) = wardrobe.get_reference(item_id)
    return Response(data, media_type=mime, headers={'X-Content-Type-Options': 'nosniff'})
