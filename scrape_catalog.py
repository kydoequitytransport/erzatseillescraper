import argparse
import csv
import gzip
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup, Tag


BASE_URL = "https://www.ersatzteil-lager.com"
USER_AGENT = "YarbugCatalogResearch/1.0 (polite public product-page crawler)"
MIN_DELAY_SECONDS = 1.0
csv.field_size_limit(10_000_000)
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
DEVICE_COLUMNS = ["item_number", "brand", "device_number", "model", "type"]
FAILED_COLUMNS = ["product_url", "error"]
DEVICE_TYPES = (
    "Waschtrockner",
    "Waschmaschine",
    "Trockner",
    "Geschirrspüler",
    "Spülmaschine",
    "Backofen",
    "Herd",
    "Gasherd",
    "Kühlschrank",
    "Gefrierschrank",
    "Kühl-Gefrierkombination",
    "Dunstabzugshaube",
    "Kaffeemaschine",
    "Staubsauger",
    "Mikrowelle",
    "Kochfeld",
    "Wäschetrockner",
    "Kombigerät",
    "Kombigeraet",
    "Gas - Gasherd Gasbackofen Gaskochfeld + Kombigeraet",
    "Küchenmaschine",
    "Gewerbegerät",
    "Heizgerät",
    "Heißwassergerät",
    "Kompaktküche",
    "Einbau-Set",
    "Herd-Set",
    "Kühlgerät",
    "Klimagerät",
    "Tiefkühlgerät",
    "Mikrowelle + Kombibackofen + Mikrowellenherd",
    "Handmixer",
    "Rasierer",
    "Zubehör",
    "Entsafter",
    "Staubsauger-Roboter",
    "Brotbackautomat",
    "Stabmixer",
    "Eismaschine",
    "Fritteuse",
    "Standmixer",
    "Smoothie Maker",
    "Fleischwolf",
    "Küchen-Kleingerät",
    "Dampfgarer",
    "Allesschneider",
    "Bügeleisen",
    "Kleingerät",
    "Zahnpflegegerät",
    "Weinkühlschrank",
    "Wärmeschublade",
    "Grill",
    "Wasserkocher",
    "Körperpflegegerät",
    "Armatur",
    "Kombigerät Mikrowelle Dunstabzug",
)
DEVICE_BRANDS = (
    "Arthur Martin", "Ideal Standard", "Villeroy und Boch", "Fisher & Paykel",
    "Küppersbusch", "Kuppersbusch", "De Dietrich", "Tricity Bendix",
    "Glen Dimplex", "Stiebel-Eltron", "Neckermann Lloyds", "Migros MigrosTurmix",
    "Stiebel Eltron", "STIEBEL ELTRON", "Junker&Ruh", "Junker & Ruh",
    "Roller-Grill", "Metro-France",
    "Moulinex", "MKN", "Romo", "Euronova", "Turboair",
    "AEG", "Alno", "Amica", "Ariston", "Atag", "Balay", "Bauknecht", "Beko",
    "Ambassade", "Amatis", "Amcoo", "Baron", "Belling", "Blanco", "Blomberg", "Bomann",
    "Bosch", "Braun", "Candy", "Cortina",
    "Constructa", "DeLonghi", "Duravit", "EGO", "Electrolux", "Elica",
    "EBD", "EFS", "Exquisit", "Fagor", "Faure", "Foron", "Franke",
    "Gaggenau", "Geberit", "Gorenje", "Grohe", "Grundig", "Haier", "Hansa",
    "Hansgrohe", "Hisense", "Hoover",
    "Hotpoint", "Ignis", "Indesit", "Junker", "Juno", "Kludi", "Krups",
    "IKEA",     "KitchenAid", "KOENIC", "Kärcher", "Körting", "Korting", "LG", "Liebherr", "Lloyds", "LUTH", "Malag", "Matsui",
    "Melitta", "Miele", "Midea", "Migros", "MigrosTurmix", "Mikro", "MioStar",
    "WMF",
    "Mora", "Neckermann", "Neff", "Nivona", "Nordmende", "Oranier", "Panasonic",
    "Philips", "Privileg", "Proline", "Quelle", "Rex", "Roca", "Rowenta",
    "Pitsos", "Saeco", "Samsung", "Sauter", "Severin", "Sharp", "Siemens",
    "Siltal", "Smeg",     "Stoves", "Suspa", "Tefal", "Teka", "Therma", "Turmix", "Leonard",
    "Dyson", "UNOLD", "Viking", "V-Zug", "V Zug",
    "Vestel", "Viega", "Viva", "Whirlpool", "Wpro", "Zanker", "Zanussi",
    "Zoppas", "Domoline", "Dimplex", "Unbekannt", "privileg", "ARTHUR MARTIN", "WPRO",
)
FITMENT_HEADING = re.compile(
    r"Passend\s+f[üu\ufffd]r\s+Ger[aä\ufffd]te\s*:?\s*"
    r"(?:Marke\s+Nr\s+Modell\s+Typ\s*)?",
    re.IGNORECASE,
)
PRODUCT_URL_SUFFIX = re.compile(r"(?:-|/)(\d{6,})/?$")
DEVICE_NUMBER = re.compile(r"(?<!\w)(\d{8,})(?!\w)")


