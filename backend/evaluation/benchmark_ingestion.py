import csv
import hashlib
import os
import time
import statistics
from pathlib import Path
from getpass import getpass

import pymupdf
import requests


BASE_URL = "http://127.0.0.1:8000/api"

BASE_DIR = Path(__file__).resolve().parent
DATASET_DIR = BASE_DIR / "dataset"
RESULTS_DIR = BASE_DIR / "results"

RESULTS_DIR.mkdir(exist_ok=True)


def login():
    email = input("Email: ")
    password = getpass("Password: ")

    response = requests.post(
        f"{BASE_URL}/auth/login/",
        json={
            "email": email,
            "password": password
        },
        timeout=30
    )

    response.raise_for_status()

    return response.json()["access"]


def benchmark():
    token = login()

    headers = {
        "Authorization": f"Bearer {token}"
    }

    results = []
    seen_hashes = set()

    pdf_files = [DATASET_DIR / "tender.pdf"]
    for pdf in pdf_files:

        file_hash = hashlib.sha256(
            pdf.read_bytes()
        ).hexdigest()

        if file_hash in seen_hashes:
            print(f"Skipping duplicate: {pdf.name}")
            continue

        seen_hashes.add(file_hash)

        with pymupdf.open(pdf) as document:
            page_count = len(document)

        file_size_kb = pdf.stat().st_size / 1024

        print(f"\nProcessing: {pdf.name}")
        print(f"Pages: {page_count}")

        start = time.perf_counter()

        status_code = None
        tender_id = None
        error = ""

        try:
            with pdf.open("rb") as file:
                response = requests.post(
                    f"{BASE_URL}/tenders/",
                    headers=headers,
                    data={
                        "title": f"Benchmark - {pdf.stem}",
                        "description": "Evaluation run"
                    },
                    files={
                        "document": (
                            pdf.name,
                            file,
                            "application/pdf"
                        )
                    },
                    timeout=600
                )

            status_code = response.status_code
            success = status_code == 201

            if success:
                tender_id = response.json().get("id")
            else:
                error = response.text[:500]

        except requests.RequestException as exc:
            success = False
            error = str(exc)

        elapsed = time.perf_counter() - start

        result = {
            "document": pdf.name,
            "pages": page_count,
            "file_size_kb": round(file_size_kb, 2),
            "processing_time_seconds": round(elapsed, 3),
            "seconds_per_page": round(
                elapsed / page_count, 3
            ) if success and page_count else None,
            "status_code": status_code,
            "success": success,
            "tender_id": tender_id,
            "error": error
        }

        results.append(result)

        print(f"Time: {elapsed:.2f} seconds")
        print(f"Success: {success}")

        if error:
            print(f"Error: {error}")

    if not results:
        print("No PDF files found.")
        return

    output_file = RESULTS_DIR / "ingestion_results.csv"

    with output_file.open(
        "w", newline="", encoding="utf-8"
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=results[0].keys()
        )

        writer.writeheader()
        writer.writerows(results)

    successful = [
        r for r in results if r["success"]
    ]

    total_pages = sum(
        r["pages"] for r in successful
    )

    times = [
        r["processing_time_seconds"]
        for r in successful
    ]

    print("\n" + "=" * 50)
    print("TENDERLENS INGESTION BENCHMARK")
    print("=" * 50)

    print(f"Documents tested: {len(results)}")
    print(f"Successful: {len(successful)}")
    print(f"Failed: {len(results) - len(successful)}")
    print(f"Total pages processed: {total_pages}")

    print(
        f"Success rate: "
        f"{len(successful) / len(results) * 100:.2f}%"
    )

    if times:
        print(f"Average time: {statistics.mean(times):.2f}s")
        print(f"Median time: {statistics.median(times):.2f}s")
        print(f"Minimum time: {min(times):.2f}s")
        print(f"Maximum time: {max(times):.2f}s")

        if sum(times) > 0:
            print(
                f"Throughput: "
                f"{total_pages / sum(times) * 60:.2f}"
                f" pages/minute"
            )

    print(f"\nResults saved to: {output_file}")


if __name__ == "__main__":
    benchmark()