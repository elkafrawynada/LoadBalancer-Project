

from __future__ import annotations

import hashlib
import random
import threading
from abc import ABC, abstractmethod

class BaseAlgorithm(ABC):
    

    def __init__(self, worker_count: int) -> None:
        if worker_count < 1:
            raise ValueError(f"worker_count must be >= 1, got {worker_count}")
        self._count = worker_count

    @abstractmethod
    def pick(self, **kwargs) -> int:
        
        ...

    def release(self, idx: int) -> None:
        

    def counts(self) -> list[int]:
        
        return []

class RoundRobin(BaseAlgorithm):
    

    def __init__(self, worker_count: int) -> None:
        super().__init__(worker_count)
        self._index = -1
        self._lock = threading.Lock()

    def pick(self, **_kwargs) -> int:
        with self._lock:
            self._index = (self._index + 1) % self._count
            return self._index

class Random(BaseAlgorithm):
    

    def pick(self, **_kwargs) -> int:
        return random.randint(0, self._count - 1)

class LeastConnections(BaseAlgorithm):
    

    def __init__(self, worker_count: int) -> None:
        super().__init__(worker_count)
        self._inflight = [0] * worker_count
        self._lock = threading.Lock()

    def pick(self, **_kwargs) -> int:
        with self._lock:
            min_val = min(self._inflight)
            
            candidates = [i for i, v in enumerate(self._inflight) if v == min_val]
            idx = random.choice(candidates)
            self._inflight[idx] += 1
            return idx

    def release(self, idx: int) -> None:
        with self._lock:
            self._inflight[idx] = max(0, self._inflight[idx] - 1)

    def counts(self) -> list[int]:
        with self._lock:
            return list(self._inflight)

class Hash(BaseAlgorithm):
    

    def pick(self, *, key: str = "", **_kwargs) -> int:
        if not key:
            raise ValueError(
                "Hash algorithm requires a non-empty 'key' argument "
                "(e.g. key=client_ip). Got an empty string."
            )
        digest = hashlib.sha256(key.encode()).hexdigest()
        return int(digest, 16) % self._count

ALGORITHMS: dict[str, type[BaseAlgorithm]] = {
    "round_robin":       RoundRobin,
    "random":            Random,
    "least_connections": LeastConnections,
    "hash":              Hash,
}

def build(name: str, worker_count: int) -> BaseAlgorithm:
    
    cls = ALGORITHMS.get(name)
    if cls is None:
        raise ValueError(
            f"Unknown algorithm {name!r}. "
            f"Available: {sorted(ALGORITHMS)}"
        )
    return cls(worker_count)
