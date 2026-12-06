"""Hard caps on questions: one for the whole site per day, one per visitor per day.

Counters live in DynamoDB and expire after two days. A visitor is a salted hash of the IP address
and the day, so the table never holds an address, and yesterday's hashes can't be linked to today's.
"""

from __future__ import annotations

import hashlib
import time
from datetime import UTC, datetime

from botocore.exceptions import ClientError

TTL_SECONDS = 2 * 24 * 3600


def visitor(ip: str, salt: str, day: str) -> str:
    return hashlib.sha256(f"{salt}|{day}|{ip}".encode()).hexdigest()[:24]


def _take(table, key: str, limit: int) -> bool:
    try:
        table.update_item(
            Key={"pk": key},
            UpdateExpression="ADD n :one SET expires_at = if_not_exists(expires_at, :exp)",
            ConditionExpression="attribute_not_exists(n) OR n < :limit",
            ExpressionAttributeValues={":one": 1, ":limit": limit, ":exp": int(time.time()) + TTL_SECONDS},
        )
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def take(
    table, ip: str, salt: str, per_visitor: int, per_day: int, now: datetime | None = None
) -> str | None:
    """Count one question. Returns None when allowed, or which cap was hit: 'visitor' or 'site'."""
    day = (now or datetime.now(UTC)).date().isoformat()
    if not _take(table, f"visitor#{day}#{visitor(ip, salt, day)}", per_visitor):
        return "visitor"
    if not _take(table, f"site#{day}", per_day):
        return "site"
    return None
