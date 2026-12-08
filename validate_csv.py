import argparse
import csv
import sys
from collections import Counter
from urllib.parse import urlparse


PRODUCT_COLUMNS = [
    "item_number",
    "title",
    "price",
    "shipping_cost",
    "condition",
    "quantity_available",
    "brand",
    "part_number",
    "other_item_specifics",
    "description",
    "product_url",
    "image_urls",
]
DEVICE_COLUMNS = [
    "item_number",
    "brand",
    "device_number",
    "model",
    "type",
]
MOJIBAKE_MARKERS = ("Ã", "Â", "�", "â€")
MAX_ISSUES_PER_LEVEL = 25
csv.field_size_limit(10_000_000)


class Report:
    def __init__(self):
        self.errors = 0
        self.warnings = 0
        self.details = []

    def add(self, level, message):
        if level == "ERROR":
            self.errors += 1
        else:
            self.warnings += 1
        if sum(1 for item_level, _ in self.details if item_level == level) < MAX_ISSUES_PER_LEVEL:
            self.details.append((level, message))

    def show(self):
        for level, message in self.details:
            print("{}: {}".format(level, message))
        for level, total in (("ERROR", self.errors), ("WARNING", self.warnings)):
            shown = sum(1 for item_level, _ in self.details if item_level == level)
            if total > shown:
                print("{}: {} additional issue(s) omitted".format(level, total - shown))
        print("Issues: {} error(s), {} warning(s)".format(self.errors, self.warnings))


def read_csv(path, expected_columns, label, report):
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            headers = reader.fieldnames or []
            if len(headers) != len(set(headers)):
                report.add("ERROR", "{} has duplicate column names".format(label))
            if headers != expected_columns:
                report.add(
                    "ERROR",
                    "{} columns do not match the expected schema. Found: {}".format(
                        label, ", ".join(headers)
                    ),
                )
            rows = []
            for line_number, row in enumerate(reader, start=2):
                if None in row:
                    report.add(
                        "ERROR",
                        "{} row {} has more values than the header".format(label, line_number),
                    )
                if any(value is None for value in row.values()):
                    report.add(
                        "ERROR",
                        "{} row {} has fewer values than the header".format(label, line_number),
                    )
                rows.append((line_number, row))
            return rows, headers
    except (OSError, UnicodeError, csv.Error) as exc:
        report.add("ERROR", "Could not read {} ({}): {}".format(label, path, exc))
        return [], []


def has_web_url(value):
    try:
        parsed = urlparse(value.strip())
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except ValueError:
        return False


def check_text_encoding(row):
    return [
        column
        for column, value in row.items()
        if isinstance(value, str) and any(marker in value for marker in MOJIBAKE_MARKERS)
    ]


def validate_products(rows, expected_count, report):
    product_ids = set()
    empty_fields = Counter()
    suspicious_encoding = Counter()
    for line_number, row in rows:
        item_number = (row.get("item_number") or "").strip()
        if not item_number:
            report.add("ERROR", "products row {} has no item_number".format(line_number))
        elif item_number in product_ids:
            report.add(
                "ERROR",
                "products row {} repeats item_number '{}'".format(line_number, item_number),
            )
        else:
            product_ids.add(item_number)

        for column in ("title", "product_url"):
            if not (row.get(column) or "").strip():
                report.add(
                    "ERROR",
                    "products row {} has an empty '{}'".format(line_number, column),
                )
        for column in ("price", "shipping_cost", "image_urls"):
            if not (row.get(column) or "").strip():
                empty_fields[column] += 1

        product_url = row.get("product_url") or ""
        if product_url.strip() and not has_web_url(product_url):
            report.add(
                "ERROR",
                "products row {} has an invalid product_url".format(line_number),
            )

        image_urls = (row.get("image_urls") or "").strip()
        if image_urls:
            for image_url in image_urls.split("|"):
                if not has_web_url(image_url):
                    report.add(
                        "ERROR",
                        "products row {} contains an invalid image URL".format(line_number),
                    )
                    break
        suspicious_encoding.update(check_text_encoding(row))

    for column, count in empty_fields.items():
        report.add("WARNING", "products: {} row(s) have an empty '{}'".format(count, column))
    for column, count in suspicious_encoding.items():
        report.add(
            "WARNING",
            "products: {} cell(s) in '{}' may contain encoding corruption".format(
                count, column
            ),
        )
    if not rows:
        report.add("ERROR", "products CSV contains no product rows")
    if expected_count is not None and len(rows) != expected_count:
        report.add(
            "ERROR",
            "products row count is {}, expected {}".format(len(rows), expected_count),
        )
    return product_ids


