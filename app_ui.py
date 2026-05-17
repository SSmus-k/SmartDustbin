import tkinter as tk
from tkinter import ttk
import tkintermapview
from engine_backend import SmartCityEngine


# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
BG_ROOT   = "#0B1120"
BG_PANEL  = "#111827"
BG_CARD   = "#1E2A3A"
BG_CARD2  = "#162032"
BG_HEADER = "#0F1A2B"

FG_PRIMARY = "#E2E8F0"
FG_MUTED   = "#64748B"
FG_ACCENT  = "#38BDF8"

C_SAFE  = "#10B981"
C_WARN  = "#F59E0B"
C_CRIT  = "#EF4444"
C_DEPOT = "#38BDF8"

BORDER = "#1E3A5F"


def status_color(status: str) -> str:
    return {"SAFE": C_SAFE, "WARNING": C_WARN, "CRITICAL": C_CRIT}.get(status, FG_MUTED)


# ---------------------------------------------------------------------------
# BinCard — one persistent card per bin, updated in place (no flicker)
# ---------------------------------------------------------------------------
class BinCard:
    """
    A single bin's card widget. Built once during startup, then `.update()`
    is called on every data tick. Nothing is destroyed or recreated —
    only label text and colours change, which Tkinter handles without redrawing
    the whole panel.
    """

    def __init__(self, parent: tk.Frame, b_id: str, label: str):
        self.b_id = b_id

        # Outer card frame — fixed height, never recreated
        self.frame = tk.Frame(parent, bg=BG_CARD, height=72)
        self.frame.pack(fill="x", pady=3, padx=2)
        self.frame.pack_propagate(False)

        # Left colour accent bar
        self.accent = tk.Frame(self.frame, bg=C_SAFE, width=6)
        self.accent.pack(side="left", fill="y")

        # Centre info block
        info = tk.Frame(self.frame, bg=BG_CARD)
        info.pack(side="left", fill="both", expand=True, padx=10, pady=8)

        self.lbl_id = tk.Label(
            info, text=b_id, font=("Courier New", 10, "bold"),
            fg=FG_PRIMARY, bg=BG_CARD, anchor="w",
        )
        self.lbl_id.pack(anchor="w")

        self.lbl_location = tk.Label(
            info, text=label, font=("Helvetica", 8),
            fg=FG_MUTED, bg=BG_CARD, anchor="w",
        )
        self.lbl_location.pack(anchor="w")

        # Progress bar: fixed-height track + fill bar on top via .place()
        self.bar_track = tk.Frame(info, bg=BG_CARD2, height=4)
        self.bar_track.pack(fill="x", pady=(4, 0))

        self.bar_fill = tk.Frame(self.bar_track, bg=C_SAFE, height=4)
        self.bar_fill.place(x=0, y=0, relwidth=0.0)   # relwidth drives the fill %

        # Right side: percentage + status badge
        right_block = tk.Frame(self.frame, bg=BG_CARD)
        right_block.pack(side="right", padx=14, pady=8)

        self.lbl_pct = tk.Label(
            right_block, text="0%", font=("Courier New", 14, "bold"),
            fg=C_SAFE, bg=BG_CARD,
        )
        self.lbl_pct.pack(anchor="e")

        self.lbl_status = tk.Label(
            right_block, text="SAFE", font=("Courier New", 8, "bold"),
            fg=C_SAFE, bg=BG_CARD,
        )
        self.lbl_status.pack(anchor="e")

    def update(self, pct: int, status: str):
        """
        Update colours, percentage text, and progress bar width.
        No widget is created or destroyed — only .config() calls,
        which Tkinter batches into a single redraw.
        """
        color = status_color(status)

        self.accent.config(bg=color)
        self.bar_fill.config(bg=color)
        self.bar_fill.place(relwidth=pct / 100)   # 0.0 → 1.0 drives fill width

        self.lbl_pct.config(text=f"{pct}%", fg=color)
        self.lbl_status.config(text=status, fg=color)


