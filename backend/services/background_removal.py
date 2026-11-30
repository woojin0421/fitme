import io
import logging
import os
from PIL import Image, ImageOps, ImageFilter

logger = logging.getLogger(__name__)

def remove_background_simple(image_bytes: bytes) -> tuple[bytes, str]:
    """
    Remove background and place garment cleanly centered on pure white (#FFFFFF),
    matching the catalog look (like Musinsa / New Balance card).
    Uses a bounded Pillow mask by default. Enable rembg on servers with spare CPU.
    """
    img = None
    if os.getenv('FITME_USE_REMBG') == '1':
        try:
            from rembg import remove
            output = remove(image_bytes)
            img = Image.open(io.BytesIO(output)).convert('RGBA')
        except (Exception, SystemExit) as e:
            logger.info('rembg failed (%s), using Pillow mask', type(e).__name__)
    if img is None:
        orig = Image.open(io.BytesIO(image_bytes))
        orig.thumbnail((800, 800), Image.Resampling.LANCZOS)
        orig = ImageOps.exif_transpose(orig).convert('RGBA')
        
        # Estimate corners for background color
        w, h = orig.size
        corners = [
            orig.getpixel((0, 0)),
            orig.getpixel((w - 1, 0)),
            orig.getpixel((0, h - 1)),
            orig.getpixel((w - 1, h - 1))
        ]
        # Average corner RGB
        bg_r = sum(c[0] for c in corners) // 4
        bg_g = sum(c[1] for c in corners) // 4
        bg_b = sum(c[2] for c in corners) // 4
        
        # Color difference mask
        diff_data = []
        for r, g, b, a in orig.getdata():
            diff = abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b)
            # Soft transition for edge blending
            if diff < 35:
                diff_data.append(0)
            elif diff < 65:
                diff_data.append(int(255 * (diff - 35) / 30))
            else:
                diff_data.append(255)
                
        mask = Image.new('L', (w, h))
        mask.putdata(diff_data)
        mask = mask.filter(ImageFilter.GaussianBlur(1))
        if mask.getbbox():
            orig.putalpha(mask)
        img = orig

    # Composite onto solid white studio background
    bbox = img.getchannel('A').getbbox()
    if bbox:
        # Crop tight around garment
        img = img.crop(bbox)
        
    # Scale to square canvas with 12% padding for catalog look
    target_size = (800, 800)
    bg = Image.new('RGBA', target_size, (255, 255, 255, 255))
    
    # Resize preserving aspect ratio
    max_dim = 680
    w, h = img.size
    ratio = min(max_dim / w, max_dim / h)
    new_w, new_h = max(1, int(w * ratio)), max(1, int(h * ratio))
    img_resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    
    # Paste centered
    offset_x = (target_size[0] - new_w) // 2
    offset_y = (target_size[1] - new_h) // 2
    bg.paste(img_resized, (offset_x, offset_y), img_resized)
    
    out_buffer = io.BytesIO()
    bg.convert('RGB').save(out_buffer, format='JPEG', quality=92)
    return out_buffer.getvalue(), 'image/jpeg'
