"""Release VNPay stock reservations after 30 minutes. Run alongside the API."""

import argparse
import logging
import os
import time

from sqlalchemy.exc import SQLAlchemyError

from backend.app.database import get_session_factory
from backend.commerce.payments.service import expire_due

logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description="Expire pending VNPay sandbox payment intents")
    parser.add_argument("--once", action="store_true", help="Run one expiry pass and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    factory = get_session_factory(os.environ["DATABASE_URL"])
    while True:
        try:
            with factory() as session:
                count = expire_due(session)
                if count:
                    logger.info("Expired %s VNPay intent(s)", count)
        except SQLAlchemyError:
            logger.exception("VNPay expiry pass failed")
            if args.once:
                return 1
        if args.once:
            return 0
        time.sleep(30)


if __name__ == "__main__":
    raise SystemExit(main())
