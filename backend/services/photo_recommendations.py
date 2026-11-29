import io
import logging
from functools import lru_cache
from math import dist, sqrt

from fastapi import HTTPException
from PIL import Image, ImageOps

from services import wardrobe
from services.style_model import predict_styles

logger = logging.getLogger(__name__)


def dominant_color(image):
    rgba = image.convert('RGBA')
    rgba.thumbnail((64, 64))
    pixels = [rgb[:3] for rgb in rgba.getdata() if rgb[3] > 128]
    if not pixels:
        return None
    strip = Image.new('RGB', (len(pixels), 1))
    strip.putdata(pixels)
    quantized = strip.quantize(colors=5)
    _, index = max(quantized.getcolors())
    return tuple(quantized.getpalette()[3 * index:3 * index + 3])


@lru_cache(maxsize=512)
def garment_color(item_id):
    _, (_, data, _) = wardrobe.get_reference(item_id)
    with Image.open(io.BytesIO(data)) as image:
        return dominant_color(image)


def recommend_from_photo(data, style, include_outer):
    with Image.open(io.BytesIO(data)) as uploaded:
        image = ImageOps.exif_transpose(uploaded)
        width, height = image.size
        # Portrait framing heuristic for a centered, standing subject.
        left, right = round(width * 0.28), round(width * 0.72)
        top = image.crop((left, round(height * .25), right, round(height * .51)))
        bottom = image.crop((left, round(height * .53), right, round(height * .81)))
        colors = {'top': dominant_color(top), 'bottom': dominant_color(bottom)}
        colors['outer'] = colors['top']
        buffer = io.BytesIO()
        image.crop((left, round(height * .24), right, round(height * .82))).save(buffer, 'PNG')
    try:
        scores = predict_styles(buffer.getvalue())['style_scores']
    except (ImportError, OSError, RuntimeError):
        logger.exception('Photo style inference failed')
        raise HTTPException(503, '사진 스타일 분석 모델을 실행할 수 없습니다.') from None
    inferred = max(scores, key=scores.get)

    def color_match(item):
        source = colors[item['category']]
        target = garment_color(item['id'])
        return 1 - dist(source, target) / (255 * sqrt(3)) if source and target else .5

    def match(item):
        item_scores = item.get('style_scores')
        if item_scores is None:
            confidence = .6 if item.get('label_status') == 'needs_review' else 1.
            item_scores = dict.fromkeys(item.get('style_labels', []), confidence)
        photo_style = max((scores.get(label, 0) * value for label, value in item_scores.items()), default=0)
        if style:
            return .5 * item_scores.get(style, 0) + .3 * photo_style + .2 * color_match(item)
        return .65 * photo_style + .35 * color_match(item)

    outfits = wardrobe.recommend(style or inferred, include_outer, photo_match=match)
    style_names = wardrobe.annotations()['styles']
    for outfit in outfits:
        closest = max(outfit['clothes'], key=color_match)
        category = {'top': '상의', 'bottom': '하의', 'outer': '아우터'}[closest['category']]
        direction = f'선택한 {style_names[style]} 스타일과' if style else f'사진에서 추정한 {style_names[inferred]} 분위기와'
        outfit['reason'] = f'{direction} 사진 속 옷 색을 함께 고려했어요. 조합에서 {category} 색이 사진의 해당 영역과 가장 가까워요.'
    return {
        'style': style or inferred,
        'photo_analysis': {
            'estimated_style': inferred,
            'style_scores': scores,
            'estimated_colors': {key: '#%02x%02x%02x' % value if value else None
                                 for key, value in colors.items()},
        },
        'outfits': outfits,
    }
