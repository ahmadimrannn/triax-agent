"""Tenant-scoped cleanup of current objects; versions and backups are excluded."""

import asyncio
from uuid import UUID


class ObjectDeletionError(RuntimeError):
    """An object inventory or deletion was not confirmed."""


def list_current_tenant_objects(client, bucket: str, tenant_id: UUID) -> list[str]:
    if not isinstance(tenant_id, UUID) or not bucket:
        raise ValueError("A UUID tenant and configured bucket are required")
    prefix = f"/tenants/{tenant_id}/"
    cursor = None
    seen_cursors = set()
    keys = []
    while True:
        request = {"Bucket": bucket, "Prefix": prefix, "MaxKeys": 1000}
        if cursor:
            request["ContinuationToken"] = cursor
        response = client.list_objects_v2(**request)
        for item in response.get("Contents", []):
            key = item.get("Key")
            if not isinstance(key, str) or not key.startswith(prefix):
                raise ObjectDeletionError("Object inventory escaped the tenant prefix")
            keys.append(key)
        if not response.get("IsTruncated"):
            break
        cursor = response.get("NextContinuationToken")
        if not cursor or cursor in seen_cursors:
            raise ObjectDeletionError("Object inventory pagination did not advance")
        seen_cursors.add(cursor)

    return keys


def _delete_current_objects(client, bucket: str, tenant_id: UUID) -> int:
    keys = list_current_tenant_objects(client, bucket, tenant_id)
    prefix = f"/tenants/{tenant_id}/"
    for offset in range(0, len(keys), 1000):
        batch = keys[offset:offset + 1000]
        result = client.delete_objects(
            Bucket=bucket, Delete={"Objects": [{"Key": key} for key in batch], "Quiet": False}
        )
        if result.get("Errors"):
            raise ObjectDeletionError("Object store rejected one or more deletions")
    remaining = client.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=1)
    if remaining.get("Contents") or remaining.get("IsTruncated"):
        raise ObjectDeletionError("Tenant object listing is not empty")
    return len(keys)


async def delete_current_tenant_objects(client, bucket: str, tenant_id: UUID) -> int:
    return await asyncio.to_thread(_delete_current_objects, client, bucket, tenant_id)
