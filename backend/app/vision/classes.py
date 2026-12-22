"""What the detector looks for. Other classes of the pretrained models are discarded."""

# Class name -> (COCO class index, group). Tracks never change from one group to another.
CLASSES: dict[str, tuple[int, str]] = {
    "person": (0, "person"),
    "bicycle": (1, "vehicle"),
    "car": (2, "vehicle"),
    "motorcycle": (3, "vehicle"),
    "bus": (5, "vehicle"),
    "truck": (7, "vehicle"),
    "backpack": (24, "bag"),
    "handbag": (26, "bag"),
    "suitcase": (28, "bag"),
}
GROUP_OF = {name: group for name, (_, group) in CLASSES.items()}
NAME_OF_INDEX = {index: name for name, (index, _) in CLASSES.items()}
