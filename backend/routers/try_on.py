from io import BytesIO
import logging
from time import monotonic
from uuid import uuid4

from typing import Literal
from fastapi import APIRouter, BackgroundTasks, File, Form, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers

from services.wardrobe import CATEGORIES, get_reference
from services.try_on import generate_try_on
from routers.auth import fitting_owner, record_fitting
from services.images import uploaded_photo, validated_image

router = APIRouter(prefix='/try-on', tags=['try-on'])
logger = logging.getLogger(__name__)
jobs: dict[str, dict] = {}


@router.get('/jobs/{job_id}')
async def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, '피팅 작업을 찾을 수 없어요. 서버가 다시 시작됐을 수 있어요.')
    return {key: value for key, value in job.items() if key != 'finished'}


FitType = Literal['over', 'regular', 'slim']


async def run_outfit_job(job_id, person, garment, extra, owner, item_ids=None, fits=None):
    job = jobs[job_id]
    logger.info('Fitting job started: %s', job_id)
    try:
        result = await generate_try_on(person, garment, extra, fits=fits)
        if owner:
            await run_in_threadpool(record_fitting, result['result_id'], owner, item_ids)
        job.update(status='done', result_path=result['result_path'])
    except HTTPException as error:
        logger.warning('Fitting job failed: %s (HTTP %s)', job_id, error.status_code)
        job.update(status='failed', detail=error.detail)
    except Exception:
        logger.exception('Outfit generation failed')
        job.update(status='failed', detail='피팅 이미지를 생성하지 못했어요.')
    finally:
        await person.close()
        await garment.close()
        job['finished'] = monotonic()


async def queue_fitting(tasks, person_photo, garment, extra, owner, item_ids=None, fits=None):
    filename, data, mime = await validated_image(person_photo)
    garment_name, garment_data, garment_mime = await validated_image(garment)
    now = monotonic()
    for key, job in list(jobs.items()):
        if 'finished' in job and now - job['finished'] > 900:
            del jobs[key]
    if any(job['status'] == 'pending' for job in jobs.values()):
        raise HTTPException(429, '다른 피팅을 생성하고 있어요. 잠시 후 다시 시도해 주세요.')
    person = UploadFile(BytesIO(data), filename=filename, headers=Headers({'content-type': mime}))
    cloth = UploadFile(BytesIO(garment_data), filename=garment_name, headers=Headers({'content-type': garment_mime}))
    job_id = uuid4().hex
    jobs[job_id] = {'status': 'pending'}
    tasks.add_task(run_outfit_job, job_id, person, cloth, extra, owner, item_ids, fits)
    logger.info('Fitting upload accepted: %s', job_id)
    return JSONResponse({'job_id': job_id}, status_code=202)


@router.post('')
async def try_on(
    background_tasks: BackgroundTasks,
    person_photo: UploadFile | None = File(None),
    cloth_photo: UploadFile | None = File(None),
    async_job: bool = Form(False),
    authorization: str | None = Header(None),
    person_base64: list[str] | None = Form(None),
    cloth_base64: list[str] | None = Form(None),
    top_fit: FitType | None = Form(None),
    bottom_fit: FitType | None = Form(None),
    outer_fit: FitType | None = Form(None),
):
    person_photo = uploaded_photo(person_photo, person_base64)
    cloth_photo = uploaded_photo(cloth_photo, cloth_base64)
    owner = await run_in_threadpool(fitting_owner, authorization)
    fits = {'top': top_fit, 'bottom': bottom_fit, 'outer': outer_fit}
    if async_job:
        return await queue_fitting(background_tasks, person_photo, cloth_photo, [], owner, fits=fits)
    result = await generate_try_on(person_photo, cloth_photo, fits=fits)
    if owner:
        await run_in_threadpool(record_fitting, result['result_id'], owner)
    return result


@router.post('/outfit')
async def try_on_outfit(
    background_tasks: BackgroundTasks,
    person_photo: UploadFile | None = File(None),
    person_base64: list[str] | None = Form(None),
    item_ids: list[str] = Form(...),
    async_job: bool = Form(False),
    authorization: str | None = Header(None),
    top_fit: FitType | None = Form(None),
    bottom_fit: FitType | None = Form(None),
    outer_fit: FitType | None = Form(None),
):
    person_photo = uploaded_photo(person_photo, person_base64)
    owner = await run_in_threadpool(fitting_owner, authorization)
    fits = {'top': top_fit, 'bottom': bottom_fit, 'outer': outer_fit}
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
    if async_job:
        return await queue_fitting(background_tasks, person_photo, cloth, [ref for _, ref in references[1:]], owner, [item['id'] for item, _ in references], fits=fits)
    result = await generate_try_on(person_photo, cloth, [ref for _, ref in references[1:]], fits=fits)
    if owner:
        await run_in_threadpool(record_fitting, result['result_id'], owner, [item['id'] for item, _ in references])
    return {**result, 'item_ids': [item['id'] for item, _ in references]}


@router.post('/item')
async def try_on_item(background_tasks: BackgroundTasks, person_photo: UploadFile | None = File(None), item_id: str = Form(...), async_job: bool = Form(False), authorization: str | None = Header(None), person_base64: list[str] | None = Form(None), top_fit: FitType | None = Form(None), bottom_fit: FitType | None = Form(None), outer_fit: FitType | None = Form(None)):
    person_photo = uploaded_photo(person_photo, person_base64)
    owner = await run_in_threadpool(fitting_owner, authorization)
    fits = {'top': top_fit, 'bottom': bottom_fit, 'outer': outer_fit}
    item, (filename, data, mime) = await run_in_threadpool(get_reference, item_id)
    garment = UploadFile(BytesIO(data), filename=filename, headers=Headers({'content-type': mime}))
    if async_job:
        return await queue_fitting(background_tasks, person_photo, garment, [], owner, [item['id']], fits=fits)
    result = await generate_try_on(person_photo, garment, fits=fits)
    if owner:
        await run_in_threadpool(record_fitting, result['result_id'], owner, [item['id']])
    return {**result, 'item_ids': [item['id']]}
