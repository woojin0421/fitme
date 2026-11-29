"""Non-destructive catalog preprocessing. Requires Pillow only; no AI/API calls."""
import argparse
import csv
import hashlib
import json
from collections import Counter, deque
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parents[2]
EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
CATEGORIES = {'top', 'bottom', 'outer'}


def components(mask):
    """Connected components on a small alpha mask, without extra dependencies."""
    width, height = mask.size
    pixels = mask.tobytes()
    seen = bytearray(len(pixels))
    result = []
    for start, value in enumerate(pixels):
        if not value or seen[start]:
            continue
        seen[start] = 1
        pending = deque([start])
        points = []
        while pending:
            point = pending.popleft()
            points.append(point)
            x, y = point % width, point // width
            for neighbor in (point - 1 if x else -1,
                             point + 1 if x + 1 < width else -1,
                             point - width if y else -1,
                             point + width if y + 1 < height else -1):
                if neighbor >= 0 and pixels[neighbor] and not seen[neighbor]:
                    seen[neighbor] = 1
                    pending.append(neighbor)
        result.append(points)
    return sorted(result, key=len, reverse=True)


def normalize(image, size=512):
    """Remove only tiny disconnected alpha islands, then fit with padding."""
    rgba = ImageOps.exif_transpose(image).convert('RGBA')
    alpha = rgba.getchannel('A')
    transparent = alpha.getextrema()[0] < 255
    flags = []
    removed_fraction = 0.0
    original_bbox = alpha.point(lambda v: 255 if v > 16 else 0).getbbox()
    if original_bbox is None:
        raise ValueError('empty_alpha')
    if transparent:
        small = alpha.copy()
        small.thumbnail((192, 192))
        binary = small.point(lambda v: 255 if v > 16 else 0)
        islands = components(binary)
        if not islands:
            raise ValueError('empty_alpha')
        cutoff = max(4, len(islands[0]) * 0.005)
        retained = [part for part in islands if len(part) >= cutoff]
        removed = sum(len(part) for part in islands if len(part) < cutoff)
        removed_fraction = removed / sum(map(len, islands))
        if removed:
            kept = Image.new('L', small.size)
            values = bytearray(small.width * small.height)
            for part in retained:
                for point in part:
                    values[point] = 255
            kept.frombytes(bytes(values))
            # Dilate to protect original anti-aliased boundaries and thin details.
            kept = kept.filter(ImageFilter.MaxFilter(5)).resize(rgba.size, Image.Resampling.NEAREST)
            alpha = ImageChops.multiply(alpha, kept)
            rgba.putalpha(alpha)
            flags.append('alpha_speckles_removed')
        if len(retained) > 1:
            flags.append('multiple_foreground_components')
    else:
        flags.append('opaque_background_not_removed')

    bbox = alpha.point(lambda v: 255 if v > 16 else 0).getbbox()
    if bbox is None:
        raise ValueError('empty_alpha')
    left, top, right, bottom = bbox
    if left == 0 or top == 0 or right == rgba.width or bottom == rgba.height:
        flags.append('foreground_touches_edge')
    if min(right - left, bottom - top) < 160:
        flags.append('small_foreground')
    crop = rgba.crop(bbox)
    crop.thumbnail((round(size * .9), round(size * .9)), Image.Resampling.LANCZOS)
    canvas = Image.new('RGB', (size, size), (245, 245, 245))
    canvas.paste(crop, ((size - crop.width) // 2, (size - crop.height) // 2), crop)
    return canvas, flags, {
        'crop_box': list(bbox), 'original_alpha_box': list(original_bbox),
        'removed_alpha_fraction_approx': round(removed_fraction, 6),
        'has_transparency': transparent,
        'semantic_garment_mask': False,
        'color_extraction_ready': False,
    }


def dhash(image):
    gray = image.convert('L').resize((9, 8))
    pixels = list(gray.tobytes())
    value = 0
    for y in range(8):
        for x in range(8):
            value = (value << 1) | (pixels[y * 9 + x] > pixels[y * 9 + x + 1])
    return value


def preview_sheet(rows, output, page):
    sheet = Image.new('RGB', (1000, 235 * len(rows)), 'white')
    draw = ImageDraw.Draw(sheet)
    for index, row in enumerate(rows):
        y = index * 235
        with Image.open(row['source_path']) as source:
            original = ImageOps.exif_transpose(source).convert('RGBA')
            original.thumbnail((205, 200))
            sheet.paste(original, (10, y + 25), original)
        with Image.open(row['processed_path']) as processed:
            processed.thumbnail((205, 200))
            sheet.paste(processed, (235, y + 25))
        draw.text((10, y + 4), 'ORIGINAL', fill='black')
        draw.text((235, y + 4), 'PROCESSED', fill='black')
        draw.text((465, y + 15), f"{row['category']} / {row['source_name']}", fill='black')
        for line, reason in enumerate(row['review_reasons']):
            draw.text((465, y + 42 + line * 18), reason, fill='#9a3412')
    sheet.save(output / f'comparison_{page:03d}.jpg', quality=85)


def run(source, output, limit=0, size=512):
    source, output = source.resolve(), output.resolve()
    if not source.is_dir():
        raise ValueError('Source directory does not exist')
    if output == source or source in output.parents or output in source.parents:
        raise ValueError('Source and output must be separate, non-nested directories')
    if output.exists() and any(output.iterdir()):
        raise ValueError('Output must be empty. Choose a new output directory to preserve prior runs.')
    output.mkdir(parents=True, exist_ok=True)
    # Interleave categories so a sample includes all available classes.
    groups = {}
    for path in sorted(source.rglob('*')):
        if path.suffix.lower() in EXTENSIONS:
            groups.setdefault(path.parent.name, deque()).append(path)
    paths = []
    while any(groups.values()):
        for group in groups.values():
            if group:
                paths.append(group.popleft())
    total_images = len(paths)
    if limit:
        paths = paths[:limit]
    records, hashes, near_hashes = [], {}, []
    for path in paths:
        record = {'source_name': path.name, 'source_path': str(path),
                  'category': path.parent.name, 'status': 'ready', 'review_reasons': []}
        try:
            metadata_path = path.with_suffix('.json')
            metadata = json.loads(metadata_path.read_text(encoding='utf-8-sig')) if metadata_path.exists() else {}
            record['metadata'] = metadata
            record['goods_no'] = metadata.get('goods_no')
            if not metadata:
                record['review_reasons'].append('missing_metadata')
            if metadata.get('category', path.parent.name) != path.parent.name:
                record['review_reasons'].append('category_mismatch')
            if path.parent.name not in CATEGORIES:
                record['review_reasons'].append('unknown_category')
            with Image.open(path) as image:
                image.load()
                record['original_size'] = list(image.size)
                # Exact decoded-pixel duplicates, independent of compression metadata.
                rgba = ImageOps.exif_transpose(image).convert('RGBA')
                digest = hashlib.sha256(str(rgba.size).encode() + rgba.tobytes()).hexdigest()
                record['pixel_sha256'] = digest
                normalized, flags, info = normalize(image, size)
            record.update(info)
            record['review_reasons'].extend(flags)
            if digest in hashes:
                record['status'] = 'excluded_duplicate'
                record['duplicate_of'] = hashes[digest]
                record['review_reasons'].append('exact_duplicate')
            else:
                hashes[digest] = str(path)
            perceptual = dhash(normalized)
            record['dhash'] = f'{perceptual:016x}'
            similar = [other for previous, other in near_hashes if (previous ^ perceptual).bit_count() <= 4]
            if similar and record['status'] != 'excluded_duplicate':
                record['review_reasons'].append('possible_visual_duplicate')
                record['similar_to'] = similar
            near_hashes.append((perceptual, str(path)))
            destination = output / 'images' / path.relative_to(source).with_suffix('.jpg')
            destination.parent.mkdir(parents=True, exist_ok=True)
            normalized.save(destination, quality=95)
            record['processed_path'] = str(destination)
            if record['review_reasons'] and record['status'] == 'ready':
                record['status'] = 'review'
            record['approved_for_training'] = record['status'] == 'ready'
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            record.update(status='excluded_invalid', approved_for_training=False,
                          error=f'{type(error).__name__}: {error}')
        records.append(record)
    with (output / 'manifest.jsonl').open('w', encoding='utf-8') as stream:
        for record in records:
            stream.write(json.dumps(record, ensure_ascii=False) + '\n')
    with (output / 'review.csv').open('w', newline='', encoding='utf-8-sig') as stream:
        fields = ['source_name', 'goods_no', 'category', 'status', 'approved_for_training',
                  'review_reasons', 'source_path', 'processed_path']
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        for record in records:
            writer.writerow({**record, 'review_reasons': ';'.join(record['review_reasons'])})
    sheets = output / 'previews'
    sheets.mkdir(exist_ok=True)
    valid = [r for r in records if r.get('processed_path')]
    for offset in range(0, len(valid), 4):
        preview_sheet(valid[offset:offset + 4], sheets, offset // 4 + 1)
    summary = {
        'source': str(source), 'output': str(output), 'total_source_images': total_images,
        'processed_count': len(records), 'sample_only': bool(limit and limit < total_images),
        'categories': dict(Counter(r['category'] for r in records)),
        'statuses': dict(Counter(r['status'] for r in records)),
        'review_reasons': dict(Counter(reason for r in records for reason in r['review_reasons'])),
        'orphan_metadata': [str(p) for p in source.rglob('*.json')
                            if not any(p.with_suffix(ext).exists() for ext in EXTENSIONS)],
        'notes': ['Original files unchanged.', 'No semantic clothing segmentation performed.',
                  'Review flags are heuristics, not proof of image errors.',
                  'Review status does not automatically discard an image.',
                  'No train/test split or augmentation performed.'],
    }
    (output / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT / 'musinsa_dataset')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--limit', type=int, default=0, help='0 = all images; balanced category order')
    parser.add_argument('--size', type=int, default=512)
    args = parser.parse_args()
    if args.limit < 0 or args.size < 64:
        parser.error('limit must be nonnegative and size >= 64')
    run(args.source, args.output, args.limit, args.size)
