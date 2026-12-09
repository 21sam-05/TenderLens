import logging
import time

from io import BytesIO

import pytesseract

from PIL import Image


logger = logging.getLogger(__name__)


class OCRExtractionError(RuntimeError):
    pass


def extract_text_from_image(image_bytes):

    if not image_bytes:
        raise OCRExtractionError(
            "Empty image supplied to OCR service"
        )

    start_time = time.perf_counter()

    try:

        with Image.open(BytesIO(image_bytes)) as image:

            image = image.convert("RGB")

            text = pytesseract.image_to_string(
                image,
                lang="eng",
                config="--oem 3 --psm 3",
                timeout=60
            )

        if not text or not text.strip():

            raise OCRExtractionError(
                "Tesseract returned empty text"
            )

        elapsed = time.perf_counter() - start_time

        logger.info(
            "Tesseract OCR successful: "
            "%s characters in %.2f seconds",
            len(text),
            elapsed
        )

        return text.strip()

    except OCRExtractionError:
        raise

    except Exception as exc:

        logger.exception(
            "Tesseract OCR failed"
        )

        raise OCRExtractionError(
            f"OCR extraction failed: {exc}"
        ) from exc