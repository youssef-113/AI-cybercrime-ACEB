import time
import threading
from typing import Dict


class RuntimeMetrics:
    def __init__(self):
        self._lock = threading.Lock()
        self._total_requests = 0
        self._successful_requests = 0
        self._failed_requests = 0
        self._total_latency_seconds = 0.0
        self._crime_type_counts: Dict[str, int] = {}

    def start_timer(self) -> float:
        return time.time()

    def record_classification(
        self,
        crime_type: str,
        latency_seconds: float,
        success: bool = True,
    ) -> None:
        with self._lock:
            self._total_requests += 1
            self._total_latency_seconds += latency_seconds

            if success:
                self._successful_requests += 1
            else:
                self._failed_requests += 1

            self._crime_type_counts[crime_type] = self._crime_type_counts.get(crime_type, 0) + 1

    def get_metrics(self) -> Dict:
        with self._lock:
            total = self._total_requests
            avg_latency = self._total_latency_seconds / total if total > 0 else 0.0
            return {
                "total_requests": self._total_requests,
                "successful_requests": self._successful_requests,
                "failed_requests": self._failed_requests,
                "total_latency_seconds": self._total_latency_seconds,
                "average_latency_seconds": round(avg_latency, 3),
                "crime_type_counts": dict(self._crime_type_counts),
            }


_runtime = RuntimeMetrics()


def start_timer() -> float:
    return _runtime.start_timer()


def record_classification(
    crime_type: str,
    latency_seconds: float,
    success: bool = True,
) -> None:
    _runtime.record_classification(crime_type, latency_seconds, success)


def get_runtime_metrics() -> Dict:
    return _runtime.get_metrics()
