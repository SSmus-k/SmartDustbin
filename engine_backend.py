import serial
import threading
import time
import math
import sys
import logging

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)


def beep(freq, duration_ms):
    """Cross-platform beep: winsound on Windows, terminal bell elsewhere."""
    try:
        if sys.platform == "win32":
            import winsound
            winsound.Beep(freq, duration_ms)
        else:
            print("\a", end="", flush=True)
    except Exception:
        pass


class SmartCityEngine:
    """
    Backend engine for the Smart Waste Management System.

    Responsibilities:
    - Read serial data from Arduino (or simulate it in mock mode).
    - Maintain bin fill-level state.
    - Fire audible alerts on threshold crossings.
    - Compute a greedy nearest-neighbour collection route.
    - Push updates to the UI via `ui_callback`.
    """

    DEPOT = (27.6710, 85.3240)  # Central Lalitpur depot GPS

    # Five bins with real Lalitpur-area coordinates and descriptive labels
    BIN_PROFILES = {
        "BIN_01": {"coords": (27.6750, 85.3220), "label": "Kupondole Junction"},
        "BIN_02": {"coords": (27.6680, 85.3310), "label": "Sanepa Chowk"},
        "BIN_03": {"coords": (27.6790, 85.3150), "label": "Lagankhel Bus Park"},
        "BIN_04": {"coords": (27.6650, 85.3180), "label": "Jawalakhel Circle"},
        "BIN_05": {"coords": (27.6720, 85.3280), "label": "Pulchowk Campus Gate"},
    }

    def __init__(self, port="COM4", b_rate=9600, ui_callback=None):
        self.port = port
        self.b_rate = b_rate
        self.ui_callback = ui_callback
        self.is_running = False
        self.ser = None
        self._lock = threading.Lock()

        # Build initial bin state from profiles
        self.bins = {
            b_id: {
                "percentage": 0,
                "status": "SAFE",
                "coords": profile["coords"],
                "label": profile["label"],
                "priority": False,
            }
            for b_id, profile in self.BIN_PROFILES.items()
        }

    # ------------------------------------------------------------------ #
    #  Lifecycle                                                           #
    # ------------------------------------------------------------------ #

    def start(self):
        """Connect to Arduino serial port; fall back to mock simulation if unavailable."""
        try:
            self.ser = serial.Serial(self.port, self.b_rate, timeout=1)
            time.sleep(1.5)
            self.is_running = True
            threading.Thread(target=self.io_loop, daemon=True).start()
            logging.info("Hardware serial connected on %s @ %d baud.", self.port, self.b_rate)
        except Exception as exc:
            logging.warning("Serial unavailable (%s). Starting mock simulation.", exc)
            self.is_running = True
            threading.Thread(target=self.mock_io_loop, daemon=True).start()
        return True

    def stop(self):
        self.is_running = False
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
        logging.info("Engine stopped.")

    # ------------------------------------------------------------------ #
    #  IO loops                                                            #
    # ------------------------------------------------------------------ #

    def io_loop(self):
        """Read live sensor lines from Arduino. Expected format: 'BIN_01:82'"""
        while self.is_running:
            try:
                if self.ser and self.ser.in_waiting > 0:
                    raw = self.ser.readline().decode("utf-8", errors="ignore").strip()
                    if ":" in raw:
                        parts = raw.split(":")
                        if len(parts) == 2:
                            b_id, p_str = parts[0].strip(), parts[1].strip()
                            if b_id in self.bins and p_str.isdigit():
                                self.update_bin_state(b_id, int(p_str))
            except Exception as exc:
                logging.error("Serial read error: %s", exc)
            time.sleep(0.05)

    def mock_io_loop(self):
        """
        Simulate realistic bin-filling over time.
        Seeds plausible starting values, then applies small random drifts
        to mimic real sensor noise and gradual bin fill-up.
        """
        import random

        # Seed non-trivial starting values for an interesting initial render
        seed = {"BIN_01": 82, "BIN_02": 45, "BIN_03": 91, "BIN_04": 30, "BIN_05": 67}
        for b_id, pct in seed.items():
            self.update_bin_state(b_id, pct)

        bin_ids = list(self.bins.keys())
        idx = 0
        while self.is_running:
            b_id = bin_ids[idx % len(bin_ids)]
            current = self.bins[b_id]["percentage"]
            # Slight upward bias (+8 max, -5 min) — bins fill up over time
            delta = random.randint(-5, 8)
            new_val = max(0, min(100, current + delta))
            self.update_bin_state(b_id, new_val)
            idx += 1
            time.sleep(2.5)

    # ------------------------------------------------------------------ #
    #  Core logic                                                          #
    # ------------------------------------------------------------------ #

    def update_bin_state(self, bin_id, percentage):
        """
        Update fill level for a bin, classify its status,
        emit an alert beep on new threshold crossings,
        recalculate the optimized route, and push a UI update.
        """
        with self._lock:
            data = self.bins[bin_id]
            prev_status = data["status"]
            data["percentage"] = percentage

            if percentage >= 90:
                data["status"] = "CRITICAL"
                data["priority"] = True
                if prev_status != "CRITICAL":
                    logging.warning("CRITICAL: %s is %d%% full!", bin_id, percentage)
                    beep(2000, 100)
            elif percentage >= 75:
                data["status"] = "WARNING"
                data["priority"] = True
                if prev_status == "SAFE":
                    logging.info("WARNING: %s reached %d%%.", bin_id, percentage)
                    beep(1200, 200)
            else:
                data["status"] = "SAFE"
                data["priority"] = False

            route = self.calculate_route()

        # Call UI callback outside the lock to avoid blocking serial reads
        if self.ui_callback:
            self.ui_callback(self.bins, route)

    def calculate_route(self):
        """
        Greedy nearest-neighbour TSP approximation.

        Starting from the DEPOT, repeatedly pick the closest un-visited
        priority bin. Simple O(n²) algorithm — fast enough for ≤20 bins
        and gives a good-enough route for a hackathon MVP.

        Returns: ordered list of bin IDs (empty if no bins need collection).
        """
        unvisited = [b_id for b_id, d in self.bins.items() if d["priority"]]
        if not unvisited:
            return []

        route = []
        current = self.DEPOT

        while unvisited:
            nearest = min(
                unvisited,
                key=lambda b: math.hypot(
                    self.bins[b]["coords"][0] - current[0],
                    self.bins[b]["coords"][1] - current[1],
                ),
            )
            route.append(nearest)
            current = self.bins[nearest]["coords"]
            unvisited.remove(nearest)

        return route

    def total_route_distance_km(self, route):
        """
        Estimate total truck travel distance in kilometres using the Haversine formula.
        Includes the return trip back to DEPOT.
        """
        def haversine(a, b):
            R = 6371
            lat1, lon1 = map(math.radians, a)
            lat2, lon2 = map(math.radians, b)
            dlat, dlon = lat2 - lat1, lon2 - lon1
            h = (math.sin(dlat / 2) ** 2
                 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2)
            return 2 * R * math.asin(math.sqrt(h))

        if not route:
            return 0.0

        waypoints = (
            [self.DEPOT]
            + [self.bins[b]["coords"] for b in route]
            + [self.DEPOT]
        )
        return round(
            sum(haversine(waypoints[i], waypoints[i + 1]) for i in range(len(waypoints) - 1)),
            2,
        )