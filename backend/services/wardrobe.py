import json
import sqlite3
from contextlib import closing
from functools import lru_cache
from itertools import product
from uuid import uuid4

from fastapi import HTTPException

from config import BASE_DIR, ALLOWED_IMAGE_TYPES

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
            }, photo)
    return items


def connect():
    db = sqlite3.connect(DATA / 'wardrobe.sqlite3')
    db.execute("""CREATE TABLE IF NOT EXISTS clothes (
        id TEXT PRIMARY KEY, public INTEGER NOT NULL, metadata TEXT NOT NULL,
        mime TEXT NOT NULL, image BLOB NOT NULL
    )""")
    return db


def register(name, category, public, image, prediction):
    item_id = str(uuid4())
    item = {'id': item_id, 'name': name, 'category': category, 'source': 'upload',
            'visibility': 'public' if public else 'private', **prediction}
    if public:
        item['image_path'] = f'/clothes/{item_id}/image'
    _, data, mime = image
    with closing(connect()) as db, db:
        db.execute('INSERT INTO clothes VALUES (?, ?, ?, ?, ?)',
                   (item_id, public, json.dumps(item, ensure_ascii=False), mime, data))
    return item


def list_clothes():
    with closing(connect()) as db:
        uploaded = db.execute('SELECT metadata FROM clothes WHERE public = 1 ORDER BY id').fetchall()
    return [item for item, _ in catalog().values()] + [json.loads(row[0]) for row in uploaded]


def get_reference(item_id):
    if item_id in catalog():
        item, path = catalog()[item_id]
        return item, (path.name, path.read_bytes(), 'image/png')
    with closing(connect()) as db:
        row = db.execute('SELECT metadata, mime, image FROM clothes WHERE id = ? AND public = 1',
                         (item_id,)).fetchone()
    if row is None:
        raise HTTPException(404, '해당 의류를 찾을 수 없습니다.')
    metadata, mime, data = row
    return json.loads(metadata), (f'garment{ALLOWED_IMAGE_TYPES[mime]}', data, mime)


def recommend(style, include_outer, *, photo_match=None):
    items = list_clothes()
    groups = [[item for item in items if item['category'] == category] for category in CATEGORIES]
    if not include_outer or not groups[2]:
        groups[2] = [None]

    def match(item):
        if photo_match is not None:
            return photo_match(item)
        if item['source'] == 'upload':
            return item['style_scores'].get(style, 0)
        if style in item['style_labels']:
            return 0.6 if item['label_status'] == 'needs_review' else 1.0
        return 0.0

    # Keep candidate generation bounded as the shared catalog grows.
    groups = [sorted(group, key=lambda item: -match(item) if item else 0)[:12]
              for group in groups]
    outfits = []
    for combination in product(*groups):
        garments = [item for item in combination if item]
        score = sum(map(match, garments)) / len(garments)
        outfits.append({'score': round(score, 4), 'clothes': garments,
                        'item_ids': [item['id'] for item in garments]})
    return sorted(outfits, key=lambda outfit: -outfit['score'])[:3]