def flexible_literal(value):
    replacements = {
        "ä": "[äa\ufffd]",
        "ö": "[öo\ufffd]",
        "ü": "[üu\ufffd]",
        "ß": "(?:ß|ss)",
    }
    return "".join(
        replacements.get(character.lower(), re.escape(character))
        for character in value
    )


DEVICE_TYPE_PATTERN = re.compile(
    r"(?<!\w)("
    + "|".join(flexible_literal(value) for value in sorted(DEVICE_TYPES, key=len, reverse=True))
    + r")(?!\w)",
    re.IGNORECASE,
)
FITMENT_END_MARKER = re.compile(
    r"passend\s+wie\s*/\s*originalnummer\s*/\s*ausf(?:ü|u|\ufffd)hrung",
    re.IGNORECASE,
)
DEVICE_NUMBER_VALUE_PATTERN = (
    r"(?:\d{4,}(?:[/.-]\d+)*(?:\(\d+\))?|"
    r"\d{1,3}[/.-]\d{3,}(?:[/.-]\d+)*(?:\(\d+\))?|"
    r"(?:[A-Z]{2,5}\s+)?\d{2,}(?:[/.-]\d+)*(?:\(\d+\))?|"
    r"(?=[A-Z0-9./-]{4,})(?=[A-Z0-9./-]*[A-Z])(?=[A-Z0-9./-]*\d)"
    r"[A-Z0-9][A-Z0-9./-]{3,}(?:\(\d+\))?|"
    r"\#[A-Z0-9][A-Z0-9./-]{3,}|"
    r"[A-Z]{4,8}(?:-[A-Z]{2,8}){0,2})"
)
DEVICE_ROW_START = re.compile(
    r"(?<!\w)(?P<brand>"
    + "|".join(re.escape(value) for value in sorted(set(DEVICE_BRANDS), key=len, reverse=True))
    + r")\s+(?P<number>"
    + DEVICE_NUMBER_VALUE_PATTERN
    + r")(?!\w)",
    re.IGNORECASE,
)
DEVICE_BRAND_PREFIX = re.compile(
    r"^(?:"
    + "|".join(re.escape(value) for value in sorted(set(DEVICE_BRANDS), key=len, reverse=True))
    + r")\b",
    re.IGNORECASE,
)


class CrawlStopped(Exception):
    pass


