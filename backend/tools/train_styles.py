"""Train a multilabel linear classifier on frozen CLIP image embeddings."""
import argparse
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="openai/clip-vit-base-patch32")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--check-data", action="store_true")
    args = parser.parse_args()
    annotations = json.loads((ROOT / "backend/data/style_annotations.json").read_text(encoding="utf-8"))
    labels = list(annotations["styles"])
    image_root = ROOT / "dataset_preprocessed/images"
    images = {int(path.stem.rsplit("_", 1)[1]): path for path in image_root.rglob("*.jpg")}
    items = [item for item in annotations["items"] if item["label_status"] == "annotated"]
    missing = [item["goods_no"] for item in items if item["goods_no"] not in images]
    if missing:
        raise ValueError(f"Missing processed images: {missing}")
    random.Random(42).shuffle(items)
    split = round(len(items) * 0.75)
    print(f"Train: {split}, holdout: {len(items) - split}, labels: {len(labels)}", flush=True)
    if args.check_data:
        return

    import torch
    from PIL import Image
    from transformers import CLIPImageProcessor, CLIPVisionModelWithProjection

    torch.manual_seed(42)
    torch.set_num_threads(4)
    processor = CLIPImageProcessor.from_pretrained(args.model, local_files_only=True)
    encoder = CLIPVisionModelWithProjection.from_pretrained(args.model, local_files_only=True).eval()
    features = []
    with torch.inference_mode():
        for item in items:
            with Image.open(images[item["goods_no"]]) as image:
                inputs = processor(images=image.convert("RGB"), return_tensors="pt")
                features.append(encoder(**inputs).image_embeds[0])
    x = torch.nn.functional.normalize(torch.stack(features))
    y = torch.tensor([[float(label in item["style_labels"]) for label in labels] for item in items])
    positives = y[:split].sum(0)
    if (positives == 0).any():
        raise ValueError("Every label needs a positive training example.")
    classifier = torch.nn.Linear(x.shape[1], len(labels))
    optimizer = torch.optim.AdamW(classifier.parameters(), lr=0.01)
    for _ in range(200):
        optimizer.zero_grad()
        loss = torch.nn.functional.binary_cross_entropy_with_logits(
            classifier(x[:split]), y[:split], pos_weight=(split - positives) / positives
        )
        loss.backward()
        optimizer.step()
    with torch.no_grad():
        expected = y[split:].bool()
        predicted = classifier(x[split:]).sigmoid() >= 0.5
        tp = (expected & predicted).sum(0)
        denominator = expected.sum(0) + predicted.sum(0)
        f1 = 2 * tp / denominator.clamp(min=1)
        supported = expected.sum(0) > 0
    report = {
        "train_ids": [item["goods_no"] for item in items[:split]],
        "holdout_ids": [item["goods_no"] for item in items[split:]],
        "holdout_support": dict(zip(labels, expected.sum(0).tolist())),
        "macro_f1_supported_labels": float(f1[supported].mean()),
        "final_training_loss": float(loss.detach()),
    }
    args.output.mkdir(parents=True, exist_ok=False)
    torch.save({"model": args.model, "labels": labels, "state_dict": classifier.state_dict()},
               args.output / "style_classifier.pt")
    (args.output / "metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
