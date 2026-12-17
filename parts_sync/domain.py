from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Spare:
    code: str
    name: str | None
    description: str | None
    type: str | None
    status: str | None
    price: str | None
    quantity: int | None
    updated_at: str | None


@dataclass(frozen=True)
class StockRecord:
    spare: Spare
    active: bool


@dataclass(frozen=True)
class InventoryChanges:
    added: tuple[Spare, ...]
    updated: tuple[Spare, ...]
    removed: tuple[str, ...]


def reconcile_inventory(
    history: Mapping[str, StockRecord], current: Mapping[str, Spare],
) -> InventoryChanges:
    added = []
    updated = []
    for code, spare in current.items():
        previous = history.get(code)
        if previous is None:
            added.append(spare)
        elif not previous.active or previous.spare != spare:
            updated.append(spare)
    removed = tuple(code for code, record in history.items() if record.active and code not in current)
    return InventoryChanges(tuple(added), tuple(updated), removed)