def validate_devices(rows, product_ids, report):
    seen = set()
    products_with_devices = set()
    empty_fields = Counter()
    suspicious_encoding = Counter()

    for line_number, row in rows:
        item_number = (row.get("item_number") or "").strip()
        required = ("item_number", "brand", "device_number")
        for column in required:
            if not (row.get(column) or "").strip():
                report.add(
                    "ERROR",
                    "compatible_devices row {} has an empty '{}'".format(line_number, column),
                )

        if item_number and item_number not in product_ids:
            report.add(
                "ERROR",
                "compatible_devices row {} references unknown item_number '{}'".format(
                    line_number, item_number
                ),
            )
        elif item_number:
            products_with_devices.add(item_number)

        key = tuple((row.get(column) or "").strip() for column in DEVICE_COLUMNS)
        if key in seen:
            report.add(
                "ERROR",
                "compatible_devices row {} duplicates device record {}".format(
                    line_number, key
                ),
            )
        seen.add(key)

        for column in ("model", "type"):
            if not (row.get(column) or "").strip():
                empty_fields[column] += 1
        suspicious_encoding.update(check_text_encoding(row))

    for column, count in empty_fields.items():
        report.add(
            "WARNING",
            "compatible_devices: {} row(s) have an empty '{}'".format(count, column),
        )
    for column, count in suspicious_encoding.items():
        report.add(
            "WARNING",
            "compatible_devices: {} cell(s) in '{}' may contain encoding corruption".format(
                count, column
            ),
        )
    if not rows:
        report.add("WARNING", "compatible_devices CSV contains no device rows")
    return products_with_devices


def main():
    parser = argparse.ArgumentParser(
        description="Validate product and compatible-device CSV exports."
    )
    parser.add_argument("--products", default="products.csv", help="Product CSV path")
    parser.add_argument(
        "--devices", default="compatible_devices.csv", help="Compatible-devices CSV path"
    )
    parser.add_argument(
        "--expected-products",
        type=int,
        help="Authoritative expected product-row count (for completeness checking)",
    )
    parser.add_argument(
        "--expected-devices",
        type=int,
        help="Authoritative expected compatible-device-row count",
    )
    args = parser.parse_args()

    if args.expected_products is not None and args.expected_products < 0:
        parser.error("--expected-products must be zero or greater")
    if args.expected_devices is not None and args.expected_devices < 0:
        parser.error("--expected-devices must be zero or greater")

    report = Report()
    products, _ = read_csv(args.products, PRODUCT_COLUMNS, "products", report)
    devices, _ = read_csv(args.devices, DEVICE_COLUMNS, "compatible_devices", report)
    product_ids = validate_products(products, args.expected_products, report)
    products_with_devices = validate_devices(devices, product_ids, report)

    if products and devices:
        without_devices = product_ids - products_with_devices
        if without_devices:
            report.add(
                "WARNING",
                "{} product(s) have no compatible-device rows".format(len(without_devices)),
            )
    if args.expected_devices is not None and len(devices) != args.expected_devices:
        report.add(
            "ERROR",
            "compatible_devices row count is {}, expected {}".format(
                len(devices), args.expected_devices
            ),
        )

    print("Products: {} row(s), {} unique non-empty item_number(s)".format(
        len(products), len(product_ids)
    ))
    print("Compatible devices: {} row(s)".format(len(devices)))
    report.show()
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
