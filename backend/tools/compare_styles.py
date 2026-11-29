import csv
import json
from pathlib import Path

import torch
from PIL import Image
from transformers import CLIPModel, CLIPProcessor

root = Path(__file__).resolve().parents[2]
run = root / "backend/data/style_run"
metrics = json.loads((run / "metrics.json").read_text())
annotations = json.loads((root / "backend/data/style_annotations.json").read_text(encoding="utf-8"))
truth = {row["goods_no"]: row["style_labels"] for row in annotations["items"]}
paths = {int(p.stem.rsplit("_", 1)[1]): p for p in (root / "dataset_preprocessed/images").rglob("*.jpg")}
torch.set_num_threads(4)
checkpoint = torch.load(run / "style_classifier.pt", map_location="cpu", weights_only=True)
labels = checkpoint["labels"]
prompts = dict(zip(
    ["casual", "street", "minimal", "dandy", "amekaji", "sporty", "gorpcore"],
    ["casual everyday", "streetwear", "minimalist", "smart casual tailored",
     "American vintage workwear", "sporty athletic", "outdoor technical gorpcore"],
))
processor = CLIPProcessor.from_pretrained(checkpoint["model"], local_files_only=True)
model = CLIPModel.from_pretrained(checkpoint["model"], local_files_only=True).eval()
head = torch.nn.Linear(checkpoint["state_dict"]["weight"].shape[1], len(labels))
head.load_state_dict(checkpoint["state_dict"])
ids = metrics["holdout_ids"]
rows = []
with torch.inference_mode():
    for goods_no in ids:
        with Image.open(paths[goods_no]) as image:
            inputs = processor(
                images=image.convert("RGB"),
                text=[f"a product photo of a {prompts[label]} style garment" for label in labels],
                padding=True, return_tensors="pt",
            )
        output = model(**inputs)
        trained = head(output.image_embeds).sigmoid()
        zero = (output.image_embeds @ output.text_embeds.T)[0]
        rows.append((goods_no, truth[goods_no], trained[0].tolist(), zero.tolist()))

def f1(expected, predicted):
    scores = {}
    for label in labels:
        support = sum(label in row for row in expected)
        count = sum(label in row for row in predicted)
        tp = sum(label in a and label in b for a, b in zip(expected, predicted))
        if support:
            scores[label] = 2 * tp / (support + count)
    return {"macro_f1": sum(scores.values()) / len(scores), "per_style_f1": scores}

def top_two(scores):
    return [labels[i] for i in sorted(range(len(labels)), key=scores.__getitem__, reverse=True)[:2]]

expected = [row[1] for row in rows]
trained_threshold = [[label for label, score in zip(labels, row[2]) if score >= .5] for row in rows]
assert abs(f1(expected, trained_threshold)["macro_f1"] - metrics["macro_f1_supported_labels"]) < 1e-6
train_top = [top_two(row[2]) for row in rows]
zero_top = [top_two(row[3]) for row in rows]
with (run / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as file:
    writer = csv.writer(file)
    writer.writerow(["goods_no", "truth", "trained_0.5", "trained_top2", "zero_top2", "trained_sigmoid", "zero_cosine"])
    for (goods_no, actual, trained, zero), threshold, a, b in zip(rows, trained_threshold, train_top, zero_top):
        writer.writerow([goods_no, " ".join(actual), " ".join(threshold), " ".join(a), " ".join(b),
                         json.dumps(dict(zip(labels, trained))), json.dumps(dict(zip(labels, zero)))])
report = {"trained_threshold": f1(expected, trained_threshold), "trained_top2": f1(expected, train_top),
          "zero_shot_top2": f1(expected, zero_top), "holdout_ids": ids, "prompt_descriptors": prompts}
(run / "comparison.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps(report, indent=2))
