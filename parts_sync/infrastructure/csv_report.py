import csv
import io
from collections.abc import Sequence
from dataclasses import astuple
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..domain import Spare


class CsvReport:
    def __init__(self, path: Path):
        self.path = path

    def write(self, spares: Sequence[Spare]) -> bytes:
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, delimiter=";", lineterminator="\n")
        quoted_writer = csv.writer(buffer, delimiter=";", lineterminator="\n", quoting=csv.QUOTE_ALL)
        for spare in spares:
            row = astuple(spare)
            # With an LF terminator, the default writer only quotes embedded LF, not CR.
            if any(isinstance(value, str) and "\r" in value for value in row):
                quoted_writer.writerow(row)
            else:
                writer.writerow(row)
        payload = buffer.getvalue().encode("utf-8")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
        try:
            temp_path.write_bytes(payload)
            temp_path.replace(self.path)
        finally:
            temp_path.unlink(missing_ok=True)
        return payload
