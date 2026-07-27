from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Tuple

try:
    import cv2
except ModuleNotFoundError:
    cv2 = None

try:
    import numpy as np
except ModuleNotFoundError:
    np = None

try:
    from PIL import Image
except ModuleNotFoundError:
    Image = None


class PreprocessingStrategy(str, Enum):
    STANDARD = "standard"
    AGGRESSIVE = "aggressive"
    MINIMAL = "minimal"


@dataclass
class PreprocessingConfig:
    target_width: int = 800
    clahe_clip_limit: float = 2.0
    clahe_tile_size: int = 8
    denoise_h: float = 10.0
    denoise_template_size: int = 7
    denoise_search_size: int = 21
    threshold_method: str = "adaptive"
    threshold_block_size: int = 11
    threshold_c: float = 2.0
    otsu_threshold: int = 127
    enable_grayscale: bool = True
    enable_resize: bool = True
    enable_contrast: bool = True
    enable_denoise: bool = True
    enable_threshold: bool = True
    strategy: PreprocessingStrategy = PreprocessingStrategy.STANDARD


AGGRESSIVE_CONFIG = PreprocessingConfig(
    target_width=1200,
    clahe_clip_limit=3.0,
    clahe_tile_size=6,
    denoise_h=15.0,
    threshold_block_size=9,
    threshold_c=3.0,
    strategy=PreprocessingStrategy.AGGRESSIVE,
)

MINIMAL_CONFIG = PreprocessingConfig(
    target_width=600,
    enable_contrast=False,
    enable_denoise=False,
    enable_threshold=False,
    strategy=PreprocessingStrategy.MINIMAL,
)


def preprocess_image(
    image_bytes: bytes,
    target_width: int = 800,
    config: Optional[PreprocessingConfig] = None,
):
    if cv2 is None or np is None:
        return np.zeros((1, 1, 3), dtype=np.uint8) if np is not None else None

    if config is None:
        config = PreprocessingConfig(target_width=target_width)

    nparr = np.frombuffer(image_bytes, np.uint8)
    image = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Failed to decode image")

    if config.enable_grayscale:
        image = convert_to_grayscale(image)

    if config.enable_resize:
        image = resize_for_arabic(image, config.target_width)

    if config.enable_contrast:
        image = enhance_contrast(image, config)

    if config.enable_denoise:
        image = denoise_image(image, config)

    if config.enable_threshold:
        image = apply_threshold(image, config)

    return image


def adaptive_preprocess(image_bytes: bytes) -> np.ndarray:
    if cv2 is None or np is None:
        return np.zeros((1, 1, 3), dtype=np.uint8) if np is not None else None

    nparr = np.frombuffer(image_bytes, np.uint8)
    image = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Failed to decode image")

    gray = convert_to_grayscale(image)
    h, w = gray.shape[:2]
    mean_brightness = np.mean(gray)

    if mean_brightness < 50:
        config = AGGRESSIVE_CONFIG
    elif mean_brightness > 200:
        config = PreprocessingConfig(
            target_width=800,
            threshold_method="otsu",
            enable_denoise=False,
        )
    elif w < 400:
        config = AGGRESSIVE_CONFIG
    elif w > 2000:
        config = PreprocessingConfig(target_width=1200)
    else:
        config = PreprocessingConfig(target_width=800)

    if config.enable_resize:
        gray = resize_for_arabic(gray, config.target_width)
    if config.enable_contrast:
        gray = enhance_contrast(gray, config)
    if config.enable_denoise:
        gray = denoise_image(gray, config)
    if config.enable_threshold:
        gray = apply_threshold(gray, config)

    return gray


def convert_to_grayscale(image):
    if cv2 is None:
        return image
    if len(image.shape) == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return image


def resize_for_arabic(image, target_width: int = 800):
    height, width = image.shape[:2]
    if width <= target_width:
        return image

    ratio = target_width / width
    new_height = int(height * ratio)
    interpolation = cv2.INTER_AREA if ratio < 1 else cv2.INTER_CUBIC
    return cv2.resize(image, (target_width, new_height), interpolation=interpolation)


def enhance_contrast(image, config: Optional[PreprocessingConfig] = None):
    clip_limit = config.clahe_clip_limit if config else 2.0
    tile_size = config.clahe_tile_size if config else 8
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(tile_size, tile_size))
    return clahe.apply(image)


def denoise_image(image, config: Optional[PreprocessingConfig] = None):
    h = config.denoise_h if config else 10.0
    template = config.denoise_template_size if config else 7
    search = config.denoise_search_size if config else 21
    return cv2.fastNlMeansDenoising(image, None, h, template, search)


def apply_threshold(image, config: Optional[PreprocessingConfig] = None):
    method = config.threshold_method if config else "adaptive"
    block_size = config.threshold_block_size if config else 11
    c_val = config.threshold_c if config else 2.0
    otsu_val = config.otsu_threshold if config else 127

    if method == "otsu":
        _, thresh = cv2.threshold(image, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    elif method == "adaptive":
        thresh = cv2.adaptiveThreshold(
            image, 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            block_size, c_val,
        )
    else:
        _, thresh = cv2.threshold(image, otsu_val, 255, cv2.THRESH_BINARY)

    return thresh


def deskew_image(image):
    edges = cv2.Canny(image, 50, 150, apertureSize=3)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 100, minLineLength=100, maxLineGap=10)

    if lines is None or len(lines) == 0:
        return image

    angles = []
    for line in lines:
        x1, y1, x2, y2 = line[0]
        if x2 != x1:
            angle = np.arctan2(y2 - y1, x2 - x1) * 180.0 / np.pi
            angles.append(angle)

    if not angles:
        return image

    median_angle = np.median(angles)

    if abs(median_angle) > 0.5:
        height, width = image.shape[:2]
        center = (width // 2, height // 2)
        rotation_matrix = cv2.getRotationMatrix2D(center, median_angle, 1.0)
        rotated = cv2.warpAffine(
            image, rotation_matrix, (width, height),
            borderMode=cv2.BORDER_CONSTANT, borderValue=255,
        )
        return rotated

    return image


def preprocess_for_display(image):
    if len(image.shape) == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2RGB)
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
