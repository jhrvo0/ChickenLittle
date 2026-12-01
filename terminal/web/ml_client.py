"""Proxy fechado para a API acadêmica; indisponibilidade não bloqueia o MotionLab."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as DeadlineExceeded
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit


class MlApiClient:
    ROUTES = {"status": "/v1/status", "evaluations": "/v1/evaluations", "predictions": "/v1/predictions", "infer": "/v1/infer",
              "monitor": "/v1/monitor", "telemetry": "/v1/telemetry"}
    UNAVAILABLE = {"schema_version": 1, "status": "unavailable", "error": "ml_service_unavailable", "metrics": None}
    RETRY_AFTER_S = 3.0  # com o serviço fora do ar, uma nova tentativa a cada 3 s

    def __init__(self, base_url=None, timeout=2):
        if base_url:
            parsed = urlsplit(base_url)
            if parsed.scheme != "http" or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
                raise ValueError("API ML exige URL HTTP de serviço, sem credenciais ou caminho.")
        self.base_url, self.timeout = base_url.rstrip("/") if base_url else None, timeout
        # O timeout do socket não cobre a resolução do nome do serviço. Com o container da API
        # parado, ela leva cerca de 4 s para falhar no Docker Desktop do Windows. Cada chamada roda
        # numa thread própria e a espera total é limitada; depois de uma falha, o proxy responde
        # "indisponível" de imediato por alguns segundos, sem empilhar chamadas lentas.
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ml-api")
        self._down_until = 0.0

    def _call(self, route, payload):
        try:
            data = json.dumps(payload, allow_nan=False).encode() if payload is not None else None
            request = Request(self.base_url + self.ROUTES[route], data, {"Content-Type": "application/json"})
            try:
                response = urlopen(request, timeout=self.timeout)
            except HTTPError as exc:
                response = exc
            with response:
                body = response.read(2 * 1024 * 1024 + 1)
                if len(body) > 2 * 1024 * 1024:
                    raise ValueError("Resposta ML excede o limite.")
                return response.status, json.loads(body)
        except (OSError, URLError, ValueError, TypeError):
            return None

    def request(self, route, payload=None):
        if route not in self.ROUTES:
            return 404, {"error": "not_found"}
        if not self.base_url:
            return 503, {"schema_version": 1, "status": "unavailable", "error": "ml_service_not_configured", "metrics": None}
        if time.monotonic() < self._down_until:
            return 503, dict(self.UNAVAILABLE)
        try:
            result = self._pool.submit(self._call, route, payload).result(timeout=self.timeout + 0.5)
        except DeadlineExceeded:
            result = None
        if result is None:
            self._down_until = time.monotonic() + self.RETRY_AFTER_S
            return 503, dict(self.UNAVAILABLE)
        return result

    def close(self):
        """Encerra as threads do proxy sem esperar chamadas lentas em andamento."""
        self._pool.shutdown(wait=False, cancel_futures=True)
