import sqlite3

from receiving.store import DeliverySnapshot, ReceivingStore


class DeliveryNotFound(LookupError):
    pass


def delivery_read(connection: sqlite3.Connection, delivery_id: int | str) -> DeliverySnapshot:
    snapshot = ReceivingStore(connection).read_delivery(delivery_id)
    if snapshot is None:
        raise DeliveryNotFound('找不到该交件号。')
    return snapshot
