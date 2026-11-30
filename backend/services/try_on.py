import asyncio
import base64
import os
from fastapi import HTTPException, UploadFile
from openai import AsyncOpenAI, APIError, APITimeoutError, AuthenticationError, RateLimitError
from services.images import validated_image
from services.storage import save_result

generation_lock = asyncio.Lock()
TRY_ON_PROMPT = (
    'Create one photorealistic virtual try-on image. Image 1 is the person '
    'and must remain the base photograph. Image 2 is only the garment reference. '
    'Dress the person in the exact garment from image 2, preserving its color, '
    'material, silhouette, length, hood, fastenings, pockets and visible details. '
    'Preserve the person identity, face, hair, body proportions, pose, hands '
    'and framing. Replace the background with a clean, neutral white studio backdrop. '
    'Use realistic fit, lighting, shadows and fabric folds. Return only the '
    'edited photograph, no collage, labels or reference images.'
)


FIT_LABELS = {'over': 'oversized', 'regular': 'regular', 'slim': 'slim'}


async def generate_try_on(
    person_photo: UploadFile,
    cloth_photo: UploadFile,
    extra_references: list[tuple[str, bytes, str]] | None = None,
    fits: dict[str, str | None] | None = None,
) -> dict:
    try:
        if not os.getenv('OPENAI_API_KEY'):
            raise HTTPException(503, 'backend/.env에 OPENAI_API_KEY를 설정해 주세요.')
        person = await validated_image(person_photo)
        cloth = await validated_image(cloth_photo)
        references = [cloth, *(extra_references or [])]
        prompt = TRY_ON_PROMPT
        if extra_references:
            prompt = (
                'Edit image 1 to show this person wearing the complete outfit shown in the '
                'remaining reference images, in order: top, bottom, optional outer layer. '
                'Preserve each reference garment’s silhouette, length, color and details. '
                'Keep the person’s face, hair, proportions, pose and framing. '
                'Replace the background with a clean, neutral white studio backdrop. '
                'Return one realistic edited photograph.'
            )
        if fits:
            fit_parts = [f'{k}={FIT_LABELS[v]}' for k, v in fits.items() if v in FIT_LABELS]
            if fit_parts:
                prompt += f" Fit: {', '.join(fit_parts)}."
        if generation_lock.locked():
            raise HTTPException(429, '다른 이미지를 생성 중입니다. 완료 후 다시 시도해 주세요.')
        async with generation_lock:
            try:
                async with AsyncOpenAI(timeout=240.0, max_retries=0) as client:
                    response = await client.images.edit(
                        model=os.getenv('OPENAI_IMAGE_MODEL', 'gpt-image-2'),
                        image=[person, *references], prompt=prompt,
                        n=1, size='1024x1536',
                        quality=os.getenv('OPENAI_IMAGE_QUALITY', 'low'), output_format='png',
                    )
                if not response.data or not response.data[0].b64_json:
                    raise HTTPException(502, '이미지 결과가 비어 있습니다.')
                result_id = save_result(base64.b64decode(response.data[0].b64_json))
                return {'result_id': result_id, 'result_path': f'/results/{result_id}',
                        'message': 'AI 생성 이미지로 실제 착용 모습과 다를 수 있습니다.'}
            except AuthenticationError:
                raise HTTPException(503, 'OpenAI API 키를 확인해 주세요.') from None
            except RateLimitError:
                raise HTTPException(429, 'OpenAI 잔액 또는 사용량 제한을 확인해 주세요.') from None
            except APITimeoutError:
                raise HTTPException(504, '생성 응답 시간이 초과되었습니다. 재요청 시 추가 비용이 발생할 수 있습니다.') from None
            except APIError:
                raise HTTPException(502, 'OpenAI 요청 실패: 모델 접근 권한, 이미지 정책 또는 설정을 확인해 주세요.') from None
    finally:
        await person_photo.close()
        await cloth_photo.close()
