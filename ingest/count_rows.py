"""Count CSV records (not lines) from stdin. Handles quoted newlines and huge WKT fields.
Usage: gcloud storage cat gs://.../crimes.csv | python3 ingest/count_rows.py
"""
import csv
import sys


def count_records(stream) -> int:
    csv.field_size_limit(sys.maxsize)
    reader = csv.reader(stream)
    next(reader, None)  # header
    return sum(1 for _ in reader)


if __name__ == "__main__":
    print(count_records(sys.stdin))
