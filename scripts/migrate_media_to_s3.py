"""Copy local media into S3 and point records at the blobs.

--dry-run   report only
--apply     upload and rewrite records (local files are kept)
--verify    re-check uploaded objects against the digest
--rollback  drop the blob pointer, back to local files
"""

import argparse
import base64
import sys

from backend.smartmicro.domain.shared.model import digest
from backend.smartmicro.infra.blob import BlobRef, media_key, media_store
from backend.smartmicro.infra.config import settings
from backend.smartmicro.infra.store import Store


def store() -> Store:
    return Store(settings.data_dir / "classroom.sqlite3")


def target_key(record: dict, suffix: str) -> str:
    blob = record.get("blob") or {}
    if blob.get("key"):
        return blob["key"]
    return media_key(record.get("ownerId", "local"), record.get("stageId"), record["id"], suffix)


def migrate(db: Store, apply: bool) -> dict:
    blobs = media_store()
    if blobs.name != "s3":
        print("MEDIA_STORE must be s3 for migration")
        raise SystemExit(2)
    report = {"migrated": 0, "skipped": 0, "missing": [], "mismatch": []}
    for record in db.list("media"):
        if (record.get("blob") or {}).get("store") == "s3":
            report["skipped"] += 1
            continue
        source = settings.data_dir / "media" / record["file"]
        if not source.is_file():
            report["missing"].append(record["id"])
            continue
        body = source.read_bytes()
        if digest(base64.b64encode(body).decode()) != record.get("sha256"):
            report["mismatch"].append(record["id"])
            continue
        key = target_key(record, source.suffix)
        if apply:
            blobs.put(key, body, record["mime"])
            db.put("media", record["id"], {**record, "blob": {"store": "s3", "key": key}})
        report["migrated"] += 1
    return report


def verify(db: Store) -> dict:
    blobs = media_store()
    report = {"ok": 0, "missing": [], "mismatch": []}
    for record in db.list("media"):
        blob = record.get("blob") or {}
        if blob.get("store") != "s3":
            continue
        ref = BlobRef("s3", blob["key"])
        if not blobs.exists(ref):
            report["missing"].append(record["id"])
            continue
        if digest(base64.b64encode(blobs.read(ref)).decode()) != record.get("sha256"):
            report["mismatch"].append(record["id"])
            continue
        report["ok"] += 1
    return report


def rollback(db: Store) -> int:
    count = 0
    for record in db.list("media"):
        if (record.get("blob") or {}).get("store") != "s3":
            continue
        db.put("media", record["id"], {k: v for k, v in record.items() if k != "blob"})
        count += 1
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true")
    group.add_argument("--apply", action="store_true")
    group.add_argument("--verify", action="store_true")
    group.add_argument("--rollback", action="store_true")
    args = parser.parse_args()

    db = store()
    try:
        if args.rollback:
            print({"rolledBack": rollback(db)})
        elif args.verify:
            print(verify(db))
        else:
            print(migrate(db, args.apply))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
