import io
from functools import lru_cache
from threading import Lock

from PIL import Image

from config import BASE_DIR
from tools.preprocess_dataset import normalize

load_lock = Lock()


@lru_cache(maxsize=1)
def load_model():
    import torch
    from transformers import CLIPImageProcessor, CLIPVisionModelWithProjection

    torch.set_num_threads(min(torch.get_num_threads(), 4))
    checkpoint = torch.load(BASE_DIR / 'data/style_run/style_classifier.pt',
                            map_location='cpu', weights_only=True)
    model_id = checkpoint['model']
    processor = CLIPImageProcessor.from_pretrained(model_id, local_files_only=True)
    encoder = CLIPVisionModelWithProjection.from_pretrained(model_id, local_files_only=True).eval()
    head = torch.nn.Linear(checkpoint['state_dict']['weight'].shape[1], len(checkpoint['labels']))
    head.load_state_dict(checkpoint['state_dict'])
    return processor, encoder, head.eval(), checkpoint['labels']


def predict_styles(data: bytes) -> dict:
    import torch

    with load_lock:
        processor, encoder, head, labels = load_model()
    with Image.open(io.BytesIO(data)) as image:
        normalized, _, _ = normalize(image)
    with torch.inference_mode():
        inputs = processor(images=normalized, return_tensors='pt')
        features = torch.nn.functional.normalize(encoder(**inputs).image_embeds)
        scores = head(features).sigmoid()[0].tolist()
    ordered = sorted(zip(labels, scores), key=lambda pair: -pair[1])
    return {
        'predicted_styles': [label for label, score in ordered if score >= 0.5][:2],
        'style_scores': dict(ordered),
    }