class RespectfulClient:
    def __init__(self, base_url, minimum_delay):
        self.base_url = base_url.rstrip("/")
        self.minimum_delay = minimum_delay
        self.delay = minimum_delay
        self.last_request_at = 0.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.robots = RobotFileParser()
        self.sitemaps = []

    def load_robots(self):
        robots_url = urljoin(self.base_url + "/", "robots.txt")
        try:
            response = self.session.get(
                robots_url, timeout=(10, 30), allow_redirects=False
            )
        except requests.RequestException as exc:
            raise CrawlStopped("Could not read robots.txt: {}".format(exc)) from exc

        if response.status_code in (401, 403, 429):
            raise CrawlStopped(
                "robots.txt returned HTTP {}; stopping rather than bypassing access controls".format(
                    response.status_code
                )
            )
        if 300 <= response.status_code < 400:
            raise CrawlStopped("robots.txt redirected; stopping for manual review")
        if response.status_code >= 500:
            raise CrawlStopped("robots.txt returned HTTP {}".format(response.status_code))
        if response.status_code not in (200, 404):
            raise CrawlStopped("robots.txt returned unexpected HTTP {}".format(response.status_code))
        self.last_request_at = time.monotonic()

        text = response.text if response.status_code == 200 else ""
        self.robots.set_url(robots_url)
        self.robots.parse(text.splitlines())
        for line in text.splitlines():
            key, separator, value = line.partition(":")
            if separator and key.strip().lower() == "sitemap":
                sitemap_url = value.strip()
                if sitemap_url:
                    self.sitemaps.append(sitemap_url)

        crawl_delay = self.robots.crawl_delay("*")
        if crawl_delay is not None:
            self.delay = max(self.minimum_delay, float(crawl_delay))
        print("robots.txt loaded; minimum request interval: {:.1f}s".format(self.delay))

    def can_fetch(self, url):
        return self.robots.can_fetch(USER_AGENT, url)

    def get(self, url):
        if not self.can_fetch(url):
            raise CrawlStopped("robots.txt disallows {}".format(url))

        response = None
        for attempt in range(3):
            wait = self.delay - (time.monotonic() - self.last_request_at)
            if wait > 0:
                time.sleep(wait)
            try:
                response = self.session.get(url, timeout=(10, 40), allow_redirects=False)
                self.last_request_at = time.monotonic()
                break
            except requests.RequestException as exc:
                self.last_request_at = time.monotonic()
                if attempt == 2:
                    raise CrawlStopped(
                        "Request failed after 3 attempts for {}: {}".format(url, exc)
                    ) from exc
                print(
                    "Transient request failure; retrying {}/2 after the robots.txt delay: {}".format(
                        attempt + 1, exc
                    ),
                    file=sys.stderr,
                )

        if response.status_code in (403, 429):
            raise CrawlStopped(
                "HTTP {}; stopping requests to respect the site's access limits".format(
                    response.status_code
                )
            )
        if 300 <= response.status_code < 400:
            raise CrawlStopped(
                "HTTP redirect encountered at {}; stopping rather than following an unreviewed URL".format(
                    url
                )
            )
        if response.status_code >= 500:
            raise CrawlStopped(
                "HTTP {}; stopping to avoid adding load to the site".format(response.status_code)
            )
        response.raise_for_status()
        return response


def local_name(tag):
    return tag.rsplit("}", 1)[-1].lower()


def product_url(url):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return False
    return bool(PRODUCT_URL_SUFFIX.search(unquote(parts.path)))


def sitemap_entries(client, sitemap_url, visited=None, depth=0):
    if visited is None:
        visited = set()
    if sitemap_url in visited or depth > 5:
        return []
    if urlsplit(sitemap_url).netloc.lower() != urlsplit(client.base_url).netloc.lower():
        raise CrawlStopped("Refusing to fetch an off-site sitemap: {}".format(sitemap_url))
    visited.add(sitemap_url)

    response = client.get(sitemap_url)
    content = response.content
    if content.startswith(b"\x1f\x8b"):
        content = gzip.decompress(content)
    root = ET.fromstring(content)
    root_type = local_name(root.tag)
    locations = [
        (node.text or "").strip()
        for node in root.iter()
        if local_name(node.tag) == "loc" and (node.text or "").strip()
    ]

    if root_type == "sitemapindex":
        urls = []
        for child_sitemap in locations:
            urls.extend(sitemap_entries(client, child_sitemap, visited, depth + 1))
        return urls
    return locations


def discover_product_urls(client):
    sitemap_urls = list(client.sitemaps)
    if not sitemap_urls:
        sitemap_urls = [
            urljoin(client.base_url + "/", "sitemap.xml"),
            urljoin(client.base_url + "/", "export/sitemap_0.xml.gz"),
            urljoin(client.base_url + "/", "export/sitemap_1.xml.gz"),
        ]

    allowed_host = urlsplit(client.base_url).netloc.lower()
    all_urls = []
    for sitemap_url in sitemap_urls:
        try:
            all_urls.extend(sitemap_entries(client, sitemap_url))
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                print("Sitemap not found, skipping: {}".format(sitemap_url))
                continue
            raise CrawlStopped("Could not read sitemap {}: {}".format(sitemap_url, exc)) from exc
        except ET.ParseError as exc:
            raise CrawlStopped("Invalid sitemap XML at {}: {}".format(sitemap_url, exc)) from exc

    unique_urls = set()
    result = []
    for url in all_urls:
        parts = urlsplit(url)
        if parts.netloc.lower() != allowed_host or not product_url(url):
            continue
        normalized = parts._replace(query="", fragment="").geturl()
        if normalized not in unique_urls:
            unique_urls.add(normalized)
            result.append(normalized)
    return result


