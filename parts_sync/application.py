from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

from .domain import InventoryChanges, Spare, StockRecord, reconcile_inventory


class SpareSource(Protocol):
    def spares(self) -> dict[str, Spare]: ...


class InventoryTransaction(Protocol):
    def records(self) -> dict[str, StockRecord]: ...

    def apply(self, changes: InventoryChanges) -> None: ...


class InventoryRepository(Protocol):
    def transaction(self) -> AbstractContextManager[InventoryTransaction]: ...

    def all_spares(self) -> list[Spare]: ...


class ReportWriter(Protocol):
    def write(self, spares: Sequence[Spare]) -> bytes: ...


@dataclass(frozen=True)
class SyncResult:
    current: int
    added: int
    updated: int
    removed: int


def synchronize(source: SpareSource, repository: InventoryRepository) -> SyncResult:
    with repository.transaction() as transaction:
        current = source.spares()
        changes = reconcile_inventory(transaction.records(), current)
        transaction.apply(changes)
    return SyncResult(len(current), len(changes.added), len(changes.updated), len(changes.removed))


def export_report(repository: InventoryRepository, writer: ReportWriter) -> tuple[bytes, int]:
    spares = repository.all_spares()
    if not spares:
        raise ValueError("В базе нет деталей для выгрузки.")
    return writer.write(spares), len(spares)
