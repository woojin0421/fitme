from typing import Literal

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool

from services import wardrobe
from services.images import validated_image
from services.photo_recommendations import recommend_from_photo

router = APIRouter(tags=['recommendations'])
Style = Literal['casual', 'street', 'minimal', 'dandy', 'amekaji', 'sporty', 'gorpcore']
PhotoStyle = Literal['auto', 'casual', 'street', 'minimal', 'dandy', 'amekaji', 'sporty', 'gorpcore']
STYLE_HELP = 'casual 캐주얼, street 스트릿, minimal 미니멀, dandy 댄디, amekaji 아메카지, sporty 스포티, gorpcore 고프코어'


@router.post('/recommendations/from-photo')
async def recommendations_from_photo(
    person_photo: UploadFile = File(...),
    style: PhotoStyle = Form('auto', description=f'auto 사진으로 자동 분석. {STYLE_HELP}'),
    include_outer: bool = Form(False),
):
    _, data, _ = await validated_image(person_photo)
    return await run_in_threadpool(recommend_from_photo, data, None if style == 'auto' else style, include_outer)


@router.get('/styles')
def list_styles():
    return {'styles': wardrobe.annotations()['styles']}


@router.get('/recommendations')
def recommendations(style: Style, include_outer: bool = False):
    return {'style': style, 'outfits': wardrobe.recommend(style, include_outer)}
