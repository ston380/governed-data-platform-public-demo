"""Run one or more bronze ingestion pipelines.

uv run python -m ingestion.pipelines.run              # all sources
uv run python -m ingestion.pipelines.run mock erp     # a subset
uv run python -m ingestion.pipelines.run mock --end-date 2026-01-31
uv run python -m ingestion.pipelines.run mock --refresh   # rebuild mock history from scratch
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

from ingestion.config import load_settings
from ingestion.destination import make_pipeline
from ingestion.erasures import erased_customer_ids
from ingestion.sources.frankfurter import frankfurter_source
from ingestion.sources.mock_erp import mock_erp_source
from ingestion.sources.mock_retail import mock_retail_source
from ingestion.sources.open_meteo import open_meteo_source
from ingestion.staging import drop_expired_staging_tables

SOURCES = ("mock", "erp", "fx", "weather")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("sources", nargs="*", choices=SOURCES, help="default: all")
    parser.add_argument(
        "--end-date", type=date.fromisoformat, help="mock data (sales and ERP): last day to generate"
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="drop the selected sources' bronze tables and dlt state first, then reload from SDE_START_DATE",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    settings = load_settings()
    # the lifecycle rule on the staging prefix can expire an Iceberg staging table's metadata
    drop_expired_staging_tables(settings.region, settings.bronze_dataset)
    builders = {
        "mock": lambda: mock_retail_source(
            start_date=settings.start_date,
            end_date=args.end_date,
            # the erasure list (scripts/privacy.py): erased customers never re-enter bronze
            erased_customers=erased_customer_ids(region=settings.region, workgroup=settings.athena_workgroup),
        ),
        "erp": lambda: mock_erp_source(start_date=settings.start_date, end_date=args.end_date),
        "fx": lambda: frankfurter_source(start_date=settings.start_date),
        "weather": lambda: open_meteo_source(start_date=settings.start_date),
    }
    for name in dict.fromkeys(args.sources or SOURCES):  # de-duplicate, keep order
        pipeline = make_pipeline(f"sde_{name}", settings)
        info = pipeline.run(builders[name](), refresh="drop_sources" if args.refresh else None)
        logging.info("%s: %s", name, info)
        info.raise_on_failed_jobs()
    return 0


if __name__ == "__main__":
    sys.exit(main())