def clean_text(node, separator=" "):
    if node is None:
        return ""
    return re.sub(r"\s+", " ", node.get_text(separator=separator, strip=True)).strip()


def tail_item_number(url):
    match = PRODUCT_URL_SUFFIX.search(unquote(urlsplit(url).path))
    return match.group(1) if match else ""


def _shipping_cost(soup):
    page_text = clean_text(soup, " ")
    match = re.search(
        r"(\d{1,4}[,.]\d{2})\s*€\s*Versand\s+in\s+Deutschland",
        page_text,
        re.IGNORECASE,
    )
    if match:
        return "{} EUR (Germany)".format(match.group(1).replace(",", "."))
    return ""


def _specifics(soup):
    entries = []
    for table in soup.select("#tab-description .desc table, #tab-description .product-attributes table"):
        for row in table.select("tr"):
            cells = [clean_text(cell) for cell in row.find_all(["th", "td"], recursive=False)]
            if len(cells) >= 2 and cells[0] and cells[1]:
                entries.append("{}: {}".format(cells[0], cells[1]))
    return "; ".join(dict.fromkeys(entries))


def _part_number(soup, url):
    labels = {
        "herstellernummer",
        "herstellerteilenummer",
        "hersteller-artikelnummer",
        "originalnummer",
        "part number",
        "part-number",
    }
    for row in soup.select("#tab-description .desc tr, #tab-description .product-attributes tr"):
        cells = [clean_text(cell) for cell in row.find_all(["th", "td"], recursive=False)]
        if len(cells) >= 2 and cells[0].strip().lower().rstrip(":") in labels:
            return cells[1]
    return tail_item_number(url)


