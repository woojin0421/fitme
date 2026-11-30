import json
from functools import lru_cache
from itertools import product
from uuid import uuid4

from fastapi import HTTPException

from config import BASE_DIR, DATA_DIR, ALLOWED_IMAGE_TYPES
from services.database import connect as db_connect
from services import remote_storage

DATA = BASE_DIR / 'data'
CATALOG = BASE_DIR.parent / 'musinsa_dataset'
CATEGORIES = ('top', 'bottom', 'outer')


@lru_cache(maxsize=1)
def annotations():
    return json.loads((DATA / 'style_annotations.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def catalog():
    labels = {row['goods_no']: row for row in annotations()['items']}
    items = {}
    for category in CATEGORIES:
        for path in sorted((CATALOG / category).glob('*.json')):
            entry = json.loads(path.read_text(encoding='utf-8-sig'))
            photo = path.with_suffix('.png')
            if not photo.is_file():
                continue
            goods_no = entry['goods_no']
            item_id = str(goods_no)
            annotation = labels.get(goods_no, {})
            items[item_id] = ({
                'id': item_id, 'goods_no': goods_no, 'category': category,
                'name': entry['name'], 'brand': entry.get('brand'), 'price': entry.get('price'),
                'style_labels': annotation.get('style_labels', []),
                'label_status': annotation.get('label_status', 'unlabeled'),
                'image_path': f'/clothes/{item_id}/image', 'source': 'catalog',
                'visibility': 'public',
            }, photo)
    return items


def normalize_upload(item):
    """Present older uploads with the same public fields as catalog items."""
    labels = item.get('style_labels')
    if labels is None:
        labels = item.get('predicted_styles', [])
    return {
        'id': item['id'], 'goods_no': None, 'category': item['category'],
        'name': item['name'], 'brand': item.get('brand'), 'price': item.get('price'),
        'style_labels': labels, 'label_status': item.get('label_status', 'predicted'),
        'image_path': item.get('image_path'), 'source': 'upload',
        'visibility': item.get('visibility', 'public'),
    }


def register(name, category, public, image, prediction, brand=None, price=None):
    item_id = str(uuid4())
    item = {'id': item_id, 'goods_no': None, 'name': name, 'category': category, 'source': 'upload',
            'visibility': 'public' if public else 'private',
            'brand': brand, 'price': price,
            'style_labels': prediction.get('predicted_styles', []),
            'label_status': 'predicted'}
    if public:
        item['image_path'] = f'/clothes/{item_id}/image'
    _, data, mime = image
    if remote_storage.enabled():
        remote_storage.upload(f'clothes/{item_id}', data, mime)
    with db_connect('wardrobe') as db:
        db.execute('INSERT INTO clothes (id, public, metadata, mime, image) VALUES (?, ?, ?, ?, ?)',
                   (item_id, int(public), json.dumps(item, ensure_ascii=False), mime,
                    b'' if remote_storage.enabled() else data))
    return normalize_upload(item)


def list_clothes():
    with db_connect('wardrobe') as db:
        uploaded = db.execute('SELECT metadata FROM clothes WHERE public = 1 ORDER BY id').fetchall()
    return [item for item, _ in catalog().values()] + [normalize_upload(json.loads(row[0])) for row in uploaded]


def get_reference(item_id):
    if item_id in catalog():
        item, path = catalog()[item_id]
        return item, (path.name, path.read_bytes(), 'image/png')
    with db_connect('wardrobe') as db:
        row = db.execute('SELECT metadata, mime, image FROM clothes WHERE id = ? AND public = 1',
                         (item_id,)).fetchone()
    if row is None:
        raise HTTPException(404, '해당 의류를 찾을 수 없습니다.')
    metadata, mime, data = row
    if remote_storage.enabled():
        data = remote_storage.download(f'clothes/{item_id}')
    return normalize_upload(json.loads(metadata)), (f'garment{ALLOWED_IMAGE_TYPES[mime]}', bytes(data), mime)


def recommend(style, include_outer, *, photo_match=None):
    import random
    items = list_clothes()
    groups = [[item for item in items if item['category'] == category] for category in CATEGORIES]
    if not include_outer or not groups[2]:
        groups[2] = [None]

    def match(item):
        if photo_match is not None:
            return photo_match(item)
        if style in item.get('style_labels', []):
            return 0.6 if item.get('label_status') == 'needs_review' else 1.0
        return 0.0

    # Pick top scoring candidates with minor shuffle jitter so the exact same set isn't always returned
    cand_groups = []
    for g in groups:
        if not g:
            cand_groups.append([None])
            continue
        # Score each item with small random tie-breaker for diversity
        scored = [(item, (match(item) if item else 0) + random.uniform(0, 0.08)) for item in g]
        scored.sort(key=lambda x: -x[1])
        cand_groups.append([item for item, _ in scored[:12]])

    outfits = []
    for combination in product(*cand_groups):
        garments = [item for item in combination if item]
        if not garments:
            continue
        score = sum(map(match, garments)) / len(garments)
        outfits.append({'score': round(score, 4), 'clothes': garments,
                        'item_ids': [item['id'] for item in garments]})
    
    # Shuffle slightly within top scores to recommend varied outfits across users
    outfits.sort(key=lambda outfit: -(outfit['score'] + random.uniform(0, 0.05)))
    return outfits[:3]
