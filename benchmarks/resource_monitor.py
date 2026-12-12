import argparse
import csv
import json
import subprocess
import time

from datetime import datetime, timezone
from pathlib import Path


CONTAINERS = [
    "tenderlens-backend",
    "tenderlens-db",
    "tenderlens-frontend",
]


def parse_memory(value):
    units = {
        "B": 1 / (1024 ** 2),
        "KiB": 1 / 1024,
        "MiB": 1,
        "GiB": 1024,
        "TiB": 1024 ** 2,
    }

    value = value.strip()

    for unit in sorted(units, key=len, reverse=True):
        if value.endswith(unit):
            number = float(value[:-len(unit)])
            return number * units[unit]

    raise ValueError(f"Unknown memory format: {value}")


def collect_stats():
    result = subprocess.run(
        [
            "docker",
            "stats",
            "--no-stream",
            "--format",
            "{{json .}}",
            *CONTAINERS,
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )

    rows = []

    for line in result.stdout.splitlines():
        if not line.strip():
            continue

        stats = json.loads(line)

        memory = stats["MemUsage"].split("/")[0]

        rows.append({
            "container": stats["Name"],
            "cpu_percent": float(
                stats["CPUPerc"].replace("%", "")
            ),
            "memory_mib": round(
                parse_memory(memory), 2
            ),
            "memory_percent": float(
                stats["MemPerc"].replace("%", "")
            ),
            "pids": int(stats["PIDs"]),
        })

    return rows


def monitor(duration, interval, workload):

    output_dir = Path(__file__).parent / "results"
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%d_%H%M%S"
    )

    output_file = output_dir / (
        f"{workload}_{timestamp}.csv"
    )

    fields = [
        "timestamp",
        "elapsed_seconds",
        "workload",
        "container",
        "cpu_percent",
        "memory_mib",
        "memory_percent",
        "pids",
    ]

    peaks = {
        name: {
            "cpu_percent": 0,
            "memory_mib": 0,
        }
        for name in CONTAINERS
    }

    peak_total_memory = 0
    peak_total_cpu = 0
    samples = 0

    start = time.monotonic()

    print(f"Workload: {workload}")
    print(f"Duration: {duration} seconds")
    print(f"Target interval: {interval} seconds")
    print(f"Output: {output_file}")
    print("Press Ctrl+C to stop monitoring.\n")

    with output_file.open(
        "w",
        newline="",
        encoding="utf-8",
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fields,
        )

        writer.writeheader()

        try:
            while time.monotonic() - start < duration:

                sample_start = time.monotonic()
                stats = collect_stats()

                elapsed = round(
                    time.monotonic() - start,
                    2,
                )

                total_memory = 0
                total_cpu = 0

                for row in stats:

                    name = row["container"]
                    memory = row["memory_mib"]
                    cpu = row["cpu_percent"]

                    total_memory += memory
                    total_cpu += cpu

                    peaks[name]["memory_mib"] = max(
                        peaks[name]["memory_mib"],
                        memory,
                    )

                    peaks[name]["cpu_percent"] = max(
                        peaks[name]["cpu_percent"],
                        cpu,
                    )

                    writer.writerow({
                        "timestamp": datetime.now(
                            timezone.utc
                        ).isoformat(),
                        "elapsed_seconds": elapsed,
                        "workload": workload,
                        **row,
                    })

                file.flush()

                peak_total_memory = max(
                    peak_total_memory,
                    total_memory,
                )

                peak_total_cpu = max(
                    peak_total_cpu,
                    total_cpu,
                )

                samples += 1

                print(
                    f"[{elapsed:6.1f}s] "
                    f"CPU: {total_cpu:7.2f}% | "
                    f"RAM: {total_memory:8.2f} MiB"
                )

                collection_time = (
                    time.monotonic() - sample_start
                )

                time.sleep(
                    max(0, interval - collection_time)
                )

        except KeyboardInterrupt:
            print("\nMonitoring stopped.")

    print("\n" + "=" * 55)
    print("BENCHMARK SUMMARY")
    print("=" * 55)

    print(f"Workload: {workload}")
    print(f"Samples collected: {samples}")

    for name, values in peaks.items():
        print(f"\n{name}")
        print(
            f"  Peak CPU: "
            f"{values['cpu_percent']:.2f}%"
        )
        print(
            f"  Peak memory: "
            f"{values['memory_mib']:.2f} MiB"
        )

    print(
        f"\nPeak total sampled CPU: "
        f"{peak_total_cpu:.2f}%"
    )

    print(
        f"Peak total sampled memory: "
        f"{peak_total_memory:.2f} MiB"
    )

    print(f"Results saved: {output_file}")


if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--duration",
        type=int,
        default=60,
    )

    parser.add_argument(
        "--interval",
        type=float,
        default=2,
    )

    parser.add_argument(
        "--workload",
        type=str,
        default="idle",
    )

    args = parser.parse_args()

    if args.duration <= 0 or args.interval <= 0:
        parser.error(
            "Duration and interval must be positive."
        )

    monitor(
        args.duration,
        args.interval,
        args.workload,
    )