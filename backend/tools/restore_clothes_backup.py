"""Restore previously downloaded public clothes into the persistent backend.

Run only after DATABASE_URL and private Supabase Storage are configured.
The source ZIP contains clothes.json and image files named by clothing ID.
"""

import json
import os
import sys
from pathlib import Path
from zipfile import ZipFile

from services.database import connect
from services import remote_storage
from services.wardrobe import normalize_upload


def restore(zip_path):
    if not os.getenv('DATABASE_URL') or not remote_storage.configured():
        raise RuntimeError('DATABASE_URL, SUPABASE_URL and SUPABASE_SECRET_KEY are required')
    with ZipFile(zip_path) as archive:
        items = json.loads(archive.read('clothes.json').decode('utf-8-sig'))['items']
        names = set(archive.namelist())
        uploaded = [item for item in items if item.get('source') == 'upload']
        restored = 0
        for item in uploaded:
            variants = [(f'{item["id"]}{ext}', mime) for ext, mime in
                        (('.png', 'image/png'), ('.jpg', 'image/jpeg'), ('.webp', 'image/webp'))]
            filename, mime = next(((name, content_type) for name, content_type in variants
                                   if name in names), (None, None))
            if filename is None:
                raise RuntimeError(f'Missing image for {item["id"]}')
            with connect('wardrobe') as db:
                if db.execute('SELECT 1 FROM clothes WHERE id = ?', (item['id'],)).fetchone():
                    continue
            data = archive.read(filename)
            remote_storage.upload(f'clothes/{item["id"]}', data, mime)
            clean = normalize_upload(item)
            with connect('wardrobe') as db:
                db.execute('INSERT INTO clothes VALUES (?, ?, ?, ?, ?)',
                           (item['id'], 1, json.dumps(clean, ensure_ascii=False), mime, b''))
            restored += 1
    print(f'Restored {restored} of {len(uploaded)} public clothes')


if __name__ == '__main__':
    restore(Path(sys.argv[1]))
