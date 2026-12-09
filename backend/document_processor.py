import re
import logging
import time

import pymupdf

from ocr_service import (
    extract_text_from_image,
    OCRExtractionError
)


logger = logging.getLogger(__name__)


class DocumentExtractionError(RuntimeError):
    pass


def clean_text(text):

    if not text:
        return ""

    text = text.strip()

    text = re.sub(r"[ \t]+", " ", text)

    text = re.sub(r"\n\s*\n+", "\n\n", text)

    return text


def extract_and_clean_pdf(pdf_path):

    start_time = time.perf_counter()

    pages = []

    native_pages = 0
    ocr_pages = 0

    failed_pages = []

    with pymupdf.open(pdf_path) as document:

        total_pages = len(document)

        if total_pages == 0:
            raise DocumentExtractionError(
                "PDF contains no pages"
            )

        logger.info(
            "Processing PDF with %s pages",
            total_pages
        )

        for page_number, page in enumerate(
            document,
            start=1
        ):

            page_start = time.perf_counter()

            raw_text = page.get_text()

            cleaned_text = clean_text(raw_text)

            extraction_method = "native"

            # =========================================
            # 1. NATIVE TEXT EXTRACTION
            # =========================================

            if cleaned_text:

                native_pages += 1

            # =========================================
            # 2. OCR FALLBACK
            # =========================================

            else:

                extraction_method = "ocr"

                logger.info(
                    "Page %s: Starting OCR fallback",
                    page_number
                )

                try:

                    pix = page.get_pixmap(
                    dpi=300,
                    alpha=False
                    )

                    image_bytes = pix.tobytes("png")

                    ocr_text = extract_text_from_image(
                        image_bytes
                    )

                    cleaned_text = clean_text(
                        ocr_text
                    )

                    if not cleaned_text:
                        raise OCRExtractionError(
                            "OCR produced empty text"
                        )

                    ocr_pages += 1

                except OCRExtractionError as exc:

                    failed_pages.append(page_number)

                    logger.error(
                        "Page %s extraction failed: %s",
                        page_number,
                        exc
                    )

                    # Stop immediately rather than spend
                    # more API quota on an incomplete document.
                    break

            # =========================================
            # 3. BUILD PAGE DATA
            # =========================================

            page_data = {
                "document_id": pdf_path,
                "page": page_number,
                "text": cleaned_text
            }

            pages.append(page_data)

            page_time = (
                time.perf_counter() - page_start
            )

            logger.info(
                "Page %s: method=%s, characters=%s, time=%.2fs",
                page_number,
                extraction_method,
                len(cleaned_text),
                page_time
            )

    # =========================================
    # 4. VALIDATE DOCUMENT COMPLETENESS
    # =========================================

    successful_pages = len(pages)

    coverage = (
        successful_pages / total_pages
    ) * 100

    total_time = time.perf_counter() - start_time

    logger.info(
        "Extraction summary: total=%s, native=%s, "
        "ocr=%s, failed=%s, coverage=%.2f%%, time=%.2fs",
        total_pages,
        native_pages,
        ocr_pages,
        failed_pages,
        coverage,
        total_time
    )

    if successful_pages != total_pages:

        raise DocumentExtractionError(
            f"Incomplete document extraction. "
            f"Failed pages: {failed_pages}. "
            f"Coverage: {coverage:.2f}%"
        )

    return pages