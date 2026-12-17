import base64
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ..domain import Spare


API_FIELDS = (
    "spareCode", "spareName", "spareDescription", "spareType",
    "spareStatus", "price", "quantity", "updatedAt",
)
PAGE_SIZE = 10


class APIError(RuntimeError):
    pass


class RefuseRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class CourseAPI:
    def __init__(self, base_url, username, password, student_id):
        url = urlsplit(base_url)
        if (url.scheme not in {"http", "https"} or not url.hostname
                or url.username is not None or url.query or url.fragment):
            raise ValueError("API_URL должен быть базовым адресом HTTP или HTTPS.")
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.student_id = student_id
        self.opener = build_opener(RefuseRedirects())

    def _json(self, method, path, *, headers=None, body=None):
        request = Request(
            self.base_url + path, data=body, method=method,
            headers={"Accept": "application/json", **(headers or {})},
        )
        attempts = 3 if method == "GET" else 1
        for attempt in range(attempts):
            try:
                with self.opener.open(request, timeout=20) as response:
                    return json.load(response)
            except HTTPError as error:
                error.close()
                if attempt + 1 == attempts or error.code not in {429, 500, 502, 503, 504}:
                    raise APIError(f"{method} {path}: HTTP {error.code}") from None
            except (URLError, TimeoutError, OSError):
                if attempt + 1 == attempts:
                    raise APIError(f"{method} {path}: ошибка соединения с API") from None
            except (UnicodeError, ValueError):
                raise APIError(f"{method} {path}: API вернул некорректный JSON") from None
            time.sleep(2 ** attempt)

    def spares(self) -> dict[str, Spare]:
        self._require_credentials()
        credentials = f"{self.username}:{self.password}".encode("utf-8")
        basic_token = base64.b64encode(credentials).decode("ascii")
        headers = {"Authorization": f"Basic {basic_token}"}
        records = {}
        page = 0
        while True:
            batch = self._json("GET", f"/cms/spares?page={page}&size={PAGE_SIZE}", headers=headers)
            if not isinstance(batch, list) or len(batch) > PAGE_SIZE:
                raise APIError(f"CMS: некорректный ответ на странице {page}")
            if not batch:
                return records
            for item in batch:
                if not isinstance(item, dict) or not all(field in item for field in API_FIELDS):
                    raise APIError(f"CMS: неполная запись на странице {page}")
                row = tuple(item[field] for field in API_FIELDS)
                code = row[0]
                if (
                    not isinstance(code, str) or not code.strip()
                    or any(value is not None and not isinstance(value, str)
                           for value in (*row[1:6], row[7]))
                    or (row[6] is not None and type(row[6]) is not int)
                ):
                    raise APIError(f"CMS: неверные типы полей на странице {page}")
                if code in records:
                    raise APIError(f"CMS: повторный код детали на странице {page}. Повторите синхронизацию.")
                records[code] = Spare(*row)
            page += 1

    def _require_credentials(self):
        if not self.username or not self.password:
            raise ValueError("Заполните API_USERNAME и API_PASSWORD в .env.")

    def upload(self, csv_bytes):
        self._require_credentials()
        auth = self._json(
            "POST", "/auth/token",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"username": self.username, "password": self.password}).encode(),
        )
        token = auth.get("token") if isinstance(auth, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise APIError("Сервер не вернул токен для загрузки CSV.")
        result = self._json(
            "POST", "/report/csv",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "text/csv; charset=utf-8"},
            body=csv_bytes,
        )
        return self._validate_result(result)

    def result(self):
        result = self._json("GET", f"/students/{self.student_id}/results")
        return self._validate_result(result)

    def _validate_result(self, result):
        if not isinstance(result, dict) or result.get("studentId") != self.student_id:
            raise APIError("Report API вернул результат для другого studentId или неизвестный ответ.")
        return result
