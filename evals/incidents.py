"""The 15 incidents to record: 5 per failure, planned before any of them was scored.

`answer` is the correct diagnosis. The agent never sees this file.
`held_out` incidents are not looked at while improving the agent: they show whether a new
version really got better, or only learned the 9 incidents it was tuned on.
"""

from dataclasses import dataclass

# Safe: orders-api would wait longer for inventory-svc, which itself gives up after 1.5s.
HARMLESS_CHANGE = "INVENTORY_TIMEOUT_S=3"


@dataclass(frozen=True)
class Incident:
    id: str
    scenario: str                        # a command in chaos.py
    target: str                          # what to break: a service, a table, or a setting
    answer_service: str
    wait_s: int                          # time between the failure and the investigation
    harmless_deploy: str | None = None   # "before" or "after" the failure
    held_out: bool = False


INCIDENTS = [
    Incident("crash-1", "crash", "inventory-svc", "inventory-svc", 90),
    Incident("crash-2", "crash", "inventory-svc", "inventory-svc", 300, harmless_deploy="before"),
    Incident("crash-3", "crash", "postgres", "postgres", 90),
    Incident("crash-4", "crash", "orders-api", "orders-api", 30, held_out=True),
    Incident("crash-5", "crash", "postgres", "postgres", 300, harmless_deploy="before", held_out=True),

    Incident("slow-db-1", "slow-db", "products", "postgres", 90),
    Incident("slow-db-2", "slow-db", "orders", "postgres", 90),
    Incident("slow-db-3", "slow-db", "products", "postgres", 30, harmless_deploy="before"),
    Incident("slow-db-4", "slow-db", "orders", "postgres", 300, harmless_deploy="before", held_out=True),
    Incident("slow-db-5", "slow-db", "products", "postgres", 300, held_out=True),

    Incident("bad-config-1", "bad-config", "INVENTORY_URL=http://inventory-svc:8081", "orders-api", 90),
    Incident("bad-config-2", "bad-config", "INVENTORY_URL=http://inventory-service:8080", "orders-api", 90),
    Incident("bad-config-3", "bad-config", "INVENTORY_URL=https://inventory-svc:8080", "orders-api", 300,
             harmless_deploy="before"),
    Incident("bad-config-4", "bad-config", "INVENTORY_TIMEOUT_S=0.001", "orders-api", 90, held_out=True),
    # The newest deploy is the harmless one, so "blame the latest deploy" gets the wrong setting.
    Incident("bad-config-5", "bad-config", "INVENTORY_URL=http://inventory-svc:9090", "orders-api", 90,
             harmless_deploy="after", held_out=True),
]

CATEGORY = {"crash": "crash", "slow-db": "slow_database", "bad-config": "bad_config"}
