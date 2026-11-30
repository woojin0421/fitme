"""Restore public gallery snapshots saved before the Render migration.

The public API has no owner field, so these are attributed to a legacy archive
account and cannot be managed by their original owners until ownership is proven.
"""

import json
import os
import sys
import time
from pathlib import Path
from zipfile import ZipFile

from services.database import connect
from services import remote_storage


def restore(zip_path):
    if not os.getenv('DATABASE_URL') or not remote_storage.configured():
        raise RuntimeError('DATABASE_URL, SUPABASE_URL and SUPABASE_SECRET_KEY are required')
    with ZipFile(zip_path) as archive:
        items = json.loads(archive.read('snaps.json').decode('utf-8-sig'))['items']
        count = 0
        for item in items:
            result_id = item['path'].rsplit('/', 1)[-1]
            with connect('auth') as db:
                if db.execute('SELECT 1 FROM snaps WHERE result_id = ?', (result_id,)).fetchone():
                    continue
            remote_storage.upload(f'results/{result_id}.png', archive.read(result_id + '.png'), 'image/png')
            with connect('auth') as db:
                db.execute('INSERT INTO snaps VALUES (?, ?, ?)', (result_id, 'legacy-archive', int(time.time())))
                db.execute('INSERT INTO snap_clothes VALUES (?, ?)',
                           (result_id, json.dumps(item.get('clothes', []), ensure_ascii=False)))
            count += 1
    print(f'Restored {count} of {len(items)} public snapshots')


if __name__ == '__main__':
    restore(Path(sys.argv[1]))
