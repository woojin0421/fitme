"""Import the 10 backup clothes into Supabase (clothes table)."""

import json
from pathlib import Path
from services.database import connect as db_connect
from services.wardrobe import normalize_upload

BACKUP_PATH = Path(__file__).resolve().parents[2] / 'render_backup_20261130' / 'clothes.json'

def import_clothes():
    if not BACKUP_PATH.is_file():
        print(f"Backup file not found at {BACKUP_PATH}")
        return

    data = json.loads(BACKUP_PATH.read_text(encoding='utf-8'))
    items = data.get('items', [])
    uploaded_items = [item for item in items if item.get('source') == 'upload']

    print(f"Found {len(uploaded_items)} uploaded items to import.")

    with db_connect('wardrobe') as db:
        for item in uploaded_items:
            item_id = item['id']
            metadata = json.dumps(normalize_upload(item), ensure_ascii=False)
            # Insert into clothes table
            db.execute(
                'INSERT INTO clothes (id, public, metadata, mime, image) VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET metadata = EXCLUDED.metadata',
                (item_id, 1, metadata, 'image/jpeg', b'')
            )
            print(f"Imported item: {item['name']} ({item_id})")

    print("Import finished successfully!")

if __name__ == '__main__':
    import_clothes()
