import argparse
import json
import os
import sqlite3
from pathlib import Path

from course_api import APIError, CourseAPI
from storage import export_csv, synchronize


ROOT = Path(__file__).resolve().parent
DEFAULT_URL = "http://77.67.89.207:8080"


def load_config():
    config = {}
    env_file = ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                name, separator, value = line.partition("=")
                if not separator or not name.strip():
                    raise ValueError("Строки в .env должны иметь формат КЛЮЧ=значение.")
                config[name.strip()] = value.strip()
    return {**config, **os.environ}


def main():
    parser = argparse.ArgumentParser(description="Синхронизация запчастей CMS → SQLite → Report API.")
    parser.add_argument("command", nargs="?", default="run",
                        choices=("run", "sync", "export", "upload", "result"))
    args = parser.parse_args()
    try:
        config = load_config()
        student_id = int(config.get("STUDENT_ID", "20"))
        if student_id < 1:
            raise ValueError("STUDENT_ID должен быть положительным целым числом.")
        api = CourseAPI(config.get("API_URL", DEFAULT_URL), config.get("API_USERNAME", ""),
                        config.get("API_PASSWORD", ""), student_id)
        data_dir = ROOT / "data" / f"student{student_id}"
        db_path = data_dir / "history.sqlite3"
        csv_path = data_dir / "spares.csv"
        if args.command in {"run", "sync"}:
            count, added, changed, removed = synchronize(db_path, api.spares)
            print(f"CMS: {count} деталей. Добавлено: {added}, обновлено или возвращено: {changed}, "
                  f"выбыло: {removed}.", flush=True)
        if args.command in {"run", "export", "upload"}:
            payload, count = export_csv(db_path, csv_path)
            print(f"CSV: {count} деталей → {csv_path}", flush=True)
            if args.command != "export":
                print(json.dumps(api.upload(payload), ensure_ascii=False, indent=2))
        if args.command == "result":
            print(json.dumps(api.result(), ensure_ascii=False, indent=2))
    except (APIError, ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"Ошибка: {error}\n")


if __name__ == "__main__":
    main()