def _model_and_type(text):
    text = re.sub(r"\s+", " ", text).strip(" \t:=->")
    found_type = ""
    for appliance_type in sorted(DEVICE_TYPES, key=len, reverse=True):
        match = re.search(re.escape(appliance_type), text, re.IGNORECASE)
        if match:
            found_type = text[match.start():match.end()]
            text = (text[:match.start()] + " " + text[match.end():]).strip()
            break
    text = re.sub(r"\b(?:EAN|GTIN)\s*:?\s*\d+\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip(" \t:=->")
    return text, found_type


def _device_row(item_number, values):
    values = [re.sub(r"\s+", " ", value).strip() for value in values]
    values = [value for value in values if value]
    if not values:
        return None

    brand = values[0] if len(values) >= 2 else ""
    remainder = " ".join(values[1:]) if len(values) >= 2 else values[0]
    number_match = DEVICE_NUMBER.search(remainder)
    if not number_match:
        return None

    device_number = number_match.group(1)
    after_number = remainder[number_match.end():].strip(" \t:=->")
    before_number = remainder[:number_match.start()].strip(" \t:=->")
    model, device_type = _model_and_type("{} {}".format(before_number, after_number))

    return {
        "item_number": item_number,
        "brand": brand,
        "device_number": device_number,
        "model": model,
        "type": device_type,
    }


def extract_compatible_devices(soup, item_number):
    description = soup.select_one("#tab-description .desc")
    if not description:
        return []
    return extract_compatible_devices_from_text(clean_text(description), item_number)


def extract_compatible_devices_from_text(description, item_number):
    heading = FITMENT_HEADING.search(description)
    if not heading:
        return []

    section = description[heading.end():]
    starts = list(DEVICE_ROW_START.finditer(section))
    devices = []
    seen = set()
    for index, start in enumerate(starts):
        segment_end = starts[index + 1].start() if index + 1 < len(starts) else len(section)
        details = section[start.end():segment_end].strip()
        end_marker = FITMENT_END_MARKER.search(details)
        if end_marker:
            details = details[:end_marker.start()].strip()
        type_matches = list(DEVICE_TYPE_PATTERN.finditer(details))
        type_match = None
        for match in type_matches:
            remainder = details[match.end():].strip(" .,:;/-")
            if not remainder or DEVICE_BRAND_PREFIX.match(remainder):
                type_match = match
                break
        if not type_match:
            continue

        model = details[:type_match.start()].strip(" .,:;/-")
        record = {
            "item_number": item_number,
            "brand": start.group("brand").strip(),
            "device_number": start.group("number").strip(),
            "model": model,
            "type": type_match.group(1).strip(),
        }
        key = tuple(record[column] for column in DEVICE_COLUMNS)
        if key not in seen:
            seen.add(key)
            devices.append(record)
    return devices


def parse_product_page(html, url):
    soup = BeautifulSoup(html, "html.parser")
    offer = soup.select_one("#product-offer") or soup
    sku = clean_text(soup.select_one('[itemprop="sku"]'))
    item_number = sku or tail_item_number(url)
    title = clean_text(soup.select_one('h1[itemprop="name"]')) or clean_text(soup.find("h1"))

    price = ""
    price_node = offer.select_one('meta[itemprop="price"][content]')
    if price_node:
        currency_node = offer.select_one('meta[itemprop="priceCurrency"][content]')
        currency = currency_node.get("content", "").strip() if currency_node else ""
        price = price_node.get("content", "").strip()
        if currency:
            price = "{} {}".format(price, currency)
    else:
        visible_price = offer.select_one(".price_wrapper .price")
        price = clean_text(visible_price)

    brand_node = soup.select_one(".product-brand a")
    brand = clean_text(brand_node)
    status_node = offer.select_one(".delivery-status .status")
    availability_node = offer.select_one('[itemprop="availability"][href]')
    availability = clean_text(status_node)
    if not availability and availability_node:
        availability = "In stock" if "InStock" in availability_node.get("href", "") else ""

    condition_node = soup.select_one('[itemprop="itemCondition"]')
    condition = ""
    if condition_node:
        condition = condition_node.get("content") or condition_node.get("href") or clean_text(condition_node)

    description_node = soup.select_one("#tab-description .desc")
    description = clean_text(description_node, "\n")

    image_urls = []
    for image in soup.select("#gallery img.product-image, #gallery img"):
        candidates = re.findall(r"(\S+)\s+(\d+)w", image.get("srcset", ""))
        image_url = max(candidates, key=lambda candidate: int(candidate[1]))[0] if candidates else image.get("src", "")
        if image_url:
            absolute_url = urljoin(url, image_url)
            if absolute_url not in image_urls:
                image_urls.append(absolute_url)

    product = {
        "item_number": item_number,
        "title": title,
        "price": price,
        "shipping_cost": _shipping_cost(soup),
        "condition": condition,
        "quantity_available": availability,
        "brand": brand,
        "part_number": _part_number(soup, url),
        "other_item_specifics": _specifics(soup),
        "description": description,
        "product_url": url,
        "image_urls": "|".join(image_urls),
    }
    devices = extract_compatible_devices(soup, item_number)
    return product, devices


def append_csv_row(path, columns, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        if needs_header:
            writer.writeheader()
        writer.writerow(row)


def completed_product_urls(path):
    if not path.exists() or path.stat().st_size == 0:
        return set()
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        return {
            row.get("product_url", "").strip()
            for row in csv.DictReader(stream)
            if row.get("product_url", "").strip()
        }


def rebuild_device_csv(output_dir):
    products_path = output_dir / "products.csv"
    devices_path = output_dir / "compatible_devices.csv"
    temporary_path = output_dir / "compatible_devices.csv.tmp"
    if not products_path.is_file():
        raise FileNotFoundError("Product CSV not found: {}".format(products_path))

    product_count = 0
    device_count = 0
    products_with_devices = 0
    products_with_fitment = 0
    fitment_without_rows = 0
    with products_path.open("r", encoding="utf-8-sig", newline="") as products_stream:
        reader = csv.DictReader(products_stream)
        if not reader.fieldnames or "item_number" not in reader.fieldnames or "description" not in reader.fieldnames:
            raise ValueError("Product CSV must contain item_number and description columns")
        with temporary_path.open("w", encoding="utf-8-sig", newline="") as devices_stream:
            writer = csv.DictWriter(devices_stream, fieldnames=DEVICE_COLUMNS)
            writer.writeheader()
            for product in reader:
                product_count += 1
                item_number = (product.get("item_number") or "").strip()
                description = product.get("description") or ""
                has_fitment = bool(FITMENT_HEADING.search(description))
                products_with_fitment += has_fitment
                if not item_number:
                    continue
                devices = extract_compatible_devices_from_text(
                    description,
                    item_number,
                )
                if devices:
                    products_with_devices += 1
                    writer.writerows(devices)
                    device_count += len(devices)
                elif has_fitment:
                    fitment_without_rows += 1

    temporary_path.replace(devices_path)
    print(
        "Rebuilt compatible-device CSV: {} rows from {} of {} products "
        "({} products have a fitment heading; {} still have no parsed rows)".format(
            device_count,
            products_with_devices,
            product_count,
            products_with_fitment,
            fitment_without_rows,
        )
    )
    print("Saved to {}".format(devices_path))


def record_failure(path, url, error):
    append_csv_row(path, FAILED_COLUMNS, {"product_url": url, "error": error})


def crawl(args):
    client = RespectfulClient(BASE_URL, args.delay)
    client.load_robots()
    urls = discover_product_urls(client)
    if args.max_products is not None:
        urls = urls[:args.max_products]
    print("Found {} product URL(s) in permitted sitemaps".format(len(urls)))

    output_dir = Path(args.output_dir)
    products_path = output_dir / "products.csv"
    devices_path = output_dir / "compatible_devices.csv"
    failures_path = output_dir / "failed_urls.csv"
    completed = completed_product_urls(products_path)
    pending = [url for url in urls if url not in completed]
    if completed:
        print("Resuming: {} product URL(s) already saved".format(len(completed)))

    success_count = 0
    for index, url in enumerate(pending, start=1):
        try:
            response = client.get(url)
            product, devices = parse_product_page(response.text, url)
            if urlsplit(response.url).netloc.lower() != urlsplit(client.base_url).netloc.lower():
                raise CrawlStopped("Product page redirected off-site: {}".format(response.url))
            if not product["item_number"] or not product["title"]:
                raise ValueError("Page did not contain a product item_number and title")
            append_csv_row(products_path, PRODUCT_COLUMNS, product)
            for device in devices:
                append_csv_row(devices_path, DEVICE_COLUMNS, device)
            success_count += 1
            if success_count % 25 == 0:
                print(
                    "Saved {} new products; {} pending URL(s) remain".format(
                        success_count, len(pending) - index
                    )
                )
        except CrawlStopped as exc:
            record_failure(failures_path, url, str(exc))
            print("Stopping: {}".format(exc), file=sys.stderr)
            break
        except requests.HTTPError as exc:
            record_failure(failures_path, url, str(exc))
            print("Skipping {}: {}".format(url, exc), file=sys.stderr)
        except ValueError as exc:
            record_failure(failures_path, url, str(exc))
            print("Skipping {}: {}".format(url, exc), file=sys.stderr)

    print("Saved {} new product(s) to {}".format(success_count, products_path))
    print("Compatible-device rows: {}".format(devices_path))
    if failures_path.exists():
        print("Review failures in {}".format(failures_path))


def parse_local_html(args):
    html_path = Path(args.html)
    html = html_path.read_text(encoding="utf-8", errors="replace")
    url = args.html_url or BASE_URL
    product, devices = parse_product_page(html, url)
    output_dir = Path(args.output_dir)
    append_csv_row(output_dir / "products.csv", PRODUCT_COLUMNS, product)
    for device in devices:
        append_csv_row(output_dir / "compatible_devices.csv", DEVICE_COLUMNS, device)
    print("Parsed local HTML: item_number={!r}, {} compatible device(s)".format(
        product["item_number"], len(devices)
    ))


def main():
    parser = argparse.ArgumentParser(
        description="Crawl public product pages slowly and only where robots.txt permits."
    )
    parser.add_argument("--output-dir", default="scrape_output", help="Separate output directory")
    parser.add_argument(
        "--delay",
        type=float,
        default=2.0,
        help="Minimum seconds between requests; robots.txt crawl-delay takes precedence",
    )
    parser.add_argument("--max-products", type=int, help="Limit product pages for a small test run")
    parser.add_argument("--html", help="Parse a saved product HTML page without network access")
    parser.add_argument("--html-url", help="Canonical URL to associate with --html")
    parser.add_argument(
        "--rebuild-devices",
        action="store_true",
        help="Re-extract compatible-device rows from the existing products CSV without network access",
    )
    args = parser.parse_args()

    if args.delay < MIN_DELAY_SECONDS:
        parser.error("--delay cannot be lower than {:.1f} second".format(MIN_DELAY_SECONDS))
    if args.max_products is not None and args.max_products < 0:
        parser.error("--max-products must be zero or greater")
    if args.rebuild_devices:
        try:
            rebuild_device_csv(Path(args.output_dir))
        except (OSError, ValueError, csv.Error) as exc:
            print("Could not rebuild device CSV: {}".format(exc), file=sys.stderr)
            return 2
        return 0
    if args.html:
        parse_local_html(args)
        return 0

    try:
        crawl(args)
    except CrawlStopped as exc:
        print("Stopped: {}".format(exc), file=sys.stderr)
        return 2
    except requests.RequestException as exc:
        print("Network error: {}".format(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
