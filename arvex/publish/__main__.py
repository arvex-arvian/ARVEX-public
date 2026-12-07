"""`python -m arvex.publish add <platform> <item> <public-url> [--from FILE]`: write the runsheet of an item that
went live (#1102). Nothing is fetched or posted here; the hourly publish check reads the file.

Gumroad: the approved `data/shop/<item>/listing/listing.json`. Fiverr/Upwork: `--from` an approved gig or profile
markdown (`# Title`, `Price: 25`, `Tags: a, b`, https links). A field that can't be read stays empty and fails
the check later.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from ..shop.listing import read_listing
from ..shop.store import ShopStore
from . import runsheet


def main(argv: list[str] | None = None, root: Path = runsheet.ROOT, store: ShopStore | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m arvex.publish")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="write the runsheet of an item that went live")
    add.add_argument("platform", choices=runsheet.PLATFORMS)
    add.add_argument("item", help="the item id: lowercase letters, digits and dashes")
    add.add_argument("url", help="the public https URL, no query string")
    add.add_argument("--from", dest="source", type=Path, help="the approved gig or profile markdown")
    add.add_argument("--images", type=int, default=0, help="how many pictures the page should show")
    add.add_argument("--ai-disclosure", help="the AI disclosure text the page must carry")
    args = parser.parse_args(argv)
    try:
        fields: dict = {}
        if args.platform == "gumroad" and args.source is None:
            listing = read_listing(args.item, store or ShopStore())
            if listing is None:
                print("No approved listing for that product.", file=sys.stderr)
                return 1
            fields = {"title": listing["title"], "description": listing["description"],
                      "tags": [t for t in listing.get("tags") or [] if isinstance(t, str)],
                      "price": listing.get("price_usd")}
        elif args.source is not None:
            fields = runsheet.from_markdown(args.source.read_text(encoding="utf-8"))
        data = runsheet.build(args.platform, args.item, runsheet.https_url(args.url), datetime.now().astimezone(),
                              images=args.images, ai_disclosure=args.ai_disclosure, **fields)
        runsheet.parse(data)  # refuse a runsheet the check could not read
        path = runsheet.path_of(args.platform, args.item, root)
        runsheet.write(path, data)
    except (runsheet.RunsheetError, OSError, ValueError) as exc:
        print(f"Not written: {exc}", file=sys.stderr)
        return 1
    print(f"Runsheet written: {args.platform}/{args.item}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