# ---------------------------------------------------------------------------
# Main dashboard
# ---------------------------------------------------------------------------
class SmartCityDashboard:
    """
    Layout:
    ┌──────────────────────────────────────────────────────────┐
    │  Header bar (title + live clock + connection status)     │
    ├──────────────────┬───────────────────────────────────────┤
    │  Left panel      │  Right panel                          │
    │  ─ Stats strip   │  ─ Live map (tkintermapview)          │
    │  ─ Bin cards     │  ─ Route info bar                     │
    │  ─ Alert log     │                                        │
    └──────────────────┴───────────────────────────────────────┘
    """

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Nagarik Sewa — Smart Waste Monitor")
        self.root.geometry("1200x700")
        self.root.configure(bg=BG_ROOT)
        self.root.minsize(900, 580)

        # Persistent per-bin UI references — built once, updated in place
        self._bin_cards: dict[str, BinCard] = {}
        self._bin_markers: dict[str, object] = {}   # tkintermapview marker objects

        self.path_line = None
        self.engine = None
        self._alert_log: list[str] = []
        self._last_route: list[str] = []   # track route changes to avoid path flicker

        self._build_ui()
        self.root.after(100, self._start_engine)

    # ------------------------------------------------------------------ #
    #  UI construction                                                     #
    # ------------------------------------------------------------------ #

    def _build_ui(self):
        self._build_header()
        body = tk.Frame(self.root, bg=BG_ROOT)
        body.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._build_left(body)
        self._build_right(body)

    def _build_header(self):
        header = tk.Frame(self.root, bg=BG_HEADER, height=52)
        header.pack(fill="x")
        header.pack_propagate(False)

        tk.Label(
            header, text="◈  NAGARIK SEWA",
            font=("Courier New", 13, "bold"), fg=FG_ACCENT, bg=BG_HEADER,
        ).pack(side="left", padx=20)

        tk.Label(
            header, text="Smart Waste Management System · Lalitpur Municipal",
            font=("Helvetica", 9), fg=FG_MUTED, bg=BG_HEADER,
        ).pack(side="left")

        self.clock_lbl = tk.Label(
            header, text="", font=("Courier New", 10), fg=FG_MUTED, bg=BG_HEADER,
        )
        self.clock_lbl.pack(side="right", padx=20)
        self._tick_clock()

        self.conn_lbl = tk.Label(
            header, text="● CONNECTING",
            font=("Courier New", 9, "bold"), fg=C_WARN, bg=BG_HEADER,
        )
        self.conn_lbl.pack(side="right", padx=8)

    def _build_left(self, parent):
        left = tk.Frame(parent, bg=BG_PANEL, width=380)
        left.pack(side="left", fill="both", padx=(0, 8), pady=8)
        left.pack_propagate(False)

        # Stats strip
        stats_frame = tk.Frame(left, bg=BG_PANEL)
        stats_frame.pack(fill="x", padx=12, pady=(12, 8))
        self.stat_total = self._stat_card(stats_frame, "TOTAL BINS", "—")
        self.stat_crit  = self._stat_card(stats_frame, "CRITICAL", "0", C_CRIT)
        self.stat_warn  = self._stat_card(stats_frame, "WARNING",  "0", C_WARN)
        self.stat_safe  = self._stat_card(stats_frame, "SAFE",     "0", C_SAFE)

        tk.Label(
            left, text="BIN STATUS", font=("Courier New", 9, "bold"),
            fg=FG_MUTED, bg=BG_PANEL,
        ).pack(anchor="w", padx=14, pady=(4, 2))
        tk.Frame(left, bg=BORDER, height=1).pack(fill="x", padx=14)

        # Scrollable cards area
        cards_outer = tk.Frame(left, bg=BG_PANEL)
        cards_outer.pack(fill="both", expand=True, padx=12, pady=6)

        self._canvas = tk.Canvas(cards_outer, bg=BG_PANEL, highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(cards_outer, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        self._canvas.pack(side="left", fill="both", expand=True)

        self.cards_frame = tk.Frame(self._canvas, bg=BG_PANEL)
        self._cards_window = self._canvas.create_window(
            (0, 0), window=self.cards_frame, anchor="nw"
        )

        self._canvas.bind(
            "<Configure>",
            lambda e: self._canvas.itemconfig(self._cards_window, width=e.width),
        )
        self.cards_frame.bind(
            "<Configure>",
            lambda e: self._canvas.configure(scrollregion=self._canvas.bbox("all")),
        )
        self._canvas.bind_all(
            "<MouseWheel>",
            lambda e: self._canvas.yview_scroll(-1 * (e.delta // 120), "units"),
        )

        # Alert log
        tk.Label(
            left, text="RECENT ALERTS", font=("Courier New", 9, "bold"),
            fg=FG_MUTED, bg=BG_PANEL,
        ).pack(anchor="w", padx=14, pady=(6, 2))
        tk.Frame(left, bg=BORDER, height=1).pack(fill="x", padx=14)

        log_outer = tk.Frame(left, bg=BG_CARD2, height=90)
        log_outer.pack(fill="x", padx=12, pady=(4, 10))
        log_outer.pack_propagate(False)

        self.alert_text = tk.Text(
            log_outer, bg=BG_CARD2, fg=C_WARN, font=("Courier New", 8),
            state="disabled", wrap="word", bd=0, highlightthickness=0,
            relief="flat", padx=6, pady=4,
        )
        self.alert_text.pack(fill="both", expand=True)

    def _build_right(self, parent):
        right = tk.Frame(parent, bg=BG_PANEL)
        right.pack(side="right", fill="both", expand=True, pady=8)

        tk.Label(
            right, text="LIVE REGIONAL MAP  ·  OpenStreetMap tiles",
            font=("Courier New", 9, "bold"), fg=FG_MUTED, bg=BG_PANEL,
        ).pack(anchor="w", padx=12, pady=(10, 4))

        self.map_widget = tkintermapview.TkinterMapView(
            right, width=750, height=520, corner_radius=8,
        )
        self.map_widget.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        self.map_widget.set_position(*SmartCityEngine.DEPOT)
        self.map_widget.set_zoom(14)
        self.map_widget.set_tile_server(
            "https://a.tile.openstreetmap.org/{z}/{x}/{y}.png", max_zoom=19,
        )

        # Depot marker — permanent, created once
        self.map_widget.set_marker(
            *SmartCityEngine.DEPOT,
            text="DEPOT HQ",
            marker_color_circle=C_DEPOT,
            marker_color_outside=C_DEPOT,
            text_color=C_DEPOT,
        )

        route_bar = tk.Frame(right, bg=BG_HEADER, height=32)
        route_bar.pack(fill="x", padx=12, pady=(0, 4))
        route_bar.pack_propagate(False)

        self.route_label = tk.Label(
            route_bar,
            text="Pathfinder: idle — waiting for sensor data",
            font=("Courier New", 9, "bold"), fg=C_SAFE, bg=BG_HEADER, anchor="w",
        )
        self.route_label.pack(fill="x", padx=10, pady=6)

    def _stat_card(self, parent, label_text, value_text, color=FG_PRIMARY):
        frame = tk.Frame(parent, bg=BG_CARD, padx=10, pady=8)
        frame.pack(side="left", expand=True, fill="x", padx=3)
        tk.Label(
            frame, text=label_text, font=("Courier New", 7, "bold"),
            fg=FG_MUTED, bg=BG_CARD,
        ).pack(anchor="w")
        val_lbl = tk.Label(
            frame, text=value_text, font=("Courier New", 16, "bold"),
            fg=color, bg=BG_CARD,
        )
        val_lbl.pack(anchor="w")
        return val_lbl

    # ------------------------------------------------------------------ #
    #  Clock                                                               #
    # ------------------------------------------------------------------ #

    def _tick_clock(self):
        import datetime
        self.clock_lbl.config(
            text=datetime.datetime.now().strftime("%H:%M:%S  %d %b %Y")
        )
        self.root.after(1000, self._tick_clock)

    # ------------------------------------------------------------------ #
    #  Engine startup                                                      #
    # ------------------------------------------------------------------ #

    def _start_engine(self):
        self.engine = SmartCityEngine(
            port="COM4", b_rate=9600, ui_callback=self._safe_sync,
        )
        self.engine.start()
        self.conn_lbl.config(text="● LIVE", fg=C_SAFE)

        # Build one BinCard and one map marker per bin — done once here,
        # never recreated again. sync_dashboard only calls .update() on them.
        for b_id, data in self.engine.bins.items():
            card = BinCard(self.cards_frame, b_id, data["label"])
            self._bin_cards[b_id] = card

            marker = self.map_widget.set_marker(
                data["coords"][0],
                data["coords"][1],
                text=f"{b_id} · 0%",
                marker_color_circle=C_SAFE,
                marker_color_outside=C_SAFE,
                text_color=C_SAFE,
            )
            self._bin_markers[b_id] = marker

        self.stat_total.config(text=str(len(self.engine.bins)))

    def _safe_sync(self, bins_data, optimized_route):
        """Schedule the UI update on the Tk main thread (engine runs on a bg thread)."""
        self.root.after(0, lambda: self.sync_dashboard(bins_data, optimized_route))

    # ------------------------------------------------------------------ #
    #  Dashboard update — NO destroy/recreate, only .config() calls       #
    # ------------------------------------------------------------------ #

    def sync_dashboard(self, bins_data: dict, optimized_route: list):
        counts = {"SAFE": 0, "WARNING": 0, "CRITICAL": 0}

        for b_id, data in bins_data.items():
            pct    = data["percentage"]
            status = data["status"]
            color  = status_color(status)
            counts[status] = counts.get(status, 0) + 1

            # Update card in place — no widget creation
            if b_id in self._bin_cards:
                self._bin_cards[b_id].update(pct, status)

            # Update marker label + colour in place
            if b_id in self._bin_markers:
                m = self._bin_markers[b_id]
                m.set_text(f"{b_id} · {pct}%")
                m.change_icon(
                    marker_color_circle=color,
                    marker_color_outside=color,
                    text_color=color,
                )

            # Alert log (deduplicated)
            if status == "CRITICAL":
                self._log_alert(f"[CRITICAL] {b_id} ({data.get('label', b_id)}) → {pct}% full")
            elif status == "WARNING":
                self._log_alert(f"[WARNING]  {b_id} ({data.get('label', b_id)}) → {pct}% full")

        # Stats strip
        self.stat_crit.config(text=str(counts.get("CRITICAL", 0)))
        self.stat_warn.config(text=str(counts.get("WARNING", 0)))
        self.stat_safe.config(text=str(counts.get("SAFE", 0)))

        # Route path — only redraw when the route actually changes
        if optimized_route != self._last_route:
            self._last_route = optimized_route[:]

            if self.path_line:
                self.path_line.delete()
                self.path_line = None

            if optimized_route:
                gps_path = (
                    [self.engine.DEPOT]
                    + [bins_data[b]["coords"] for b in optimized_route]
                    + [self.engine.DEPOT]
                )
                self.path_line = self.map_widget.set_path(
                    gps_path, color="#F43F5E", width=4,
                )

        if optimized_route:
            dist_km = self.engine.total_route_distance_km(optimized_route)
            self.route_label.config(
                text=f"ROUTE: DEPOT → {' → '.join(optimized_route)} → DEPOT   [{dist_km} km]",
                fg=C_CRIT,
            )
        else:
            self.route_label.config(
                text="✓ All bins nominal — no collection required",
                fg=C_SAFE,
            )

    # ------------------------------------------------------------------ #
    #  Alert log                                                           #
    # ------------------------------------------------------------------ #

    def _log_alert(self, message: str):
        import datetime
        ts   = datetime.datetime.now().strftime("%H:%M:%S")
        line = f"{ts}  {message}"

        if self._alert_log and self._alert_log[-1].endswith(message):
            return   # Don't spam identical consecutive alerts

        self._alert_log.append(line)
        if len(self._alert_log) > 20:
            self._alert_log.pop(0)

        self.alert_text.config(state="normal")
        self.alert_text.delete("1.0", "end")
        self.alert_text.insert("end", "\n".join(self._alert_log))
        self.alert_text.see("end")
        self.alert_text.config(state="disabled")

    # ------------------------------------------------------------------ #
    #  Shutdown                                                            #
    # ------------------------------------------------------------------ #

    def shutdown(self):
        if self.engine:
            self.engine.stop()
        self.root.destroy()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    root = tk.Tk()
    app = SmartCityDashboard(root)
    root.protocol("WM_DELETE_WINDOW", app.shutdown)
    root.mainloop()