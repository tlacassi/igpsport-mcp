"""Daily READ-ONLY check: do the endpoints still answer as expected?

Only GET requests are made. The result contains no account data.
"""

import threading
import time

from . import storage
from .session import ApiError, LoginRequired

INTERVAL = 24 * 3600


class Monitor:
    def __init__(self, config, client):
        self._path = config.data_dir / "check.json"
        self._client = client
        self._stop = threading.Event()

    def last(self):
        return storage.read_json(self._path, None)

    def _checks(self):
        c = self._client
        return {
            "profile": lambda: c.profile()["member"],
            "account": lambda: c.account()["weight"],
            "activities": lambda: c.activities(1, 1)["rows"],
            "workouts": c.workouts,
            "routes": lambda: c.routes(1, 1),
            "goals": c.goals,
        }

    def run(self):
        results = {}
        for name, check in self._checks().items():
            try:
                check()
                results[name] = "ok"
            except LoginRequired as exc:
                results[name] = str(exc)
                break  # no point insisting: no sign-in loop
            except ApiError as exc:
                results[name] = str(exc)
            except (KeyError, TypeError, ValueError):
                results[name] = "response differs from what is expected"
        report = {"date": int(time.time()), "ok": all(v == "ok" for v in results.values()),
                  "details": results}
        storage.write_json(self._path, report)
        return report

    def start(self):
        def loop():
            delay = 60
            while not self._stop.wait(delay):
                last = self.last() or {}
                if time.time() - last.get("date", 0) >= INTERVAL:
                    try:
                        self.run()
                    except OSError:
                        pass
                delay = 3600

        threading.Thread(target=loop, daemon=True).start()
