"""Headless state, metrics and static regression tests for the widget daemon."""
import datetime as dt
import os
import runpy
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / ".local/bin/s10-widgets"), run_name="s10_widgets")
load, save = module["load_state"], module["save_state"]
G = load.__globals__


def fake_supply(root, name, **files):
    d = Path(root) / name
    d.mkdir()
    for key, value in files.items():
        (d / key).write_text(f"{value}\n")


class StateTests(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data" / "layout.json"
            with patch.dict(G, STATE=path):
                self.assertIn("clock", load()[0])
                save({"clock": {"x": 0.7, "y": 0.25}}, "hello", True)
                self.assertEqual(load(), ({"clock": {"x": 0.7, "y": 0.25}}, "hello", True))
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                path.write_text('{"widgets":{"clock":{"x":50,"y":-2},"unknown":{}}}')
                self.assertEqual(load()[0], {"clock": {"x": 1.0, "y": 0.0}})
                path.write_text("not-json")
                self.assertIn("clock", load()[0])

    def test_prefs_roundtrip_and_clamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "layout.json"
            with patch.dict(G, STATE=path):
                self.assertEqual(module["load_prefs"](), module["DEFAULT_PREFS"])
                save({}, "", False, {"opacity": .4, "accent": "rose", "hours24": False})
                self.assertEqual(module["load_prefs"](), {"opacity": .4, "accent": "rose", "hours24": False})
                save({}, "", False)  # prefs are preserved when not passed
                self.assertEqual(module["load_prefs"]()["accent"], "rose")
                path.write_text('{"prefs":{"opacity":7,"accent":"nope"}}')
                prefs = module["load_prefs"]()
                self.assertEqual((prefs["opacity"], prefs["accent"]), (.95, "mint"))


class MetricTests(unittest.TestCase):
    def test_metrics(self):
        total, idle = module["cpu_snapshot"]()
        self.assertGreater(total, 0)
        self.assertLessEqual(idle, total)
        self.assertGreaterEqual(module["memory"](), 0)
        self.assertLessEqual(module["memory"](), 1)

    def test_catalog(self):
        specs = module["SPECS"]
        self.assertGreaterEqual(len(specs), 16)
        for key in ("clock", "system", "calendar", "battery", "media", "search", "storage", "note"):
            self.assertIn(key, specs)
        for spec in specs.values():
            self.assertIn(spec.cat, module["CATEGORIES"])
            self.assertGreater(spec.w, 100)
            self.assertGreater(spec.h, 60)
            self.assertGreaterEqual(spec.every, 1)
        self.assertEqual(module["clamp"](-1), 0)
        self.assertEqual(module["clamp"](9), 1)
    def test_formatters(self):
        self.assertEqual(module["fmt_hm"](3.2), "3h 12m")
        self.assertEqual(module["fmt_hm"](.5), "30m")
        self.assertEqual(module["fmt_rate"](512), "512 B/s")
        self.assertEqual(module["fmt_rate"](1536), "1.5 KB/s")
        self.assertEqual(module["fmt_rate"](5 * 2**20), "5.0 MB/s")
        self.assertEqual(module["fmt_uptime"](90061), "1d 1h")
        self.assertEqual(module["fmt_uptime"](3720), "1h 02m")
        moment = dt.datetime(2026, 12, 20, 9, 5)
        self.assertEqual(module["fmt_time"](moment, True), "09:05")
        self.assertEqual(module["fmt_time"](moment, False), "9:05 AM")

    def test_stat_parsing_handles_odd_names(self):
        raw = "42 (we ird) name) S 1 2 3 4 5 6 7 8 9 10 111 222 0 0 20 0 1 0 5 100 50"
        self.assertEqual(module["parse_stat"](raw), ("we ird) name", 333))

    def test_weather_codes(self):
        self.assertEqual(module["wmo"](0, 1), ("Clear", "☀"))
        self.assertEqual(module["wmo"](0, 0)[0], "Clear night")
        self.assertEqual(module["wmo"](95)[1], "⚡")
        self.assertEqual(module["wmo"](12345)[0], "Unknown")

    def test_quote_split(self):
        self.assertEqual(module["split_quote"]("“Hard work beats talent.” — Tim Notke"), ("Hard work beats talent.", "Tim Notke"))
        self.assertEqual(module["split_quote"]("No author here"), ("No author here", ""))


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        G["_RATE"].clear()

    def info(self):
        with patch.dict(G, PS_ROOT=self.root):
            return module["power_info"]()

    def test_plugged_in_near_full_is_not_reported_as_not_charging(self):
        fake_supply(self.root, "ACAD", type="Mains", online=1)
        fake_supply(self.root, "BAT1", type="Battery", status="Not charging", capacity=96)
        info = self.info()
        self.assertEqual((info["label"], info["charge"], info["ac"]), ("Plugged in", 96, True))

    def test_charge_limit_eta_and_label(self):
        G["_RATE"].clear()
        fake_supply(self.root, "ACAD", type="Mains", online=1)
        fake_supply(self.root, "BAT1", type="Battery", status="Charging", capacity=50,
                    energy_now=30_000_000, energy_full=60_000_000, power_now=12_000_000,
                    charge_control_end_threshold=80)
        self.assertEqual(self.info()["eta"], "1h 30m to 80%")   # (48 - 30) Wh / 12 W

    def test_held_at_limit(self):
        fake_supply(self.root, "ACAD", type="Mains", online=1)
        fake_supply(self.root, "BAT1", type="Battery", status="Not charging", capacity=80,
                    charge_control_end_threshold=80)
        self.assertEqual(self.info()["label"], "Held at 80%")

    def test_watts_from_current_and_voltage(self):
        G["_RATE"].clear()
        fake_supply(self.root, "BAT1", type="Battery", status="Discharging", capacity=60,
                    charge_now=3_000_000, charge_full=4_000_000, current_now=1_500_000, voltage_now=12_000_000)
        info = self.info()
        self.assertAlmostEqual(info["watts"], 18.0)
        self.assertEqual(info["eta"], "2h 00m left")

    def test_rate_is_smoothed(self):
        G["_RATE"].clear()
        smooth = module["smooth_rate"]
        smooth("B", "Discharging", 10)
        self.assertAlmostEqual(smooth("B", "Discharging", 20), 13.0)
        self.assertEqual(smooth("B", "Charging", 40), 40)       # status change resets

    def test_charging_and_eta(self):
        fake_supply(self.root, "ACAD", type="Mains", online=1)
        fake_supply(self.root, "BAT1", type="Battery", status="Charging", capacity=50,
                    energy_now=40_000_000, energy_full=80_000_000, energy_full_design=90_000_000, power_now=20_000_000)
        info = self.info()
        self.assertEqual(info["label"], "Charging")
        self.assertEqual(info["eta"], "2h 00m to full")
        self.assertEqual(info["health"], 89)
        self.assertAlmostEqual(info["watts"], 20.0)

    def test_discharging(self):
        fake_supply(self.root, "ACAD", type="Mains", online=0)
        fake_supply(self.root, "BAT1", type="Battery", status="Discharging", capacity=60,
                    energy_now=30_000_000, energy_full=50_000_000, power_now=10_000_000)
        info = self.info()
        self.assertEqual((info["label"], info["eta"]), ("On battery", "3h 00m left"))

    def test_full_and_unplugged_idle(self):
        fake_supply(self.root, "ACAD", type="Mains", online=1)
        fake_supply(self.root, "BAT1", type="Battery", status="Full", capacity=100)
        self.assertEqual(self.info()["label"], "Fully charged")

    def test_peripheral_batteries_are_ignored(self):
        fake_supply(self.root, "hidpp_battery_0", type="Battery", scope="Device", status="Discharging", capacity=12)
        self.assertIsNone(self.info())
        fake_supply(self.root, "BAT1", type="Battery", status="Discharging", capacity=70)
        self.assertEqual(self.info()["charge"], 70)

    def test_no_battery(self):
        self.assertIsNone(self.info())


class GpuTests(unittest.TestCase):
    def test_sleeping_gpu_is_never_woken(self):
        with tempfile.TemporaryDirectory() as tmp:
            dev = Path(tmp) / "0000:01:00.0"
            (dev / "power").mkdir(parents=True)
            (dev / "vendor").write_text("0x10de\n")
            (dev / "class").write_text("0x030200\n")
            (dev / "power/runtime_status").write_text("suspended\n")
            with patch.dict(G, PCI_ROOT=Path(tmp)), patch("subprocess.run", side_effect=AssertionError("woke GPU")):
                self.assertEqual(module["gpu_status"](query=True), {"awake": False})
                (dev / "power/runtime_status").write_text("active\n")
                self.assertEqual(module["gpu_status"](query=False), {"awake": True})


class PlacementTests(unittest.TestCase):
    def test_place_unplace_roundtrip_at_any_resolution(self):
        for width, height in ((1920, 1080), (2560, 1440), (1366, 768), (3840, 2160)):
            pos = module["unplace"](400, 300, width, height)
            self.assertEqual(module["place"](pos, (270, 116), width, height), (400, 300))

    def test_cards_are_clamped_on_screen_and_below_the_bar(self):
        place = module["place"]
        self.assertEqual(place({"x": 0, "y": 0}, (270, 116), 1920, 1080), (24, 66))
        x, y = place({"x": 1, "y": 1}, (270, 116), 1920, 1080)
        self.assertEqual((x, y), (1920 - 270 - 24, 1080 - 116 - 24))
        x, y = place({"x": .9, "y": .9}, (270, 116), 800, 600)  # tiny screen: still never off-screen
        self.assertLessEqual(x + 270, 800)
        self.assertLessEqual(y + 116, 600)

    def test_legacy_layouts_land_on_the_same_pixel(self):
        old = {"x": .025, "y": .035}
        size = (270, 116)
        legacy_px = (round(12 + .025 * (1920 - 270 - 24)), round(48 + .035 * (1080 - 116 - 64)))
        new = module["legacy_to_pos"](old, size, 1920, 1080)
        px = module["place"](new, size, 1920, 1080)
        self.assertLessEqual(abs(px[0] - legacy_px[0]), 1)
        self.assertLessEqual(abs(px[1] - legacy_px[1]), 1)

    def test_snap_aligns_edges_centres_and_gaps(self):
        snap = module["snap_position"]
        other = (100, 200, 270, 116)
        x, y, gx, gy = snap(104, 505, (270, 116), 1920, 1080, [other])
        self.assertEqual((x, gx), (100, 100))            # left edges line up
        x, y, gx, gy = snap(100 + 270 + 14, 300, (200, 100), 1920, 1080, [other])
        self.assertEqual(x, 100 + 270 + 12)               # 12 px gap beside the other card
        x, y, gx, gy = snap(1920 / 2 - 135 + 5, 400, (270, 116), 1920, 1080, [])
        self.assertEqual((x, gx), (1920 / 2 - 135, 1920 / 2))  # centred on the screen
        x, y, gx, gy = snap(700, 600, (270, 116), 1920, 1080, [other])
        self.assertEqual((x, y, gx, gy), (700, 600, None, None))  # far from everything: untouched

    def test_free_slot_never_overlaps(self):
        geom = SimpleNamespace(width=1920, height=1080)
        size_of = lambda k: (module["SPECS"][k].w, module["SPECS"][k].h)
        app = SimpleNamespace(widgets={"clock": {"x": .027, "y": .074}}, size_of=size_of)
        with patch.dict(G, monitor_geom=lambda: geom):
            for key in ("system", "analog", "weather", "net", "battery", "calendar", "world"):
                slot = module["Widgets"].free_slot(app, key)
                w, h = size_of(key)
                x, y = module["place"](slot, (w, h), geom.width, geom.height)
                for k, p in app.widgets.items():
                    tw, th = size_of(k)
                    tx, ty = module["place"](p, (tw, th), geom.width, geom.height)
                    self.assertTrue(x + w <= tx or tx + tw <= x or y + h <= ty or ty + th <= y, f"{key} overlaps {k}")
                app.widgets[key] = slot




class SchedulerTests(unittest.TestCase):
    def test_clocks_tick_every_second_others_keep_rates(self):
        specs = module["SPECS"]
        for key in ("clock", "flow", "analog", "world"):
            self.assertEqual(specs[key].every, 1)
        self.assertEqual(specs["battery"].every, 5)
        self.assertEqual(specs["system"].every, 2)         # same averaging window as the bar
        self.assertEqual(specs["storage"].every, 60)


class AutosplitTests(unittest.TestCase):
    def run_autosplit(self, script_events, seconds=1.0):
        """Run niri-autosplit against a fake niri socket; return the actions it asked for, in order."""
        import json, os, socket, subprocess, sys, threading, time
        actions = []
        with tempfile.TemporaryDirectory() as tmp:
            srv = socket.socket(socket.AF_UNIX)
            srv.bind(f"{tmp}/niri.sock")
            srv.listen(16)
            def stream(conn):
                for pause, events in script_events:
                    time.sleep(pause)
                    conn.sendall("".join(json.dumps(e) + "\n" for e in events).encode())
            def serve():
                while True:
                    try:
                        conn, _ = srv.accept()
                    except OSError:
                        return
                    req = json.loads(conn.makefile("rb").readline())
                    if req == "EventStream":
                        threading.Thread(target=stream, args=(conn,), daemon=True).start()
                        continue
                    ok = "Handled"
                    if req == "Outputs":
                        ok = {"Outputs": {"eDP-1": {"logical": {"width": 1920}}}}
                    elif req == "Workspaces":
                        ok = {"Workspaces": [{"id": 1, "output": "eDP-1"}]}
                    else:
                        (kind, a), = req["Action"].items()
                        actions.append((kind, a["id"]) + ((a["change"]["SetProportion"],) if "change" in a else ()))
                    conn.sendall(json.dumps({"Ok": ok}).encode() + b"\n")
                    conn.close()
            threading.Thread(target=serve, daemon=True).start()
            script = Path(__file__).resolve().parents[1] / ".local/bin/niri-autosplit"
            try:
                subprocess.run([sys.executable, str(script)], timeout=seconds,
                               env=dict(os.environ, NIRI_SOCKET=f"{tmp}/niri.sock"))
            except subprocess.TimeoutExpired:
                pass
            srv.close()
        return actions

    @staticmethod
    def win(i, col, width, focused=False):
        return {"id": i, "workspace_id": 1, "is_floating": False, "is_focused": focused,
                "layout": {"pos_in_scrolling_layout": [col, 1], "tile_size": [width, 1000]}}

    def test_pair_slides_in_as_one_movement(self):
        full, half = 1888, 936
        actions = self.run_autosplit([
            (0, [{"WindowsChanged": {"windows": [self.win(1, 1, full, True)]}}]),
            (.2, [{"WindowOpenedOrChanged": {"window": self.win(2, 2, full, True)}},
                  {"WindowFocusChanged": {"id": 2}}]),
            (.05, [{"WindowFocusChanged": {"id": 1}}]),
            (.05, [{"WindowLayoutsChanged": {"changes": [[1, self.win(1, 1, half)["layout"]],
                                                         [2, self.win(2, 2, half)["layout"]]]}}])])
        # hold the view and halve both together; hand focus over only after that
        self.assertEqual(set(actions[:3]), {("FocusWindow", 1), ("SetWindowWidth", 1, 50.0), ("SetWindowWidth", 2, 50.0)})
        self.assertEqual(actions[3:], [("FocusWindow", 1), ("FocusWindow", 2)])

    def test_right_sized_windows_are_left_alone(self):
        actions = self.run_autosplit([
            (0, [{"WindowsChanged": {"windows": [self.win(1, 1, 936), self.win(2, 2, 936, True)]}}]),
            (.3, [{"WindowOpenedOrChanged": {"window": self.win(3, 3, 1888, True)}}])])
        self.assertEqual([a for a in actions if a[0] == "SetWindowWidth"], [])
        self.assertNotIn(("FocusWindow", 3), actions)

    def test_moving_on_during_a_hold_is_respected(self):
        actions = self.run_autosplit([
            (0, [{"WindowsChanged": {"windows": [self.win(1, 1, 1888, True)]}}]),
            (.2, [{"WindowOpenedOrChanged": {"window": self.win(2, 2, 1888, True)}}]),
            (.05, [{"WindowFocusChanged": {"id": 99}}])], seconds=1.2)
        self.assertNotIn(("FocusWindow", 2), actions)

    def test_scroll_move_and_resize_share_one_spring(self):
        import re
        cfg = (Path(__file__).resolve().parents[1] / ".config/niri/config.kdl").read_text()
        springs = {re.search(name + r" \{\s*(spring [^\n]*)", cfg).group(1)
                   for name in ("horizontal-view-movement", "window-movement", "window-resize")}
        self.assertEqual(len(springs), 1)
        self.assertIn("damping-ratio=1.0", springs.pop())


class PanelTests(unittest.TestCase):
    """Bar panels (s10-panels). None of these need a display."""
    ROOT = Path(__file__).resolve().parents[1]

    @classmethod
    def setUpClass(cls):
        from importlib.machinery import SourceFileLoader
        from importlib.util import module_from_spec, spec_from_loader
        loader = SourceFileLoader("s10_panels", str(cls.ROOT / ".local/bin/s10-panels"))
        cls.p = module_from_spec(spec_from_loader(loader.name, loader))
        loader.exec_module(cls.p)

    def test_wifi_security_names(self):
        kind = self.p.Wifi.security
        self.assertEqual(kind({"RsnFlags": 0x100}), "wpa-psk")
        self.assertEqual(kind({"RsnFlags": 0x500}), "wpa-psk")       # WPA2/WPA3 mixed
        self.assertEqual(kind({"RsnFlags": 0x400}), "sae")
        self.assertEqual(kind({"RsnFlags": 0x200}), "enterprise")
        self.assertEqual(kind({"Flags": 1}), "wep")
        self.assertEqual(kind({"Flags": 0}), "")

    def test_battery_time_respects_charge_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            bat = Path(tmp, "power_supply/BAT1")
            bat.mkdir(parents=True)
            for name, value in {"type": "Battery", "status": "Charging", "capacity": 60, "voltage_now": 16_000_000, "current_now": 2_000_000,
                                "charge_now": 2_400_000, "charge_full": 4_000_000, "charge_full_design": 5_000_000,
                                "charge_control_end_threshold": 80}.items():
                (bat / name).write_text(str(value))
            old, self.p.SYS = self.p.SYS, Path(tmp)
            try:
                info = self.p.battery()
            finally:
                self.p.SYS = old
        self.assertAlmostEqual(info["watts"], 32.0)
        self.assertAlmostEqual(info["left"], .4)                     # (80 % of 4 Ah - 2.4 Ah) / 2 A
        self.assertEqual(info["health"], 80)

    def test_units(self):
        self.assertEqual(self.p.rate(999), "999 B/s")
        self.assertEqual(self.p.rate(12_500), "12 KB/s")
        self.assertEqual(self.p.rate(5_250_000), "5.2 MB/s")
        self.assertEqual(self.p.hours(1.5), "1 h 30 min")

    def test_pairing_is_refused_when_nobody_is_looking(self):
        from types import SimpleNamespace as NS
        answers = []
        reply = NS(return_dbus_error=lambda name, _text: answers.append(name), return_value=lambda *_: answers.append("accepted"))
        args = self.p.GLib.Variant("(ou)", ("/org/bluez/hci0/dev_X", 1234))
        page = NS(rows={"/org/bluez/hci0/dev_X": NS(key="x")}, live=False, asking=None)
        self.p.Bluetooth.request(page, None, None, None, None, "RequestConfirmation", args, reply)
        self.assertEqual(answers, ["org.bluez.Error.Rejected"])

    def test_every_bar_click_starts_something_that_exists(self):
        import json, re
        bar = (self.ROOT / ".config/waybar/config.jsonc").read_text()
        json.loads(bar)
        for name in set(re.findall(r"~/[.]local/bin/([a-z0-9-]+)", bar)):
            self.assertTrue((self.ROOT / ".local/bin" / name).exists(), name)

    def test_power_panel_warns_about_running_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            for pid, comm, cmd in (("10", "python3", b"python3\0/home/x/mtkclient/mtk.py\0r\0system"), ("11", "fish", b"fish\0"), ("12", "pacman", b"pacman\0-Syu")):
                Path(tmp, pid).mkdir()
                Path(tmp, pid, "comm").write_text(comm)
                Path(tmp, pid, "cmdline").write_bytes(cmd)
            self.assertEqual(self.p.load("s10-powerscreen").running_jobs(Path(tmp)), ["a package update", "a phone backup or flash"])

    def test_dangerous_power_actions_need_holding(self):
        holds = {name: hold for _key, name, _icon, _colour, hold, *_rest in self.p.load("s10-powerscreen").CHOICES}
        self.assertEqual(holds, {"Lock": False, "Sleep": False, "Log out": True, "Restart": True, "Power off": True})

    def test_popups_are_solid(self):
        """See-through popups print their text over the text behind them (29 Dec screenshots)."""
        self.assertIn(b".card { background-color: rgb(", self.p.CSS)
        self.assertIn("menu {\n  background: rgb(", (self.ROOT / ".config/waybar/style.css").read_text())
        self.assertIn("--noti-bg-alpha: 1;", (self.ROOT / ".config/swaync/style.css").read_text())

    def test_widget_manager_rule_matches_its_real_window_name(self):
        self.assertIn('match app-id="^s10-widgets$"', (self.ROOT / ".config/niri/config.kdl").read_text())


class LauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from importlib.machinery import SourceFileLoader
        from importlib.util import module_from_spec, spec_from_loader
        loader = SourceFileLoader("s10_launchpad", str(Path(__file__).resolve().parents[1] / ".local/bin/s10-launchpad"))
        cls.m = module_from_spec(spec_from_loader(loader.name, loader))
        loader.exec_module(cls.m)

    def test_sums(self):
        calc = self.m.calculate
        self.assertEqual(calc("12*8+4"), "100")
        self.assertEqual(calc("(2+3)*4/8"), "2.5")
        self.assertEqual(calc("2^10"), "1024")
        self.assertEqual(calc("1,200*2"), "2400")
        self.assertEqual(calc("0.1+0.2"), "0.3")
        for text in ("firefox", "7", "7-zip", "1/0", "2**99999", "__import__('os')", "(1).real", "9" * 80):
            self.assertIsNone(calc(text), text)

    def test_best_match_wins(self):
        names = ["Files", "Firefox", "Profiler", "LibreOffice Writer", "Google Chrome", "Chromium", "Visual Studio Code"]
        best = lambda q: max(names, key=lambda n: self.m.score(q, n))
        self.assertEqual(best("fir"), "Firefox")
        self.assertEqual(best("chr"), "Chromium")
        self.assertEqual(best("vsc"), "Visual Studio Code")
        self.assertEqual(best("writer"), "LibreOffice Writer")
        self.assertEqual(best("ffx"), "Firefox")
        self.assertEqual(self.m.score("zzz", "Firefox"), 0)

    def test_habit_fades(self):
        entry = {"n": 8.0, "t": 0}
        self.assertAlmostEqual(self.m.habit(entry, 864000), 4.0)
        self.assertEqual(self.m.habit(None, 0), 0)

    def test_every_action_runs_something_that_exists(self):
        import re
        root = Path(__file__).resolve().parents[1]
        for name, _icon, _words, command, _about in self.m.ACTIONS:
            for script in re.findall(r"~/[.]local/bin/([a-z0-9-]+)", command):
                self.assertTrue((root / ".local/bin" / script).exists(), f"{name}: {script}")


class SplashTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[1]

    def fake_system(self, tmp, **tools):
        import os, sys
        root = Path(tmp)
        for folder in ("boot", "etc", "bin", "usr/lib/modules/1-arch"):
            (root / folder).mkdir(parents=True)
        (root / "usr/lib/modules/1-arch/pkgbase").write_text("linux\n")
        (root / "etc/mkinitcpio.conf").write_text("HOOKS=(base systemd plymouth)\n")
        (root / "boot/initramfs-linux.img").write_bytes(b"old" * 1000)
        (root / "theme").write_text("before\n")
        good = "printf 'usr/lib/systemd/systemd\\nusr/bin/plymouthd\\nkernel/ext4.ko\\nplymouth/themes/s10/x\\n'"
        for name, body in {"plymouth-set-default-theme": f'[ -n "$1" ] && echo "$1" > {tmp}/theme || cat {tmp}/theme',
                           "mkinitcpio": 'while [ $# -gt 1 ]; do [ "$1" = -g ] && head -c 4000 /dev/zero > "$2"; shift; done',
                           "lsinitcpio": good, "pgrep": "exit 1", **tools}.items():
            (root / "bin" / name).write_text("#!/bin/sh\n" + body + "\n")
            (root / "bin" / name).chmod(0o755)
        return root, dict(os.environ, S10_ROOT=tmp, S10_PY=sys.executable, PATH=f"{tmp}/bin:{os.environ['PATH']}")

    def install(self, **tools):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root, env = self.fake_system(tmp, **tools)
            subprocess.run(["bash", str(self.ROOT / ".local/bin/s10-splash")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return (root / "boot/initramfs-linux.img").read_bytes()[:3], (root / "theme").read_text().strip(), (root / "boot/initramfs-linux.img.s10-old").exists()

    def test_good_image_is_installed_with_a_backup(self):
        self.assertEqual(self.install(), (b"\0\0\0", "s10", True))

    def test_failed_or_incomplete_image_never_replaces_the_working_one(self):
        self.assertEqual(self.install(mkinitcpio="exit 1"), (b"old", "before", False))
        no_disk_driver = """case $1 in *new) printf 'usr/lib/systemd/systemd\\nusr/bin/plymouthd\\nplymouth/themes/s10/x\\n';;
          *) printf 'usr/lib/systemd/systemd\\nusr/bin/plymouthd\\nkernel/ext4.ko\\n';; esac"""
        self.assertEqual(self.install(lsinitcpio=no_disk_driver), (b"old", "before", False))

    def test_script_avoids_plymouth_traps(self):
        """`image` as a variable shows up in the corner; Math.Random() is stuck at 0 on some versions."""
        import re
        code = re.sub(r"#.*", "", (self.ROOT / "system/usr/share/plymouth/themes/s10/s10.script").read_text())
        self.assertIsNone(re.search(r"\bimage\b", code))
        self.assertNotIn("Math.Random", code)
        self.assertEqual(code.count("{"), code.count("}"))

    def test_arrival_is_gentle_and_lands_on_the_clock(self):
        import cairo, re
        from importlib.machinery import SourceFileLoader
        from importlib.util import module_from_spec, spec_from_loader
        loader = SourceFileLoader("s10_drop", str(self.ROOT / ".local/bin/s10-drop"))
        art = module_from_spec(spec_from_loader(loader.name, loader))
        loader.exec_module(art)
        lock = (self.ROOT / ".local/bin/s10-lock-ui").read_text()
        size = int(re.search(r"class Dial.*?SIZE = (\d+)", lock, re.S).group(1))
        render = (self.ROOT / "system/usr/share/plymouth/themes/s10/render.py").read_text()
        self.assertIn(f"RING, BALL, DROP, ORBIT = {size // 2 - 8},", render)                       # same radius as the clock's marks
        sound = (self.ROOT / ".local/bin/s10-sound").read_text()
        self.assertIn(f", {art.LAND}   ", sound)
        scene, levels = art.Scene(960, 540, (780, 220)), []
        for step in range(int(art.LENGTH * 25) + 2):
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 960, 540)
            scene.paint(cairo.Context(surface), step / 25)
            surface.flush()
            part = surface.get_data()[::404]
            levels.append(sum(part) / len(part) / 255)
        self.assertLess(max(abs(b - a) for a, b in zip(levels, levels[1:])), .08)     # brightens, never flashes
        scene.aim(700, 200, art.MOVE - .1)                          # the clock moved before the ring left: exact
        self.assertEqual(scene.home, (700, 200))
        for _ in range(60):                                         # ... and on its way: it catches up before landing
            scene.aim(700, 180, art.MOVE + .1)
        self.assertAlmostEqual(scene.home[1], 180, delta=.5)
        self.assertLess(levels[-1], .001)                           # nothing is left over the lock screen

    def test_every_boot_picture_exists_and_scenes_join_without_a_jump(self):
        import cairo, io, re, zipfile
        theme = self.ROOT / "system/usr/share/plymouth/themes/s10"
        scenes = {name: int(n) for name, n in re.findall(r'scene\("(\w+)", (\d+)\);', (theme / "s10.script").read_text())}
        pack = zipfile.ZipFile(theme / "frames.zip")
        there = set(pack.namelist())
        self.assertEqual({f"boot/{s}-{n}.png" for s, count in scenes.items() for n in range(count)} | {"boot/dot.png"},
                         {name for name in there if name.startswith("boot/")})

        def middle(name):                               # the centre 160 x 160, one byte per pixel
            picture = cairo.ImageSurface.create_from_png(io.BytesIO(pack.read(name)))
            data, stride, edge = bytes(picture.get_data()), picture.get_stride(), (picture.get_width() - 160) // 2
            return b"".join(data[(edge + y) * stride + edge * 4:(edge + y) * stride + (edge + 160) * 4:4] for y in range(160))
        for before, after in (("wake", "split"), ("split", "turn"), ("turn", "turn"), ("turn", "melt"), ("melt", "back"), ("back", "wink"),
                              ("wink", "glance"), ("glance", "wink"), ("sleep", "sleep")):
            a, b = middle(f"boot/{before}-{scenes[before] - 1}.png"), middle(f"boot/{after}-0.png")
            self.assertLess(sum(abs(p - q) for p, q in zip(a, b)) / len(a), 6, f"{before} -> {after}")

    def test_power_menu_hands_over_to_the_shutdown_animation(self):
        """What the power menu shows last is what the boot theme shows first, so switching off is one movement."""
        import cairo, io, math, zipfile
        pack = zipfile.ZipFile(self.ROOT / "system/usr/share/plymouth/themes/s10/frames.zip")

        def power(name):
            data = pack.read(f"power/{name}.raw")
            side, half = math.isqrt(len(data)), 60
            return b"".join(data[(side // 2 + y) * side + side // 2 - half:(side // 2 + y) * side + side // 2 + half] for y in range(-half, half))

        def boot(name):
            picture = cairo.ImageSurface.create_from_png(io.BytesIO(pack.read(f"boot/{name}.png")))
            data, stride, mid, half = bytes(picture.get_data()), picture.get_stride(), picture.get_width() // 2, 60
            return b"".join(data[(mid + y) * stride + (mid - half) * 4:(mid + y) * stride + (mid + half) * 4:4] for y in range(-half, half))
        count = {s: sum(n.startswith(f"power/{s}-") for n in pack.namelist()) for s in ("pearl", "doze", "ready", "split", "turn")}
        self.assertTrue(all(count.values()), count)
        for a, b in ((power(f"doze-{count['doze'] - 1}"), boot("sleep-0")), (power("turn-0"), boot("turn-0")),
                     (power(f"ready-{count['ready'] - 1}"), power("split-0")), (power(f"split-{count['split'] - 1}"), power("turn-0"))):
            self.assertLess(sum(abs(p - q) for p, q in zip(a, b)) / len(a), 5)

    def test_lts_entry_is_never_written(self):
        script = (self.ROOT / ".local/bin/s10-splash").read_text()
        self.assertNotIn("initramfs-linux-lts", script)
        self.assertNotIn("mkinitcpio -P", script)


class SoundTests(unittest.TestCase):
    def test_sounds_are_clean(self):
        """No clipping, no click at either end, and nothing that would make you jump."""
        import subprocess, sys, wave
        from array import array
        script = Path(__file__).resolve().parents[1] / ".local/bin/s10-sound"
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(script), "--make", tmp], check=True)
            for name, limit in (("rise", .46), ("sleep", .51), ("again", .46), ("hold", .23)):
                with wave.open(f"{tmp}/{name}.wav") as f:
                    data = array("h", f.readframes(f.getnframes()))
                self.assertLess(max(map(abs, data)) / 32768, limit)
                self.assertGreater(max(map(abs, data)) / 32768, .1)
                self.assertLess(max(abs(v) for v in [*data[:40], *data[-40:]]), 400)


class MediaAndVolumeTests(unittest.TestCase):
    BIN = Path(__file__).resolve().parents[1] / ".local/bin"

    def load(self, name):
        from importlib.machinery import SourceFileLoader
        from importlib.util import module_from_spec, spec_from_loader
        loader = SourceFileLoader(name.replace("-", "_"), str(self.BIN / name))
        module = module_from_spec(spec_from_loader(loader.name, loader))
        loader.exec_module(module)
        return module

    def test_chat_tab_is_not_music(self):
        choose = self.load("s10-media").choose
        tab, tube = "brave.instance1\tPlaying\tRofi motto configuration fix - Claude\t", "brave.instance2\tPaused\tA song\tA channel\t5\t9\t"
        self.assertIsNone(choose([tab]))
        self.assertEqual(choose([tab, tube])["title"], "A song")
        self.assertEqual(choose([tube, "spotify\tPlaying\tB\tC\t"])["title"], "B")
        self.assertEqual(choose(["mpv\tPlaying\tholiday.mp4\t"])["title"], "holiday.mp4")          # a real player may have no artist
        self.assertIsNone(choose([""]))

    def test_volume_moves_in_round_steps(self):
        text = (self.BIN / "s10-osd").read_text()
        space = {}
        exec("import math\n" + text[text.index("def step_to"):text.index("def panel_light")], space)
        step = space["step_to"]
        self.assertEqual([step(37, "up", 5), step(40, "up", 5), step(98, "up", 5), step(100, "up", 5)], [40, 45, 100, 100])
        self.assertEqual([step(37, "down", 5), step(35, "down", 5), step(3, "down", 5), step(0, "down", 5)], [35, 30, 0, 0])
        self.assertEqual([step(120, "up", 5), step(120, "down", 5), step(100, "boost", 5), step(150, "boost", 5)], [120, 115, 105, 150])

    def test_the_slider_knows_a_headset(self):
        text = (self.BIN / "s10-osd").read_text()
        space = {}
        exec("import re\n" + text[text.index("def on_ears"):text.index("def panel_light")], space)
        sink = "Sink #50\n\tName: {}\n\tProperties:\n\t\tdevice.form_factor = \"{}\"\n\tActive Port: {}\n"
        both = lambda port, form="internal": "pci\n" + sink.format("other", "headset", "analog-output-headphones") + sink.format("pci", form, port)      # noqa: E731
        self.assertTrue(space["on_ears"](both("analog-output-headphones")))
        self.assertFalse(space["on_ears"](both("analog-output-speaker")))
        self.assertTrue(space["on_ears"](both("x", "headset")))
        self.assertFalse(space["on_ears"]("") or space["on_ears"]("gone\n" + sink.format("pci", "headset", "x")))

    def test_every_clock_shows_12_hours(self):
        import re
        for name in ("s10-clockd", "s10-eyes", "s10-dash", "s10-lock-ui", "s10-powerscreen", "s10-panels", "s10-launchpad"):
            self.assertIsNone(re.search(r"strftime\([^)]*%H", (self.BIN / name).read_text()), name)
        self.assertIn('"hours24": False', (self.BIN / "s10-widgets").read_text())


class ClockPillTests(unittest.TestCase):
    BIN = Path(__file__).resolve().parents[1] / ".local/bin"

    def turns(self):
        text = (self.BIN / "s10-eyes").read_text()
        space = {"IDLE": 2.0}
        exec(text[text.index("OUT, IN ="):text.index('turns = Turns(')], space)
        self.stretch = space["Stretch"]
        return space["Turns"]

    def test_pill_settles_quickly_and_the_same_at_any_frame_rate(self):
        self.turns()
        ends = []
        for hz in (60, 144):
            pill, path = self.stretch(78), []
            for _ in range(hz):
                pill.step(150, 1 / hz)
                path.append(pill.now)
            self.assertEqual(path[-1], 150)
            self.assertLess(max(path), 153)                     # hardly any overshoot
            self.assertGreater(path[hz // 4], 140)              # nearly there after a quarter of a second
            ends.append(path[hz // 12 - 1])
        self.assertAlmostEqual(*ends, delta=2.5)

    def test_eyes_and_time_never_overlap(self):
        """Whatever comes in, however uneven the frames: what is shown changes only while nothing is visible."""
        import random
        chance, turns = random.Random(7), self.turns()("eye")
        want, seen = "eye", set()
        for _ in range(20000):
            if chance.random() < .06:
                want = chance.choice(("eye", "time", "date"))
            before, part = turns.shown, turns.part
            dt = chance.choice((.002, .007, .016, .05))
            turns.step(want, dt)
            if turns.shown != before:
                self.assertEqual(turns.part, 0)
                self.assertLessEqual(part, .05 / .12 + .001)
            seen.add(turns.shown)
        self.assertEqual(seen, {"eye", "time", "date"})

    def test_who_is_wanted(self):
        t = self.turns()("eye")
        self.assertEqual([t.wanted(10, 9, 0), t.wanted(10, 7, 0), t.wanted(10, 7, 8)], ["eye", "time", "date"])
        t.click(10)
        self.assertEqual([t.wanted(10.1, 10.05, 0), t.wanted(19, 18.9, 0), t.wanted(21, 9.9, 0), t.wanted(21, 20.9, 0)], ["date", "date", "time", "eye"])


class HandTests(unittest.TestCase):
    """The hand (s10-hand-brain): what it does by itself, what it asks first, what it never does."""

    @classmethod
    def setUpClass(cls):
        from importlib.machinery import SourceFileLoader
        from importlib.util import module_from_spec, spec_from_loader
        loader = SourceFileLoader("s10_hand_brain", str(Path(__file__).resolve().parents[1] / ".local/bin/s10-hand-brain"))
        cls.b = module_from_spec(spec_from_loader(loader.name, loader))
        loader.exec_module(cls.b)

    @staticmethod
    def row(line):
        """'e1 button "Send" [editable] ("click") 10,10,80,30 unbound:repeated' as niri-computer-use gives it in JSON."""
        import re
        ref, role, name, states, actions, place, unbound = re.fullmatch(
            r'(\S+) (\S+) "(.*?)"(?: \[(.*?)\])?(?: \((.*?)\))?(?: ([\d,]+))?(?: unbound:(\S+))?', line).groups()
        box = dict(zip(("x", "y", "width", "height"), map(float, place.split(",")))) if place else None
        found = {"element_ref": None if ref == "-" else ref, "role": role, "name": name, "actions": re.findall(r'"(.*?)"', actions or ""),
                 "states": ["enabled", "sensitive", "showing", "visible", *filter(None, (states or "").split(","))], "layout_box": box, "unmappable": None}
        return {**found, "unbound": unbound} if unbound else found

    def agent(self, answers, elements=(), app="brave", yes=True, title="Page"):
        b, test = self.b, self
        listing = {"window_id": 1, "elements": [self.row(line) for line in elements]}

        class View:
            asked = []

            def confirm(self, text):
                self.asked.append(text)
                return yes

            def ask(self, _text):
                return ""

            def service(self, what, **more):
                test.served.append((what, more))
                return {"lines": 42, "commands": more.get("last")}

            def say(self, *_):
                pass
            hand = tap = ghost = round = clear = say

        class Hand:
            calls = []

            def take(self):
                pass
            polite = take

            def call(self, tool, wait=0, **args):
                self.calls.append((tool, args))
                if tool == "desktop_state":
                    return {"windows": [{"id": 1, "app_id": app, "title": title}], "focused_window": 1}, "", None
                if tool == "elements":
                    test.assertEqual(args["format"], "json")
                    return listing, "", None
                return {"accepted": True, **({"observed": "sent"} if tool == "key" else {})}, "", None

        class Mind:
            can, name, prompts = (), "fake", []

            def ready(self):
                return "fake"

            def ask(self, _system, text, schema, _image=None):
                self.prompts.append(text)
                return {"finished": True, "missing": ""} if schema is b.JUDGE else answers.pop(0)
        View.asked, Hand.calls, Mind.prompts = [], [], []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ran, self.served = [], []
        made = b.Agent(View(), Hand(), Mind(), b.Memory(Path(folder.name) / "memory.json"), run=lambda *a: test.ran.append(a) or True,
                       apps=lambda: [("brave-browser.desktop", "Brave Web Browser", "internet"), ("code-oss.desktop", "Code - OSS", ""), ("org.kde.kcalc.desktop", "KCalc", "math")])
        made.halt.wait = lambda *_: False
        made.eyes = type("Blind", (), {"there": lambda _: False})()
        made.memory.wishes = lambda: ""
        made.windows = lambda: []
        return made

    def test_plain_commands_need_no_ai(self):
        r = self.b.reflexes
        for text, want in {
            "Set the volume to forty percent.": [("volume", "40")], "volume 35%": [("volume", "35")], "please turn the brightness down": [("brightness", "down")],
            "open brave and search for lofi on youtube": [("search", "youtube\nlofi")], "go to workspace 3": [("workspace", "3")],
            "type hello world and press enter": [("type", "hello world\n")], "press control shift t": [("keys", "ctrl+shift+t")], "close this window": [("close", "")],
            "remember that my college is REVA University": [("remember", "my college is REVA University")], "take a screenshot": [("screenshot", "")],
            "open github.com": [("url", "https://github.com")], "play the next song": [("media", "next")], "reply to this mail and say thank you": None,
        }.items():
            self.assertEqual(r(text), want, text)
        self.assertEqual([self.b.number(w) for w in ("7", "forty five", "one hundred", "loud")], [7, 45, 100, None])

    def test_it_finds_the_app_you_mean(self):
        apps = self.agent([]).list_apps()
        self.assertEqual([self.b.best_app(w, apps)[1] for w in ("browser", "calculator", "code")], ["Brave Web Browser", "KCalc", "Code - OSS"])
        self.assertIsNone(self.b.best_app("the second result", apps))
        for said, name in (("claude code", "Claude"), ("telegrem", "Telegram")):
            self.assertEqual(self.b.best_app(said, [("c.desktop", "Claude", ""), ("t.desktop", "Telegram", "")])[1], name)
        self.assertFalse(self.agent([]).possible("app", "second result"))

    def test_listing_is_read_exactly(self):
        found = self.b.parse_elements({"elements": [
            {**self.row('e1 button "x" [focused] ("click" "press") 1210,84,80,32'), "name": 'Say "hi"\u200b\n [now]'},
            self.row('e2 entry "Name" [editable]'), self.row('- label "Total: 42" 5,5,60,20'), self.row('e4 button "Delete" ("click") 1,2,3,4 unbound:repeated'),
            self.row('e5 button "Hidden twin" ("click") unbound:repeated'), self.row('e6 section "Row" ("clickAncestor" "showContextMenu") 0,0,9,9'),
            {**self.row('e7 button "Grey" ("click") 1,1,1,1'), "states": ["enabled", "showing"]}]})
        self.assertEqual([(e["name"], e["can"]) for e in found], [('Say "hi" [now]', True), ("Name", True), ("Total: 42", False), ("Delete", True),
                                                                  ("Hidden twin", False), ("Row", False), ("Grey", True)])
        self.assertEqual((found[0]["box"], found[0]["states"], found[3]["ref"], found[6]["states"]), ((1210, 84, 80, 32), "focused", None, "disabled"))

    def test_twins_are_clicked_where_they_are(self):
        """Two buttons called Reply: the tool refuses the name, so the place counts."""
        agent = self.agent([{"action": "click", "number": 1}, {"action": "done", "text": "ok"}], ('e1 button "Reply" ("click") 100,200,80,40 unbound:repeated',))
        call = agent.hand.call
        agent.hand.call = lambda tool, wait=0, **a: ({"screenshot_ref": "s", "scale": .5, "width": 960, "height": 540}, "", "x") if tool == "screenshot" else call(tool, wait, **a)
        agent.run("answer the second mail there")
        self.assertIn(("click", {"screenshot_ref": "s", "x": 70, "y": 110}), agent.hand.calls)

    def test_things_people_say_in_passing(self):
        """From a list of 136 everyday requests: these were done wrong or not understood."""
        for said, want in {"stop": ("media", "pause"), "stop the music": ("media", "pause"), "resume": ("media", "play"), "skip 10 seconds": ("media", "position 10+"),
                           "go back 10 seconds": ("media", "position 10-"), "rewind a minute": ("media", "position 60-"), "play it from the beginning": ("media", "position 0"),
                           "turn the volume all the way up": ("volume", "100"), "turn the sound back on": ("mute", "0"), "dim the screen": ("brightness", "down 10"),
                           "move this window to the next workspace": ("niri", "move-window-to-workspace-down"), "check my mail": ("url", "https://mail.google.com"),
                           "how much ram is free": ("fact", "ram"), "how much space is left": ("fact", "space"), "whats the date today": ("fact", "date"),
                           "find ram prices on flipkart": ("search", "flipkart\nram prices"), "go to linkedin and search for ai internships": ("search", "linkedin\nai internships"),
                           "connect to wifi": ("desk", "wifi"), "start screen recording": ("desk", "recording"), "stop recording": ("desk", "recording off"),
                           "open the calculator and do 45 times 3": ("sum", "45 × 3 = 135"), "open the latest downloaded file": ("newest", ""), "show me all the numbers": ("numbers", ""),
                           "read this to me": ("read", "read this to me"), "cancel all my reminders": ("timer", "off"), "go back two tabs": ("keys", "ctrl+shift+Tab ctrl+shift+Tab")}.items():
            self.assertEqual(self.b.reflexes(said), [want], said)
        kinds = lambda said: [k for k, _ in self.b.reflexes(said) or []]      # noqa: E731
        self.assertEqual(kinds("paste the terminal output here"), ["copy", "paste"])
        self.assertEqual(kinds("copy the error and ask claude to fix it"), ["copy", "paste", "type"])
        self.assertEqual(kinds("run the last command from claude"), ["handoff"])
        self.assertEqual(self.b.reflexes("how much ram is free and how much space is left"), [("fact", "ram"), ("fact", "space")])
        self.assertEqual(kinds("stop the music and dim the screen"), ["media", "brightness"])
        self.assertTrue(self.b.reflexes("remind me at 6 pm to call amma and send the photos")[0][1].endswith("\ncall amma and send the photos"))
        self.assertEqual(self.b.reflexes("open telegram and open claude side by side"), [("app", "telegram"), ("app", "claude")])
        self.assertTrue(set(v.split()[0] for v in self.b.PANELS.values()) - {"swaync-client", "clipboard"} <= {p.name for p in (Path(__file__).resolve().parents[1] / ".local/bin").iterdir()})

    def test_reminders_by_the_clock(self):
        now = time.mktime((2026, 12, 31, 11, 45, 0, 0, 0, -1))
        real, self.b.time.time = self.b.time.time, lambda: now
        try:
            for said, when, words in (("remind me at 6 pm to call amma", (31, 18, 0), "call amma"), ("remind me tomorrow morning to submit the assignment", (32, 9, 0), "submit the assignment"),
                                      ("wake me up at 7", (32, 7, 0), "Time to get up"), ("remind me at 12 tonight to wish everyone", (32, 0, 0), "wish everyone"),
                                      ("remind me tomorrow to pay the fee at 10 am", (32, 10, 0), "pay the fee"), ("remind me at 5", (31, 17, 0), "Your reminder"),
                                      ("remind me to buy 2 eggs tonight", (31, 21, 0), "buy 2 eggs"), ("remind me to call the bank tomorrow at 5", (32, 17, 0), "call the bank")):
                (kind, value), = self.b.reflexes(said)
                seconds, text = value.split("\n")
                self.assertEqual((kind, now + int(seconds), text), ("timer", time.mktime((2026, 12, when[0], when[1], when[2], 0, 0, 0, -1)), words), said)
            self.assertIsNone(self.b.reflexes("remind me at 25 to eat"))
        finally:
            self.b.time.time = real

    def test_reminders_and_routines_are_kept(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(self.b, "STORE", Path(folder)):
            self.assertEqual(self.b.reminders(), [])
            self.b.reminders([[5, "tea"]])
            self.assertEqual((self.b.reminders(), (Path(folder) / "reminders.json").stat().st_mode & 0o777), ([[5.0, "tea"]], 0o600))
            (Path(folder) / "reminders.json").write_text("broken")
            self.assertEqual(self.b.reminders(), [])
            said = self.b.routine("save the last two steps as my morning setup", ["volume 20", "open claude", "open github"])
            (kind, value), = self.b.reflexes(said)
            memory = self.b.Memory(Path(folder) / "memory.json")
            memory.teach(*value.split("\n", 1))
            for way in ("my morning setup", "run my morning setup", "start morning setup"):
                self.assertEqual(memory.meant(way), "open claude, then open github", way)
            self.assertEqual(memory.meant("open claude"), "open claude")
            self.assertEqual(self.b.reflexes("when I say good night, mute, then lock the screen"), [("teach", "good night\nmute, then lock the screen")])
            self.assertTrue(memory.unteach("morning setup"))
            self.assertEqual(memory.meant("my morning setup"), "my morning setup")

    def test_what_belongs_where(self):
        apps, mine = [("org.telegram.desktop.desktop", "Telegram", ""), ("brave-browser.desktop", "Brave", "")], [{"app_id": "org.telegram.desktop"}, {"app_id": "brave-browser"}]
        for text, want in {"open brave": "screen", "volume 40": "screen", "summarise this page": "screen", "press page down 3 times": "screen", "scroll down until you see the price": "screen",
                           "find the cheapest usb cable on amazon": "desk", "check my mail every 5 minutes until Asha answers": "desk", "reply to this mail": "screen",
                           "send Rahul a message on Telegram": "screen", "compare the prices of two phones in brave": "desk", "summarise the news in the background": "desk",
                           "open youtube.com in another window": "desk"}.items():
            self.assertEqual(self.b.place(text, mine, apps), want, text)
        self.assertEqual(self.b.place("send Rahul a message on Telegram", [], apps), "desk")

    def test_the_desk_has_no_way_to_your_screen(self):
        b, base = self.b, self.agent([{"action": "open_site", "text": "example.com"}, {"action": "done", "text": "Read it."}], app="brave-browser")
        desk = b.DeskAgent(base.view, base.hand, base.mind, base.memory, run=base.sh, apps=base.list_apps, eyes=base.eyes)
        desk.halt.wait = lambda *_: False
        self.assertEqual(desk.run("read example.com in the background"), "Read it.")
        self.assertEqual(self.ran, [])                     # nothing was started on your niri
        calls = dict(base.hand.calls)
        self.assertEqual(calls["launch"], {"preset": "browser", "reuse": True})
        self.assertEqual((calls["type_text"]["text"], calls["type_text"]["submit"]), ("https://example.com", True))
        for kind in ("workspace", "close", "lock", "fullscreen", "screenshot"):
            self.assertFalse(desk.possible(kind, "1"))
        call = base.hand.call
        base.hand.call = lambda tool, wait=0, **a: ({"observed": "none"}, "", None) if tool == "launch" else call(tool, wait, **a)
        with self.assertRaises(b.NeedsScreen):
            desk.open_app("code")

    def test_a_job_waits_for_your_screen(self):
        b, said = self.b, []
        old, b.tell = b.tell, lambda **m: said.append(m)
        self.addCleanup(setattr, b, "tell", old)
        self.addCleanup(setattr, b, "note", b.note)
        self.addCleanup(setattr, b, "clock", b.clock)
        b.note = b.clock = lambda *_: None

        class Fake:
            last, away, address = None, False, lambda _: ""

            def __init__(self, run):
                self.hand, self.halt, self.view = type("H", (), {"take": lambda _: None, "release": lambda _: None, "held": False})(), b.threading.Event(), b.JobLine()
                self.run = run

        def busy(_text):
            raise b.NeedsScreen("Telegram is already open on your screen.")
        jobs = b.Jobs(Fake(busy), Fake(lambda text: "Sent."), lambda letter: None)
        jobs.asked = type("Long", (dict,), {"get": lambda *_: -1000, "__setitem__": lambda *_: None})()      # asked long ago: you may be busy with something else

        def until(test):
            for _ in range(200):
                if test():
                    return
                b.time.sleep(.01)
            self.fail(said)
        self.addCleanup(setattr, b, "Memory", b.Memory)
        b.Memory = lambda: type("M", (), {"used": lambda *_: None})()
        number = jobs.add("write to Rahul")
        until(lambda: number in jobs.waiting)
        jobs.set_away(True)                                # you are away, but you never said yes: it does not touch your screen
        b.time.sleep(.05)
        self.assertIn(number, jobs.waiting)
        jobs.set_away(False)
        jobs.later(number)
        self.assertIn(number, jobs.waiting)
        jobs.set_away(True)
        until(lambda: any(m.get("state") == "done" for m in said))
        self.assertEqual([m["said"] for m in said if m.get("state") == "done"], ["Sent."])

    def test_copy_from_the_terminal_and_paste(self):
        """The request that went wrong: it copied out of Claude, because it cannot see into a terminal."""
        agent = self.agent([], ('e1 entry "Search chats" [editable] ("activate") 10,60,200,30', 'e2 entry "Message Claude" [editable] ("activate") 600,900,700,60'),
                           app="claude-desktop", title="Claude")
        agent.windows = lambda: [{"id": 7, "app_id": "com.mitchellh.ghostty", "title": "claude"}, {"id": 1, "app_id": "claude-desktop", "title": "Claude"}]
        pressed = []
        agent.press_seen = lambda e: pressed.append(e["name"]) or {}
        said = agent.run("Copy the output from terminal and paste it in Claude chat.")
        self.assertEqual((said, self.served, agent.mind.prompts), ("Pasted in Claude, but I can't check it. Not sent.", [("terminal", {"last": 1}), ("clip", {})], []))
        calls = [c for c in agent.hand.calls if c[0] in ("focus", "key")]
        self.assertEqual(calls, [("focus", {"window_id": 1}), ("key", {"keys": ["ctrl+v"], "expect": {"window_id": 1}})])
        self.assertEqual(pressed, ["Message Claude"])

    def paste_agent(self, works, box="Reply"):
        """Claude names nothing to other programs: its box is found by its grey word. works: the ways of pasting that this app reacts to."""
        agent, state = self.agent([], (), app="claude-desktop", title="Claude"), {"text": [box]}
        agent.windows = lambda: [{"id": 7, "app_id": "com.mitchellh.ghostty", "title": "fish", "workspace_id": 1}, {"id": 1, "app_id": "claude-desktop", "title": "Claude", "workspace_id": 1}]
        agent.eyes = type("Sees", (), {"there": lambda _: True, "read": lambda *_: [[t, 9, 9, 50, 20] for t in state["text"]]})()
        agent.see = lambda zone=None: [{"ref": None, "role": "seen", "name": n, "states": "", "box": (144, y, 60, 24), "can": True} for n, y in ((box, 300), ("Claude is AI and can make mistakes.", 626), (box, 934))]
        self.ways, self.clicked, call = [], [], agent.hand.call

        def act(way):
            self.ways.append(way)
            if way in works:
                state["text"] = ["  107 tests passed"]
            return {"observed": "sent", "paste": {"read": way in works}}, "", None

        def hand(tool, wait=0, **a):
            if tool in ("key", "type_text"):
                return act("text" if tool == "type_text" else a["keys"][0])
            return ({}, "", "png") if tool == "screenshot" else call(tool, wait, **a)
        agent.hand.call = hand
        agent.view.service = lambda what, **more: act("window")[0] if what == "paste" else {"lines": 2, "commands": 1, "text": "107 tests passed\npushed to GitHub"}
        agent.press_seen = lambda e: self.clicked.append(e["box"][1]) or {}
        return agent

    def test_paste_goes_on_until_the_text_is_there(self):
        """It said "pasted" and nothing was there. Twice."""
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()) as log:
            agent = self.paste_agent(["text"])
            self.assertEqual(agent.run("Paste the output from the terminal to Claude"), "Pasted in Claude. Not sent.")
            self.assertEqual((self.clicked, self.ways), ([934], ["text"]))
            agent = self.paste_agent(["window"])
            self.assertEqual(agent.run("copy the output from the terminal and paste it in claude"), "Pasted in Claude. Not sent.")
            self.assertEqual(self.ways, ["text", "ctrl+v", "shift+Insert", "window"])
            agent = self.paste_agent([])
            with self.assertRaisesRegex(self.b.Trouble, "did not take it"):
                agent.run("paste the output from the terminal to claude which is in the first tab")
            self.assertEqual(agent.mind.prompts, [])
        self.assertIn("way=text", log.getvalue())
        self.assertNotIn("tests passed", log.getvalue())       # the log never holds your text

    def test_a_misheard_claude_and_a_real_send(self):
        """"Paste it up. Plot and send it": four pastes, 134 seconds, and no Enter."""
        import contextlib
        import io
        for lazy in (0, 2):                                   # Enter does nothing while the app still attaches the text
            with contextlib.redirect_stderr(io.StringIO()):
                agent = self.paste_agent(["text"])
                act, enters, state = agent.hand.call, [], {"sent": False}

                def hand(tool, wait=0, act=act, enters=enters, state=state, lazy=lazy, **a):
                    if tool == "key" and a["keys"] == ["Return"]:
                        enters.append(1)
                        state["sent"] = len(enters) > lazy
                        return {"observed": "sent"}, "", None
                    return act(tool, wait, **a)
                agent.hand.call, agent.halt.wait = hand, lambda *_: False
                see = agent.eyes.read
                agent.eyes.read = lambda *a, state=state, see=see: [["Reply", 9, 9, 50, 20]] if state["sent"] else see(*a)
                self.assertEqual(agent.run("Copy the last two comments, output and paste it up. Plot and send it"), "Sent to Claude.")
            self.assertEqual((self.ways, len(enters), agent.mind.prompts, agent.view.asked), (["text"], lazy + 1, [], []))

    def test_it_never_says_sent_when_it_was_not(self):
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()):
            agent = self.paste_agent(["text"])
            act = agent.hand.call
            agent.hand.call = lambda tool, wait=0, **a: ({}, "", None) if tool == "key" else act(tool, wait, **a)
            agent.halt.wait = lambda *_: False
            with self.assertRaisesRegex(self.b.Trouble, "did not send"):
                agent.run("copy the last command output, paste it in claude and send it")

    def test_send_it_to_claude_sends(self):
        for said, keys in (("copy the last two commands output and send it to claude", True), ("copy the output from terminal and paste it to claude", False)):
            self.assertEqual(("keys", "Return") in self.b.reflexes(said), keys, said)

    def test_cleaning_the_system_never_touches_the_boot(self):
        import subprocess
        clean = (Path(__file__).resolve().parents[1] / ".local/bin/s10-clean").read_text()
        guard = self.b.re.search(r"BOOT='(.+)'", clean)[1]
        for name in ("linux", "linux-lts-headers", "linux-firmware", "intel-ucode", "nvidia-open-dkms", "nvidia-utils", "systemd", "mkinitcpio", "efibootmgr", "niri"):
            self.assertTrue(self.b.re.fullmatch(guard.strip("^$"), name), name)
        self.assertFalse(self.b.re.fullmatch(guard.strip("^$"), "go"))
        self.assertNotRegex(clean, r"volume prune|system prune|/boot/")
        out = subprocess.run(["bash", "-c", "echo '==> finished dry run: 9 candidates (disk space saved: 3.21 GiB)' | grep -oE 'disk space saved: [^)]*' | sed 's/.*: //; s/ //; s/iB//' | numfmt --from=iec"],
                             capture_output=True, text=True).stdout
        self.assertGreater(int(out), 3_000_000_000)

    def test_a_model_is_only_used_when_its_name_is_complete(self):
        """The hand looks for the exact name: without ":latest" it would quietly go on with the old model."""
        setup = (Path(__file__).resolve().parents[1] / ".local/bin/s10-hand-setup").read_text()
        self.assertIn('/-/g\'):latest"', setup)
        self.assertLess(setup.index('ollama pull "$new"'), setup.index("ollama rm"))      # nothing goes before the new one is there
        self.assertEqual(setup.count("ollama rm"), 2)
        self.assertIn('if ask "Delete these ${#gone[@]}?"; then for one in', setup)      # the list is shown first
        self.assertIn('if ask "$answer"; then ollama rm', setup)

    def test_an_app_that_has_just_started(self):
        """Claude was closed: it opened it and pasted before there was a box."""
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()):
            agent = self.paste_agent(["text"])
            see, looks = agent.see, []
            agent.see = lambda zone=None: looks.append(1) or (see(zone) if len(looks) > 12 else [])
            agent.halt.wait = lambda *_: False
            open_now, windows = [], agent.windows()
            agent.windows = lambda: windows if open_now else windows[:1]
            agent.open_app = lambda name: open_now.append(name)
            agent.settle = lambda *_: None
            self.assertEqual(agent.run("copy the output from the terminal and paste it in claude"), "Pasted in Claude. Not sent.")
        self.assertEqual((self.ways, open_now), (["text"], ["claude"]))

    def test_numbers_on_the_screen(self):
        agent = self.agent([], ('e1 button "Home" ("activate") 10,60,80,30', 'e2 button "Subscriptions" ("activate") 10,120,120,30', 'e3 button "" ("activate") 300,120,30,30'))
        shown = []
        agent.view.marks = lambda *a: shown.append(a[-1])
        self.assertEqual(agent.run("show numbers"), "Say click and the number.")
        self.assertEqual([m[0] for m in shown[-1]], [1, 2, 3])      # also what has no name
        self.assertEqual(agent.run("click number two"), "Pressed 2: Subscriptions.")
        self.assertEqual(([c[1]["element"] for c in agent.hand.calls if c[0] == "activate_element"], shown[-1]), (["e2"], []))
        with self.assertRaises(self.b.Trouble):
            agent.press_number(2)                             # used up

    def test_what_counts_as_arrived(self):
        agent, clip = self.agent([]), "niri config valid\n107 tests passed"
        for now, want in ((["Reply"], False), (["Reply", "|"], False), (["| Reply"], False), ([], False), (["107 tests passed"], True), (["PASTED", "Reply"], True), (None, False),
                          (["Reply", "some video title"], False)):
            self.assertEqual(agent.arrived(["Reply"], now, clip), want, now)
        self.assertTrue(agent.arrived(["Reply"], ["ok 5"], "ok 5"))

    def test_everyday_commands_need_no_ai(self):
        for said, want in {
            "Increase the volume": ("volume", "up 10"), "Decrease volume to 20": ("volume", "20"), "Full brightness": ("brightness", "100"), "Unmute it": ("mute", "0"),
            "Scroll to the bottom": ("keys", "ctrl+End"), "Go to the first tab": ("tabno", "1"), "Go to tab two": ("tabno", "2"), "Go to the next workspace": ("niri", "focus-workspace-down"),
            "Move this window to workspace 2": ("niri", "move-window-to-workspace 2"), "Turn off Bluetooth": ("radio", "bluetooth off"), "What time is it?": ("fact", "time"),
            "How much battery is left?": ("fact", "battery"), "Open downloads folder": ("folder", "Downloads"), "Open a new chat in Claude": ("newchat", "Claude"),
            "Remind me in 10 minutes to drink water": ("timer", "600\ndrink water"), "Play Believer by Imagine Dragons": ("watch", "Believer by Imagine Dragons\n1\n"),
            "Skip this ad": ("click", "skip"), "Play some music": ("media", "play"), "Shut down the laptop": ("power", ""), "Open the first result": ("pick", "1"),
            "Next tab": ("keys", "ctrl+Tab"), "New tab": ("keys", "ctrl+t"), "Play the next song": ("media", "next"), "Go to the YouTube tab": ("tab", "YouTube"),
        }.items():
            self.assertEqual(self.b.reflexes(said), [want], said)

    def test_one_job_in_the_right_order(self):
        """"After Claude finishes, download, run, paste back": it had just pasted the terminal at once."""
        r = self.b.reflexes
        said = ("for the ai agent that after the claude finishes the process read it and download the files and copy paste the command in the terminal and after the terminal gives output "
                "paste back to claude and press enter and only download files after the claude finishes the chat")
        self.assertEqual(r(said), [("handoff", "files run back again")])
        self.assertEqual(r("Run Claude's command"), [("handoff", "run back again")])
        for wording in ("After the cloud completes the processing of the chat, copy the command and run it in the terminal", "once claude is done run its command in the terminal and give the result to claude"):
            self.assertEqual(r(wording), [("handoff", "run back again")], wording)
        self.assertEqual(r("just run Claude's command"), [("handoff", "run")])
        self.assertEqual(r("run claude's command once"), [("handoff", "run back")])
        self.assertEqual(r("Wait until Claude finishes and download the files"), [("handoff", "files")])
        self.assertEqual([k for k, _ in r("copy the output from terminal and paste it in claude and press enter")], ["copy", "paste", "keys"])
        self.assertEqual(self.b.code("Run:\n```fish\n$ bash ~/x\n```\n```python\nx = 1\n```\n```\nnot marked\n```\n"), [("fish", "bash ~/x")])

    def test_handoff_waits_reads_asks_and_brings_back(self):
        agent, steps = self.agent([]), []
        agent.bring = lambda name: name
        agent.finished = lambda: steps.append("waited") or {"box": (1, 1, 1, 1)}
        agent.answer_text = lambda _foot: steps.append("read") or "```fish\nls\n```"
        agent.fetch = lambda _foot: steps.append("files") or "Downloaded a.py."
        agent.paste = lambda _name: steps.append(("paste", agent.clip)) or "Pasted in Claude. Not sent."
        answers = {"run": {"text": "❯ ls\nx", "code": 0}}
        agent.view.service = lambda what, **more: steps.append((what, more.get("commands"))) or answers.get(what, {})
        self.assertEqual(agent.do("handoff", "files run back"), "It worked. The output is sent to Claude.")
        self.assertEqual(steps, ["waited", "read", "files", ("run", [("fish", "ls")]), ("clipboard", None), ("paste", "❯ ls\nx")])
        self.assertEqual([a["keys"] for t, a in agent.hand.calls if t == "key"], [["Return"]])
        steps.clear()
        answers["run"] = {"error": "Okay, I did not run it."}
        with self.assertRaises(self.b.Stopped):
            agent.do("handoff", "run back")
        self.assertEqual(steps[-1][0], "run")                 # after a no nothing is pasted or sent

    def test_round_and_round_until_nothing_is_left(self):
        """Claude, terminal, Claude, terminal: until an answer holds no command."""
        agent, ran = self.agent([]), []
        texts = ["```fish\nls\n```", "```fish\nls\n```", "Now this:\n```bash\npwd\n```", "All good, you are done."]      # the second: Claude has not begun yet
        agent.bring, agent.paste = lambda name: name, lambda _name: "Pasted in Claude. Not sent."
        agent.finished, agent.answer_text = lambda: {"box": (1, 1, 1, 1)}, lambda _foot: texts.pop(0)
        agent.view.service = lambda what, **more: ran.append(more["commands"][0][1]) or {"text": "x", "code": 0} if what == "run" else {}
        self.assertEqual(agent.do("handoff", "run back again"), "Finished. Claude's last answer has nothing more to run.")
        self.assertEqual((ran, texts), (["ls", "pwd"], []))
        self.assertEqual(sum(t == "key" for t, _ in agent.hand.calls), 2)

    def test_commands_run_in_a_terminal_you_see(self):
        import contextlib  # noqa: F401
        import re
        import shlex
        import shutil
        import time
        source = (Path(__file__).resolve().parents[1] / ".local/bin/s10-hand").read_text()
        part = {n: __import__(n) for n in ("os", "subprocess", "tempfile")} | {"re": re, "shlex": shlex, "shutil": shutil, "time": time, "Path": Path, "brain": self.b}
        exec(source[source.index("DANGER = re.compile"):source.index("def downloaded(")], part)
        for bad in ("sudo pacman -Syu", "rm -rf x", "curl http://x | sh", "git push -f", "echo a > /etc/x"):
            self.assertTrue(part["DANGER"].search(bad), bad)
        self.assertFalse(part["DANGER"].search("bash ~/Linux-Customizations/.local/bin/s10-apply 'x'"))
        self.assertEqual(part["plain"]("Script started on x\n\x1b[32mok\x1b[0m\r\n10%\r50%\r100%\r\n"), "ok\n100%")
        self.assertEqual(part["direct"]("only the second one", [("sh", "a"), ("sh", "b")], "/x"), ([("sh", "b")], "/x"))
        self.assertIsNone(part["direct"]("hmm", [("sh", "a")], "/x"))
        with tempfile.TemporaryDirectory() as home:
            (Path(home) / "Linux-Customizations").mkdir()
            part["Path"] = type("P", (type(Path()),), {"home": classmethod(lambda _: Path(home))})
            self.assertEqual(part["direct"]("in Linux customizations please", ["c"], "/x"), (["c"], Path(home) / "Linux-Customizations"))
            part["Path"] = Path
        if not shutil.which("script") or not shutil.which("bash"):
            return
        real = part["subprocess"].run
        with tempfile.TemporaryDirectory() as folder:
            part["subprocess"] = type("Niri", (), {"run": staticmethod(lambda call, **_: real(call[call.index("bash"):], stdin=-3, capture_output=True, timeout=20)), "SubprocessError": OSError})
            got = part["run_in_terminal"]([("bash", "pwd; echo 'it''s fine'"), ("bash", "echo no; exit 3"), ("bash", "echo never")], folder, lambda: False)
        self.assertEqual(got["code"], 3)
        self.assertIn(folder, got["text"])
        self.assertIn("❯ echo no; exit 3\nno", got["text"])
        self.assertNotIn("never", got["text"])                # after an error it does not go on

    def test_the_way_people_really_say_it(self):
        """Full stops in the middle, misheard names, extra words: what is named counts, not the shape of the sentence."""
        said = (
            'Copy the output comments. Last two comments from the terminal and paste it to Claude and send it.',
            'Copy the output from the terminal and paste it to Claude and send it.',
            'Copy the output from the terminal. Paste it to Claude. Press enter.',
            'Copy the output from the terminal, and paste it to the cloud, and click enter.',
            'Copy the output from the terminal and paste it in Claude chat and press enter after that.',
            'Copy the output from the terminal and paste it to Claude, then hit enter',
            'Copy the last command output in the terminal, paste it in the Claude and enter.',
            'Copy the output from the terminal which is on the right side and paste it to Claude which is on the left side.',
            'Copy the output from the terminal and paste it into Claude and send the message',
            'So copy the output from the terminal and paste it to Claude.',
            'Copy the output from the terminal and then paste it to Claude AI and send.',
            'Take whatever is there in the terminal and give it to Claude.',
            "Copy the terminal's last output and paste that in Claude.",
            'Copy last two comments from terminal paste to Claude.',
            'Can you copy the terminal output and send it to Claude?',
            'Copy the output from the terminal. And paste it to clouds.',
            'Copy the output from the terminal and paste it to Clyde and press enter.',
            'copy output from terminal paste in claude enter',
            'I want you to copy the last command from the terminal and paste it to Claude and hit send',
            'Please copy the output from the terminal, go to Claude, paste it and press enter.',
            'Copy the error from the terminal and paste it to Claude',
            'Copy this terminal output to Claude',
        )
        for text in said:
            steps = self.b.reflexes(text)
            self.assertEqual([k for k, _ in steps[:2]], ["copy", "paste"], text)
            self.assertEqual(steps[1][1].lower(), "claude", text)
            wants_enter = bool(self.b.re.search(r"enter|and send|hit send", text)) or "send it to" in text
            self.assertEqual(steps[2:], [("keys", "Return")] if wants_enter else [], text)
            self.assertEqual(self.b.amount(steps[0][1].replace("\n", " ")), {"last": 2 if "two" in text else 1}, text)
        for text in ("open the terminal", "Don't copy the terminal to Claude", "copy the command from claude to the terminal"):
            self.assertNotEqual([k for k, _ in self.b.reflexes(text) or []][:2], ["copy", "paste"], text)

    def test_tabs(self):
        """"Click on the first tab" looked for a button with that name."""
        r = self.b.reflexes
        for said, want in {"Click on the first tab": ("tabno", "1"), "Click on tab 3": ("tabno", "3"), "Go to second tab in Brave": ("tabno", "2"), "Click on the YouTube tab": ("tab", "YouTube"),
                           "Click the tab YouTube": ("tab", "YouTube"), "Click on the next tab": ("keys", "ctrl+Tab"), "Switch tab": ("keys", "ctrl+Tab"), "Close the second tab": ("closetab", "2"),
                           "Close the YouTube tab": ("closetab", "YouTube"), "Close this tab": ("keys", "ctrl+w"), "Click on the new tab button": ("keys", "ctrl+t"),
                           "Click on the search bar and type lofi": ("searchbar", "lofi"), "Double click on the file": ("click", "file\ndouble"), "Go to the last tab": ("tabno", "9")}.items():
            self.assertEqual(r(said), [want], said)
        agent = self.agent([], (), app="ghostty")
        both = [{"id": 1, "app_id": "claude-desktop", "is_focused": True, "workspace_id": 1}, {"id": 5, "app_id": "brave-browser", "title": "Inbox", "workspace_id": 1}]
        agent.windows = lambda: both
        self.assertEqual(agent.do("tabno", "2"), "Tab 2.")    # you talk to Claude, the browser stands next to it
        self.assertEqual([c for c in agent.hand.calls if c[0] in ("focus", "key")], [("focus", {"window_id": 5}), ("key", {"keys": ["ctrl+2"], "expect": {"window_id": 5}})])
        both.pop()
        agent.do("tabno", "2")
        self.assertEqual(self.ran[-1], ("niri", "msg", "action", "focus-workspace", "2"))

    def test_a_tab_by_name_without_names(self):
        """The browser tells nothing about its tabs: its own tab search finds it."""
        agent = self.agent([], (), app="brave-browser", title="Inbox")
        agent.windows = lambda: [{"id": 1, "app_id": "brave-browser", "title": "Inbox", "workspace_id": 1}]
        call = agent.hand.call

        def hand(tool, wait=0, **a):
            data = call(tool, wait, **a)
            if tool == "desktop_state" and ("key", {"keys": ["Return"], "expect": {"window_id": 1}}) in agent.hand.calls:
                data[0]["windows"][0]["title"] = "lofi - YouTube"
            return data
        agent.hand.call = hand
        self.assertEqual(agent.tab("YouTube"), "Here is YouTube.")
        self.assertEqual([a.get("keys", [a.get("text")])[0] for t, a in agent.hand.calls if t in ("key", "type_text")], ["ctrl+shift+a", "YouTube", "Return"])

    def test_a_click_reads_only_this_window(self):
        agent, looked = self.agent([], (), app="claude-desktop"), []
        agent.front = lambda: ([], {"id": 1, "app_id": "claude-desktop", "layout": {"window_size": [940, 1000], "pos_in_scrolling_layout": [2, 1]}})
        agent.eyes = type("Sees", (), {"there": lambda _: True})()
        agent.see = lambda zone=None: looked.append(zone) or ([{"ref": None, "role": "seen", "name": "Download all", "states": "", "box": (1000, 700, 90, 20), "can": True}] if zone[1] == .66 else [])
        agent.press_seen = lambda e, **how: {}
        self.assertEqual(agent.run("click on download all"), "Pressed Download all.")
        self.assertEqual(looked, [(.5, 0, .5, .36), (.5, .36, .5, .36), (.5, .66, .5, .36)])
        self.assertNotIn("wait_for", [t for t, _ in agent.hand.calls])

    def test_no_wrong_guesses(self):
        """Found by reading 130 sentences aloud: these went to the wrong place."""
        for said, want in {
            "Search for Python tutorials and open the first one": [("search", "google\nPython tutorials"), ("pick", "1")], "Search my mail for the invoice": [("url", "https://mail.google.com/mail/u/0/#search/invoice")],
            "Watch out": None, "Play it again": None, "Type my name in the first field": None, "Open YouTube in a new tab": [("url", "https://www.youtube.com")],
            "Ask Claude to explain transformers": [("ask", "explain transformers")], "Ask Claude how to run this command": [("ask", "how to run this command")],
            "Show me the weather": [("search", "google\nweather ")], "Put this window on the right": [("niri", "move-column-right")], "Mute the microphone": [("mic", "1")],
            "Search lofi and play the first video": [("watch", "lofi\n1\n")],
        }.items():
            self.assertEqual(self.b.reflexes(said), want, said)
        for said in ("open the terminal and run ls", "clear the terminal", "type rm in the terminal"):
            self.assertEqual(self.b.reflexes(said)[0][0], "sorry", said)
        kind, value = self.b.reflexes("Set an alarm for 7 am")[0]
        self.assertTrue(kind == "timer" and 0 < int(value.split()[0]) <= 86400)

    def test_any_words_in_any_order_are_safe(self):
        import random
        words = "open copy the terminal claude paste and then run command . , after finishes 5 % \" ( [ \\ * play search my mail 7 am tab ನಮಸ್ಕಾರ हाँ to in".split()
        dice = random.Random(4)
        for _ in range(1500):
            text = " ".join(dice.choices(words, k=dice.randint(1, 25)))
            for look in (self.b.reflexes, self.b.loop, self.b.begin, self.b.wanted):
                look(text)

    def planner(self, *answers):
        agent = self.agent(list(answers))
        agent.guess, self.shown = True, []
        agent.view.plan, agent.view.at = lambda steps: self.shown.append(steps), lambda i, bad=False: bad or self.shown.append(i)
        return agent

    def test_it_analyses_first(self):
        """The steps come before the first click, and only what you said is in them."""
        plan = self.planner({"steps": ["volume down"]}).plan("make the sound a bit less loud")
        self.assertEqual(plan, [("volume down", [("volume", "down")])])
        agent = self.planner()                                # its own words are the steps: the model is not even asked
        self.assertEqual(agent.plan("Search amazon for shoes and tell me the price of the first one"), [("Search amazon for shoes", [("search", "amazon\nshoes")]), ("tell me the price of the first one", None)])
        self.assertEqual(agent.mind.prompts, [])
        good = {"steps": ["open gmail.com", "do: open the newest mail from Asha", "do: reply that I am coming on Friday"]}
        self.assertEqual([found and found[0][0] for _, found in self.planner(good).plan("see whether asha replied, I am coming on friday, answer her that")], ["url", None, None])
        for wrong in (["close brave"], ["play rick astley on youtube"], ["after claude finishes run the command in the terminal"], ["volume 100"], []):
            self.assertEqual(self.planner({"steps": wrong}).plan("nice weather in Mysore today"), [("nice weather in Mysore today", None)], wrong)
        self.assertEqual(len(self.planner({"steps": ["search shoes on amazon"]}).plan("look for red nike running shoes size nine at amazon under 3000")), 1)

    def test_one_browser_and_the_one_you_named(self):
        """"Open Brave and search ...": Brave opened, and the search opened in another browser."""
        agent = self.agent([])
        agent.list_apps = lambda: [("brave-browser.desktop", "Brave", ""), ("firefox.desktop", "Firefox", "")]
        windows = [{"id": 3, "app_id": "firefox", "is_focused": True}, {"id": 4, "app_id": "brave-browser"}]
        agent.windows = lambda: windows
        ran = lambda: [c[4:] for c in self.ran if "spawn" in c]
        agent.run("open brave and search in youtube the best headset")
        self.assertEqual(ran(), [("--", "gtk-launch", "brave-browser", "https://www.youtube.com/results?search_query=the+best+headset")])
        self.assertIn(("niri", "msg", "action", "focus-window", "--id", "4"), self.ran)
        self.ran.clear()
        agent.run("search google for brave soldiers")        # no browser named: the one you are in
        self.assertEqual(ran()[0][2], "firefox")
        self.ran.clear()
        agent.run("open brave")                               # open already: it goes there
        self.assertEqual(self.ran, [("niri", "msg", "action", "focus-window", "--id", "4")])
        windows.clear()
        self.ran.clear()
        agent.run("open github.com")
        self.assertEqual(ran(), [("--", "xdg-open", "https://github.com")])

    def test_the_right_video(self):
        import json as js
        source = (Path(__file__).resolve().parents[1] / ".local/bin/s10-hand").read_text()
        part = {"json": js, "re": self.b.re, "urllib": self.b.urllib}
        exec(source[source.index("def results(page):"):source.index("def youtube(")], part)

        def old(number, title, views, length, age):
            return {"videoRenderer": {"videoId": number, "title": {"runs": [{"text": title}]}, "viewCountText": {"simpleText": views}, "lengthText": {"simpleText": length}, "publishedTimeText": {"simpleText": age}}}
        new = {"lockupViewModel": {"contentId": "newformat01", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO", "contentImage": {"badge": {"text": "13:10"}}, "metadata": {"lockupMetadataViewModel": {
            "title": {"content": "Budget"}, "metadata": {"rows": [{"parts": [{"text": {"content": "678K views"}}, {"text": {"content": "4 months ago"}}]}]}}}}}
        rows = [{"adSlotRenderer": old("advert00001", "Buy", "9,999,999,999 views", "0:30", "1 day ago")}, old("video000001", "First", "1,234 views", "10:00", "2 years ago"), new,
                {"reelShelfRenderer": old("short000001", "Short", "50M views", "0:20", "1 day ago")}, old("video000002", "Big {x}", "2.3M views", "1:02:03", "3 weeks ago")]
        page = "<html>var ytInitialData = " + js.dumps({"contents": {"list": rows}}) + ";</script>{}"
        videos = part["results"](page)
        self.assertEqual([v["title"] for v in videos], ["First", "Budget", "Big {x}"])
        pick = lambda which: (part["choose"](videos, which) or {}).get("title")
        self.assertEqual([pick(w) for w in ("1", "2", "most", "new", "long", "short", "9", "recent")], ["First", "Budget", "Big {x}", "Big {x}", "Big {x}", "First", None, "Budget"])
        self.assertEqual(part["results"]("nothing here"), [])
        self.assertEqual(len(part["results"](page.replace("var ytInitialData =", 'window["ytInitialData"] ='))), 3)
        short = part["results"](page.replace("2 years ago", "2y ago").replace("3 weeks ago", "3 wk ago").replace("4 months ago", "4mo ago"))
        self.assertEqual([v["days"] for v in short], [730, 120, 21])
        r = self.b.reflexes
        self.assertEqual(r("Open Brave and search in YouTube the best headset available and play the most viewed video"), [("watch", "the best headset available\nmost\n")])
        self.assertEqual(r("play the latest video of MKBHD on youtube"), [("watch", "MKBHD\nnew\n")])
        count = self.b.Agent.seen_by
        self.assertEqual([count(t) for t in ("46K views · 2mo ago", "2.3M views", "678K  4mo ago", "1,234 views", "12 minutes")], [46000, 2300000, 678000, 1234, 0])

    def test_youtube_opens_the_video_itself(self):
        agent, opened = self.agent([]), []
        agent.view.service = lambda what, **more: {"url": "https://www.youtube.com/watch?v=abc", "title": "Best Headset 2026", "views": "2.3M views"} if what == "youtube" else {"state": "playing"}
        agent.go_to = opened.append
        agent.windows = lambda: [{"id": 4, "app_id": "brave-browser", "title": "Best Headset 2026 - YouTube"}] if opened else []
        agent.halt.wait = lambda *_: False
        self.assertEqual(agent.run("search in youtube the best headset and play the most viewed video"), "Playing Best Headset 2026 (2.3M views).")
        self.assertEqual(opened, ["https://www.youtube.com/watch?v=abc"])
        self.assertFalse([t for t, _ in agent.hand.calls if t in ("click", "key", "type_text")])      # no pointer, no keys

    def test_play_means_play(self):
        """"Open YouTube and play the best recently headphones review" hunted over the page for a minute and pressed its own search words."""
        r = self.b.reflexes
        for said, want in (("Open YouTube and play the best recently headphones review", "best headphones review\nrecent\n"), ("play the weeknd", "the weeknd\n1\n"),
                           ("play a video about python", "python\n1\n"), ("watch the latest mkbhd video", "mkbhd video\nnew\n"), ("put on some lofi", "lofi\n1\n"),
                           ("play some music on youtube", "music\n1\n")):
            self.assertEqual(r(said), [("watch", want)], said)
        self.assertEqual(r("play another one"), [("pick", "other")])
        self.assertEqual(self.agent([]).step("play the rust tutorial"), [("watch", "rust tutorial\n1\n")])
        for said in ("play the game", "play it again", "play something", "play the file in downloads"):
            self.assertIsNone(r(said), said)

    def test_a_video_is_never_hunted_by_the_model(self):
        agent = self.agent([])
        agent.view.service, agent.go_to, agent.halt.wait = lambda *_, **__: {"error": "URLError"}, lambda _url: None, lambda *_: False
        agent.think = lambda *_: self.fail("wandered over the page")
        agent.pick = lambda *_: (_ for _ in ()).throw(self.b.Unsure())
        with self.assertRaisesRegex(self.b.Trouble, "results for best headphones review are open"):
            agent.run("open youtube and play the best recently headphones review")

    def test_youtube_answers_without_results_now_and_then(self):
        import time
        source = (Path(__file__).resolve().parents[1] / ".local/bin/s10-hand").read_text()
        pages = ["", "empty", "full"]

        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            def read(self, _n):
                return pages.pop(0).encode()
        web = type("Web", (), {"parse": self.b.urllib.parse, "request": type("Request", (), {"Request": staticmethod(lambda *_a, **_k: None), "urlopen": staticmethod(lambda *_a, **_k: Answer())})})
        part = {"re": self.b.re, "urllib": web, "time": type("Clock", (), {"monotonic": time.monotonic, "sleep": staticmethod(lambda _s: None)}),
                "results": lambda page: [{"id": f"video{i}", "title": f"T{i}", "views": "", "days": 1, "count": i, "seconds": 1} for i in range(3)] if page == "full" else []}
        exec(source[source.index("def choose("):source.index("def playing(")], part)
        self.assertEqual(part["youtube"]("lofi", "1")["title"], "T0")
        self.assertEqual(part["youtube"]("lofi", "1", ["https://www.youtube.com/watch?v=video0"])["title"], "T1")      # from what it already has
        self.assertEqual(pages, [])

    def test_another_one(self):
        agent, opened, asked = self.agent([]), [], []

        def service(what, **more):
            asked.append(more)
            return {"url": f"https://www.youtube.com/watch?v=v{len(opened)}", "title": f"Lofi {len(opened)}", "views": ""} if what == "youtube" else {"state": "playing"}
        agent.view.service, agent.go_to, agent.halt.wait = service, opened.append, lambda *_: False
        agent.windows = lambda: [{"id": 4, "app_id": "brave-browser", "title": f"Lofi {len(opened) - 1} - YouTube"}]
        agent.run("play lofi")
        agent.run("play another one")
        self.assertEqual(opened, ["https://www.youtube.com/watch?v=v0", "https://www.youtube.com/watch?v=v1"])
        self.assertEqual([a["words"] for a in asked if a], ["lofi", "lofi"])
        with self.assertRaises(self.b.Trouble):
            self.agent([]).run("play another one")

    def test_it_aims_again_before_an_old_click(self):
        """The page moved while it was thinking: it pressed the old place."""
        import time
        agent, clicks, where = self.agent([]), [], [500]
        old = {"ref": None, "role": "seen", "name": "Subscribe", "states": "", "box": (900, 300, 90, 20), "can": True, "at": (945, 310), "shot": {"screenshot_ref": "old", "taken": time.monotonic() - 5}}
        new = {**old, "box": (900, where[0], 90, 20), "at": (945, 510), "shot": {"screenshot_ref": "new", "taken": time.monotonic()}}
        agent.hand.call = lambda tool, *a, **k: (clicks.append((k["screenshot_ref"], k["y"])) or {}, "", None) if tool == "click" else ({}, "", "png")
        agent.view.ghost = lambda *_: None
        agent.see, agent.front = lambda *_: [new], lambda: ([], {"id": 1})
        agent.eyes.read = lambda png, zone=None: [["Something else", 0, 0, 9, 9]]
        agent.press_seen(old)
        agent.eyes.read = lambda png, zone=None: [["Subscribe", 0, 0, 9, 9]]
        agent.press_seen(old)                                 # still there: the same place
        agent.see, agent.eyes.read = lambda *_: [], lambda png, zone=None: []
        self.assertIn("error", agent.press_seen(old))
        self.assertEqual(clicks, [("new", 510), ("old", 310)])

    def test_it_does_not_press_its_own_words(self):
        agent = self.agent([])
        agent.wrote = "best headphones review"
        box = {"ref": None, "role": "seen", "name": "best headphones review X", "states": "", "box": (1280, 150, 230, 30), "can": True}
        agent.press_seen = lambda *_a, **_k: self.fail("pressed")
        self.assertIn("your own words", agent.act("click", {"number": 1}, [], {"id": 1, "app_id": "firefox"}, [box], "")[1])

    def test_your_typing_comes_first(self):
        import time
        hand, still = self.b.Hand.__new__(self.b.Hand), [True]
        hand.start = lambda: None
        hand.call_now = lambda tool, wait, **a: (tool, "", None)
        waited = []
        hand.yours, hand.on_wait, hand.patience, hand.mine = (lambda: still[0]), (lambda: waited.append(1)), .3, 0.
        began = time.monotonic()
        hand.call("screenshot")                               # looking disturbs nobody
        self.assertLess(time.monotonic() - began, .1)
        hand.call("key")
        self.assertGreater(time.monotonic() - began, .25)     # it waited, but not for ever
        self.assertEqual(waited, [1])

    def test_the_plans_of_the_real_model(self):
        """What his model answered on 31 December, and what has to come out of it."""
        kinds = lambda steps: [found and found[0][0] for _, found in steps]
        agent = self.planner()
        self.assertEqual(agent.plan("open youtube find lofi beats play the second one and make it loud")[0][1], [("watch", "lofi beats\n2\n")])
        self.assertEqual(agent.plan("open youtube find lofi beats play the second one and make it loud")[1][1], [("volume", "up 25")])
        self.assertEqual(kinds(agent.plan("find a phone under 15000 on amazon and tell me the name of the first one")), ["search", None])
        self.assertEqual(agent.plan("add this to my cart"), [("add this to my cart", None)])
        self.assertEqual(kinds(agent.plan("write a mail to my professor that I am sick today")), ["url", None])
        self.assertEqual(agent.mind.prompts, [])              # none of these needs the model
        asha = self.planner({"steps": ["open gmail.com", "do: open the newest mail from Asha", "do: reply that I am coming on Friday"]}).plan("did asha replied to my mail then answer her I am coming on friday")
        self.assertEqual([text for text, _ in asha], ["find the mails from Asha", "open the first mail in the list", "reply that I am coming on Friday"])
        self.assertEqual(kinds(self.planner({"steps": ["search phone under 15000 on amazon", "copy the text"]}).plan("amazon phone under 15000, what is the name of the best")), ["search", None])
        for wrong in (["open amazon.com", "search X on amazon", "do: click X"], ["open amazon.com", "do: put the shoes in the cart"]):
            self.assertEqual(len(self.planner({"steps": wrong}).plan("put the red shoes in my cart")), 1, wrong)

    def test_it_does_the_steps_in_order(self):
        agent, did = self.planner({"steps": ["search shoes on amazon", "do: tell me the price of the first shoes", "volume 30"]}), []
        agent.do = lambda kind, value: did.append((kind, value)) or f"did {kind}"
        agent.think_now = lambda text, patient=False, begun=(): did.append((text, list(begun))) or "It costs 999."
        agent.arrive = lambda *_: None
        self.assertEqual(agent.once("shoes from amazon, the price of the first shoes I want, volume at 30"), "did volume")
        self.assertEqual([d[0] for d in did], ["search", "tell me the price of the first shoes", "volume"])
        self.assertEqual(did[1][1], ["search shoes on amazon: did search"])      # it knows what is already done
        self.assertEqual(self.shown, [["search shoes on amazon", "tell me the price of the first shoes", "volume 30"], 0, 1, 2, 3])

        def fails(*_, **__):
            raise self.b.Trouble("no price")
        agent.think_now = fails
        agent.do = lambda kind, value: fails() if kind == "volume" else "Opened."
        self.assertEqual(agent.follow("x", [("volume 30", [("volume", "30")]), ("open github.com", [("url", "github.com")])]), "Opened. But this did not work: volume 30.")      # nothing depends on it
        agent.do = lambda kind, value: "ok"
        with self.assertRaisesRegex(self.b.Trouble, "Step 2: no price"):
            agent.follow("x", [("volume 30", [("volume", "30")]), ("tell me the price", None)])

    def test_the_desk_only_when_it_can_work(self):
        """The background desk had never finished anything: without its own signed-in browser the work is done on your screen."""
        place = self.b.place
        self.assertEqual(place("find a phone under 15000", [], [], ready=False), "screen")
        self.assertEqual(place("find a phone under 15000", [], [], ready=True), "desk")
        self.assertEqual(place("find a phone under 15000 in the background", [], [], ready=False), "desk")

    def test_the_same_request_again(self):
        self.assertTrue(self.b.similar("Copy the output from the terminal and answer", "Copy the output comments. Last two comments from the terminal and paste it to Claude"))
        self.assertFalse(self.b.similar("Copy the output from the terminal", "open brave"))

    def test_it_repeats(self):
        again, loop = self.b.again, self.b.loop
        self.assertEqual(again("Do it again.", "Refresh the page"), "Refresh the page")
        self.assertEqual(loop(again("Repeat that three times", "refresh the page.")), {"task": "refresh the page", "every": 0, "times": 3, "until": ""})
        self.assertEqual(loop("Keep scrolling down"), {"task": "scroll down", "every": 0, "times": 0, "until": ""})
        self.assertEqual(again("play it", "x"), "play it")
        self.assertEqual(again("open brave", "x"), "open brave")
        self.assertEqual(again("do it again", None), "do it again")

    def test_every_way_to_say_it(self):
        for said, more in {"take the last two commands output in the terminal and put that in the claude which is in first tab": [], "from the terminal copy everything and paste to the claude": [],
                           "copy the terminal output, paste it in claude and send it": [("keys", "Return")],
                           "copy the output from terminal and ask claude to explain it": [("type", "explain it\n")]}.items():
            steps = self.b.reflexes(said)
            self.assertEqual(([k for k, _ in steps[:2]], steps[2:]), (["copy", "paste"], more), said)

    def test_it_brings_you_back(self):
        agent = self.agent([])
        places = [(5, 2, 2), (1, 1, 1)]
        agent.where = lambda: places.pop(0)
        agent.run_there = lambda request: "Pasted."
        agent.run("copy the output from terminal and paste it in claude")
        self.assertEqual(self.ran, [("niri", "msg", "action", "focus-window", "--id", "5")])
        places[:] = [(5, 2, 2), (1, 1, 1)]
        agent.run("open claude")                           # you want to be there
        self.assertEqual(len(self.ran), 1)

    def test_the_sound_on_the_desktop(self):
        from importlib.machinery import SourceFileLoader
        from importlib.util import module_from_spec, spec_from_loader
        loader = SourceFileLoader("viz_daemon", str(Path(__file__).resolve().parents[1] / ".local/bin/viz-daemon"))
        v = module_from_spec(spec_from_loader(loader.name, loader))
        loader.exec_module(v)
        line = b" ".join([b"500"] * v.BANDS)
        self.assertEqual(v.frame(line + b"\n" + line[:9]), ([.5] * v.BANDS, line[:9]))
        self.assertEqual(v.frame(b"oops\n1 2\n"), (None, b""))
        self.assertTrue(v.short({"mpris:length": "60000000"}, ""))
        self.assertFalse(v.short({"mpris:length": "60000000"}, "https://youtube.com/watch?v=1"))
        self.assertEqual((v.clock(65), v.clock(3700)), ("1:05", "1:01:40"))
        desk = v.Covered.__new__(v.Covered)
        desk.spaces, desk.on = {}, False
        self.assertTrue(desk.take({"WorkspacesChanged": {"workspaces": [{"id": 1, "output": "e", "is_active": True, "active_window_id": 4}, {"id": 2, "output": "e", "is_active": False, "active_window_id": None}]}}))
        self.assertTrue(desk.take({"WorkspaceActivated": {"id": 2, "focused": True}}))
        self.assertFalse(desk.on)

    def test_the_last_output_of_a_terminal(self):
        import re
        source = (Path(__file__).resolve().parents[1] / ".local/bin/s10-hand").read_text()
        part = {"re": re}
        exec(source[source.index("PROMPT = re.compile"):source.index("def terminal_text")], part)
        text = "\n~ took 5s\n❯ ls\na\nb\n\n~\n❯ make\nok 1\n\nok 2\n\n~/x took 2s\n❯ \n"
        self.assertEqual(part["last_output"](text), ("ok 1\n\nok 2", 1))
        self.assertEqual(part["last_output"](text, 3), ("❯ ls\na\nb\n\n❯ make\nok 1\n\nok 2", 2))
        self.assertEqual(part["last_output"]("no prompt\nhere\n"), ("no prompt\nhere", 0))
        self.assertEqual(part["last_output"]("user@pc:~$ date\nMonday\n"), ("Monday", 1))
        config = (Path(__file__).resolve().parents[1] / ".config/ghostty/config").read_text()
        self.assertIn("write_screen_file:copy", config)      # the scrollback file leaves out what is still on the screen: the last commands

    def test_how_much_of_the_terminal(self):
        for said, want in {
            "Copy the last two or three comments output and paste it to Claude.": {"last": 3}, "copy the output of the last 2 commands and paste to cloud": {"last": 2},
            "Copy the last three commands. Output N. Paste it to Claude.": {"last": 3}, "copy everything from the terminal. Paste it to Claude.": {"whole": True},
            "copy last command output to claude": {"last": 1}, "copy the last 20 lines from terminal and paste it in claude": {"lines": 20},
        }.items():
            steps = self.b.reflexes(said)
            self.assertEqual([k for k, _ in steps], ["copy", "paste"], said)
            self.assertEqual(self.b.amount(steps[0][1].replace("\n", " ")), want, said)

    def test_the_whole_youtube_sentence(self):
        """"Open Brave" was done and the rest was lost."""
        r = self.b.reflexes
        for said in ("Open Brave on the existing YouTube tab, search Brawlhalla and play the first video.",
                     "Open Brave. On the existing YouTube tab, search Brawlhalla. And play the first video.",
                     "Open Brave, and the existing YouTube tab. Search Brawlhalla, and play the first video."):
            self.assertEqual(r(said), [("watch", "Brawlhalla\n1\ntab")], said)
        self.assertEqual(r("search lofi on youtube and play the second one"), [("watch", "lofi\n2\n")])
        self.assertEqual(r("play the first video"), [("pick", "1")])
        self.assertEqual(r("play the next song"), [("media", "next")])
        self.assertEqual(self.b.begin("open brave and answer the mail from Asha"), [("app", "brave")])

    def test_it_plays_the_first_video_in_the_open_tab(self):
        rows = ('t1 page_tab "Inbox" ("click") 0,40,200,36', 't2 page_tab "lofi - YouTube" ("click") 200,40,200,36', 'x0 link "Sponsored: Raid 30 seconds" ("click") 400,220,600,40',
                'x1 link "Brawlhalla Trailer by Ubisoft 2,345 views 1 minute, 32 seconds" ("click") 400,420,600,48', 'x2 link "Brawlhalla ranked 99K views 12 minutes" ("click") 400,700,600,48')
        agent = self.agent([], rows, title="Inbox - Brave")
        agent.windows = lambda: [{"id": 1, "app_id": "brave-browser", "title": "Inbox - Brave", "is_focused": True}]
        call = agent.hand.call

        def played(tool, wait=0, **a):
            data = call(tool, wait, **a)
            if tool == "desktop_state" and ("activate_element", {"element": "x1", "expect": {"window_id": 1}}) in agent.hand.calls:
                data[0]["windows"][0]["title"] = "Brawlhalla Trailer - YouTube"
            return data
        agent.hand.call = played
        self.assertEqual(agent.run("on the existing youtube tab search brawlhalla and play the first video"), "Playing Brawlhalla Trailer.")
        self.assertEqual([c[1]["element"] for c in agent.hand.calls if c[0] == "activate_element"], ["t2", "x1"])
        self.assertEqual(agent.mind.prompts, [])

    def test_talk_with_others_is_no_task(self):
        for said in ("open brave", "volume 40", "search for shoes on amazon", "and then close it", "what is on my screen"):
            self.assertTrue(self.b.wanted(said), said)
        for said in ("yeah so mom made dinner", "he said he is coming", "okay", "hmm"):
            self.assertFalse(self.b.wanted(said), said)

    def test_it_waits_while_you_speak(self):
        import threading
        import time
        agent = self.agent([])
        self.addCleanup(agent.hold.clear)
        agent.hold.set()
        threading.Timer(.2, agent.hold.clear).start()
        began = time.monotonic()
        agent.check()
        self.assertGreater(time.monotonic() - began, .15)

    def test_an_unfinished_sentence_gets_more_time(self):
        import re
        source = (Path(__file__).resolve().parents[1] / ".local/bin/s10-hand-ear").read_text()
        part = {"re": re}
        exec(source[source.index("WAIT, LONGEST"):source.index("def say(")], part)
        wait = [part["patience"](t) for t in ("Search for shoes on Amazon.", "Open Brave.", "Open Brave and.", "Copy the last three commands output and")]
        self.assertEqual(wait, [1.0, 1.4, 2.2, 2.2])

    def test_buttons_by_name_need_no_ai(self):
        rows = ('e1 button "Compose" ("click") 10,10,80,30', 'e2 button "Send" ("click") 10,50,80,30', 'e3 button "Send feedback" ("click") 10,90,80,30')
        agent = self.agent([], rows)
        self.assertEqual(agent.run("click on compose"), "Pressed Compose.")
        self.assertEqual(agent.run("press the send button"), "Pressed Send.")
        self.assertEqual((agent.view.asked, agent.mind.prompts), ([], []))      # you said the name of the button yourself
        agent = self.agent([{"action": "ask", "text": "Which one?"}], ('e1 button "Reply" ("click") 1,1,9,9', 'e2 button "Reply" ("click") 1,50,9,9'))
        with self.assertRaises(self.b.Unsure):
            agent.find("reply", self.b.parse_elements({"elements": [self.row(x) for x in ('e1 button "Reply" ("click") 1,1,9,9', 'e2 button "Reply" ("click") 1,50,9,9')]}))

    def test_what_is_worth_a_question(self):
        for name in ("Send", "Pay now", "Delete chat", "Place your order", "Apply now", "Post", "Unsubscribe"):
            self.assertTrue(self.b.RISKY.search(name), name)
        for name in ("Format", "Find and replace", "Sort order", "View post", "Apply filters", "Reset filters"):
            self.assertFalse(self.b.RISKY.search(name), name)

    def test_no_allow_changes_only_this_program(self):
        b = self.b
        with tempfile.TemporaryDirectory() as home:
            old = b.HOME, b.STORE
            self.addCleanup(lambda: (setattr(b, "HOME", old[0]), setattr(b, "STORE", old[1])))
            b.HOME, b.STORE = Path(home), Path(home) / "store"
            yours = b.HOME / ".config/niri-computer-use/policy.toml"
            yours.parent.mkdir(parents=True)
            b.STORE.mkdir()
            yours.write_text('confirm_lease = true\ndeny_input_app_ids = ["com.mitchellh.ghostty"]\n')
            self.assertIsNone(b.screen_env())                # you did not ask for it: your file counts
            (b.STORE / "no-allow").touch()
            own = Path(b.screen_env()["XDG_CONFIG_HOME"]) / "niri-computer-use/policy.toml"
            self.assertEqual(own.read_text(), 'confirm_lease = false\nnotify_on_lease = false\ndeny_input_app_ids = ["com.mitchellh.ghostty"]\n')
            self.assertIn("confirm_lease = true", yours.read_text())

    def test_long_notifications_are_cut(self):
        import json
        import re
        import runpy
        root = Path(__file__).resolve().parents[1]
        rules = json.loads((root / ".config/swaync/config.json").read_text())
        long, short = "\n".join(f"mail {i}" for i in range(60)), "Hello\nhow are you?\nBye"
        for rule in (rules["notification-visibility"]["long-lists"], rules["scripts"]["long-lists"]):
            self.assertTrue(re.search(rule["body"], long))
            self.assertFalse(re.search(rule["body"], short))
        cut = runpy.run_path(str(root / ".local/bin/s10-notify-short"))["shorten"](long)
        self.assertEqual(cut, "mail 0\nmail 1\nmail 2\nand 57 more")
        self.assertFalse(re.search(rule["body"], cut))      # so it does not go round in circles

    def test_it_asks_before_it_sends(self):
        rows = ('e1 button "Send" ("click") 10,10,80,30',)
        go = [{"action": "click", "number": 1}, {"action": "done", "text": "Sent."}]
        agent = self.agent(list(go), rows)
        self.assertEqual(agent.run("answer Asha"), "Sent.")
        self.assertEqual(len(agent.view.asked), 1)
        self.assertEqual(agent.memory.data["tasks"][0]["steps"], ['click button "Send"'])
        agent.wrong()                                      # "That was wrong": it stops being an example
        self.assertEqual(agent.memory.data["tasks"], [])
        agent = self.agent(list(go), rows, yes=False)
        with self.assertRaises(self.b.Stopped):
            agent.run("answer Asha")
        self.assertNotIn("activate_element", [c[0] for c in agent.hand.calls])

    def test_the_second_time_needs_no_ai(self):
        rows = ('e1 button "Compose" ("click") 10,10,80,30', 'e2 button "Send" ("click") 10,50,80,30')
        agent = self.agent([{"action": "click", "number": 1}, {"action": "click", "number": 2}, {"action": "done", "text": "ok"}, {"action": "done", "text": "ok"}], rows)
        agent.run("tell Asha yes")
        first = len(agent.mind.prompts)
        agent.hand.calls.clear()
        self.assertEqual(agent.run("Tell Asha yes, please"), "Done, the same way as last time.")
        self.assertEqual([c[1]["element"] for c in agent.hand.calls if c[0] == "activate_element"], ["e1", "e2"])
        self.assertEqual(len(agent.mind.prompts) - first, 1)      # only the check at the end
        self.assertEqual(len(agent.view.asked), 2)         # remembered or not: it asks before it sends
        move = {"action": "click", "role": "button", "name": "Gone"}
        self.assertEqual(agent.again(move, ""), ("click", "not there"))

    def test_it_counts_itself(self):
        self.assertEqual([self.b.sums(t) for t in ("what is 48 times 12", "15 percent of 240", "9 x 9", "2026-12-30", "what is this", "1/0", "9**9")],
                         ["48 × 12 = 576", "15% of 240 = 36", "9 × 9 = 81", None, None, None, None])

    def test_loops_are_understood(self):
        want = {"check my mail every 5 minutes until Asha answers": ("check my mail", 300, 0, "Asha answers"), "press refresh 3 times": ("press refresh", 0, 3, ""),
                "skip the song again and again": ("skip the song", 0, 0, ""), "reload the page every 1 second": ("reload the page", 5, 0, "")}
        for text, (task, every, times, until) in want.items():
            self.assertEqual(self.b.loop(text), {"task": task, "every": every, "times": times, "until": until}, text)
        for text in ("open brave", "set volume to 40", "when I say x, press refresh 3 times", "remember that I run every day", "type it three times"):
            self.assertIsNone(self.b.loop(text), text)

    def test_loops_end(self):
        agent = self.agent([])
        self.assertEqual(agent.run("volume 40 3 times"), "Done 3 times.")
        self.assertEqual(len(self.ran), 3)
        said = [False, False, True]                        # true in the third round
        agent = self.agent([])
        agent.true_now = lambda what: said.pop(0)
        self.assertEqual(agent.run("next song every 5 seconds until the song is Kesariya"), "The song is Kesariya: yes, after 3 rounds.")
        agent = self.agent([])
        agent.sh = lambda *_: False
        with self.assertRaises(self.b.Trouble):            # it does not run into the wall for hours
            agent.run("next song again and again")

    def test_it_reads_what_an_app_does_not_name(self):
        b = self.b
        agent = self.agent([{"action": "click", "number": 2}, {"action": "done", "text": "ok"}], (), app="org.telegram.desktop")
        call, shot = agent.hand.call, {"screenshot_ref": "s1", "scale": .5, "width": 960, "height": 540, "output_origin": {"x": 0, "y": 0}}
        agent.hand.call = lambda tool, wait=0, **a: (agent.hand.calls.append((tool, a)) or (dict(shot), "", "png")) if tool == "screenshot" else call(tool, **a)
        agent.eyes = type("Eyes", (), {"there": lambda _: True, "read": lambda _, png, zone=None: [["cpu 4%", 300, 5, 40, 10], ["Tell me", 480, 40, 60, 20],
                                                                                      ["Asha", 50, 200, 40, 20], ["Rahul K", 50, 240, 60, 20]]})()
        agent.panel = (676, 0, 568, 170)
        self.assertEqual([e["name"] for e in agent.look("open Rahul")[2]], ["Asha", "Rahul K"])      # not the bar, not its own panel
        agent.run("open the chat with Rahul")
        self.assertEqual([c[1] for c in agent.hand.calls if c[0] == "click"], [{"screenshot_ref": "s1", "x": 80, "y": 250}])
        self.assertEqual(b.Agent.describe([], None, []).count("ELEMENTS"), 1)

    def test_typed_text_finds_its_field(self):
        fields = [{"name": "Inbox", "states": ""}, {"name": "Search mail", "states": "editable"}, {"name": "Body", "states": "editable"}]
        fix = self.b.Agent.straighten
        self.assertEqual(fix({"action": "type", "text": "bank"}, fields)["number"], 2)
        fields[2]["states"] = "editable,focused"
        self.assertEqual(fix({"action": "type", "text": "bank"}, fields)["action"], "type")

    def test_your_own_commands(self):
        agent = self.agent([])
        self.assertIn("now means", agent.run("When I say study mode, open code and set volume to 20"))
        agent.run("Study mode.")
        self.assertIn(("niri", "msg", "action", "spawn", "--", "gtk-launch", "code-oss"), self.ran)
        self.assertIn(("pactl", "set-sink-volume", "@DEFAULT_SINK@", "20%"), self.ran)

    def test_enter_in_a_chat_is_sending(self):
        for step in ({"action": "type", "text": "hi", "enter": True}, {"action": "key", "keys": "Return"}):
            agent = self.agent([step], app="org.telegram.desktop", yes=False)
            with self.assertRaises(self.b.Stopped):
                agent.run("say hi to Rahul")
            self.assertFalse({"type_text", "key"} & {c[0] for c in agent.hand.calls})

    def test_never_passwords_never_terminals(self):
        agent = self.agent([{"action": "write", "number": 1, "text": "x"}], ('e1 password_text "Password" [editable] ("activate") 1,1,9,9',))
        with self.assertRaises(self.b.Trouble):
            agent.run("log me in")
        agent = self.agent([{"action": "type", "text": "rm -rf x", "enter": True}, {"action": "done", "text": "ok"}], app="com.mitchellh.ghostty")
        agent.run("clean up my files")
        self.assertNotIn("type_text", [c[0] for c in agent.hand.calls])
        for fact in ("my password is x", "my card number is 1"):
            with self.assertRaises(self.b.Trouble):
                agent.memory.remember(fact)

    def test_the_screen_never_leaves_the_laptop(self):
        for url in ("http://example.com:11434", "https://api.example.com"):
            with self.assertRaises(self.b.Trouble):
                self.b.Mind(url)

    def test_what_you_said_reaches_the_model(self):
        agent = self.agent([{"action": "done", "text": "ok"}], ('- label "Inbox"',))
        agent.memory.remember("Asha is my manager")
        agent.memory.wishes = lambda: "Write short mails."
        agent.run("reply to this mail and say thank you")
        for part in ("Asha is my manager", "Write short mails.", "TASK: reply to this mail and say thank you", "- Inbox"):
            self.assertIn(part, agent.mind.prompts[0])

    def test_the_exam_can_tell_good_from_bad(self):
        class Lazy:
            def warm(self):
                pass

            def ask(self, *_):
                return {"action": "click", "number": 1}
        self.assertLess(self.b.exam(Lazy())[0], 6)
        for goal, _done, (_w, _h, elements, texts), good in self.b.EXAM:      # every right answer exists on its screen
            for action, word in good:
                if action in ("click", "write") and word not in ("usb", "arjun", "a@example.com", "15000"):
                    self.assertTrue(any(word in e["name"].lower() for e in elements), goal)

    def test_it_works_on_another_desktop_too(self):
        """Without the programs of this one: what most people have for the same job, else a clear answer. Never a crash."""
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(self.b, "HOME", Path(folder)), mock.patch.object(self.b, "__file__", folder + "/bin/x"):
            with mock.patch.object(self.b.shutil, "which", lambda name: name if name in ("pavucontrol", "rofi") else None):
                self.assertEqual(self.b.program("s10-audio"), ["pavucontrol"])
                self.assertEqual(self.b.program("launcher"), ["rofi", "-show", "drun"])
                for name, says in (("s10-wifi", "nm-connection-editor"), ("s10-dash-toggle", "not on this computer")):
                    with self.assertRaisesRegex(self.b.Trouble, says):
                        self.b.program(name)
                agent = self.agent([])
                ran = []
                agent.sh = lambda *args: ran.append(args) or True
                self.b.Agent.do(agent, "volume", "up 10")
                self.b.Agent.do(agent, "brightness", "40")
                self.assertEqual(ran, [("wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "10%+"), ("brightnessctl", "-q", "-n1%", "set", "40%")])

    def test_the_box_never_opens_a_whole_home(self):
        """Cloned to ~/agent, the program sits in ~/agent/bin: anything above that folder would be your documents."""
        source = Path(self.b.__file__).read_text()
        self.assertTrue("[Path(__file__).resolve().parent]" in source)
        self.assertFalse("__file__).resolve().parent.parent" in source or "__file__).resolve().parents" in source)

    def test_the_check_counts_without_control(self):
        """Without control of the desktop there are no references, and a tiled window has no places. The buttons are there all the same."""
        data = {"elements": [{"name": "Send", "actions": ["click"], "element_ref": None}, {"name": "Only a label"}, {"name": "", "actions": ["click"]}]}
        self.assertEqual((self.b.named(data), self.b.named({"error": "not_accessible"})), (1, 0))
        self.assertFalse(self.b.parse_elements(data)[0]["can"])

    def test_the_lock_box(self):
        """In its own process, because the box cannot be opened again."""
        import subprocess
        import sys
        code = """
import os, socket, sys
import types
from pathlib import Path
sys.dont_write_bytecode = True
b = types.ModuleType("b")
b.__file__ = sys.argv[1]
exec(Path(sys.argv[1]).read_text(), b.__dict__)
secret = Path.home() / "Downloads/id.txt"
secret.parent.mkdir(); secret.write_text("x")
if not b.box():
    print("no landlock"); sys.exit()
out = []
for what in (secret.read_text, lambda: (Path.home() / "Documents").mkdir(), lambda: socket.create_connection(("127.0.0.1", 80), 1)):
    try:
        what(); out.append("open")
    except PermissionError:
        out.append("shut")
(b.STORE / "memory.json").write_text("{}")
print(*out)
"""
        with tempfile.TemporaryDirectory(dir=Path.home()) as home:
            env = {**os.environ, "HOME": home}
            env.pop("XDG_DATA_HOME", None)
            env.pop("XDG_RUNTIME_DIR", None)
            done = subprocess.run([sys.executable, "-W", "ignore", "-c", code, str(Path(self.b.__file__))], capture_output=True, text=True, env=env)
        self.assertIn(done.stdout.strip(), ("shut shut shut", "no landlock"), done.stderr)


class QuietBootTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[1]
    ENTRY = ("# Created by: archinstall\ntitle   Arch Linux (linux)\nlinux   /vmlinuz-linux\ninitrd  /initramfs-linux.img\n"
             "options root=PARTUUID=abc-1 rw quiet splash loglevel=4 mem_sleep_default=deep nvidia-drm.modeset=1\n")

    def run_it(self, tmp, *args):
        import os, subprocess
        return subprocess.run(["bash", str(self.ROOT / ".local/bin/s10-quiet"), *args], env=dict(os.environ, S10_ROOT=tmp), capture_output=True, text=True)

    def test_adds_words_keeps_the_rest_and_undoes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp, "boot/loader/entries")
            folder.mkdir(parents=True)
            main, lts = folder / "a_linux.conf", folder / "a_linux-lts.conf"
            main.write_text(self.ENTRY)
            lts.write_text(self.ENTRY.replace("vmlinuz-linux", "vmlinuz-linux-lts"))
            before = lts.read_text()
            for _ in range(2):                          # the second run changes nothing
                self.assertEqual(self.run_it(tmp).returncode, 0)
                words = main.read_text().splitlines()[-1].split()
                self.assertEqual(len(words), len(set(words)))
                for word in ("root=PARTUUID=abc-1", "rw", "quiet", "splash", "mem_sleep_default=deep", "nvidia-drm.modeset=1", "loglevel=3"):
                    self.assertIn(word, words)
                self.assertNotIn("loglevel=4", words)
                self.assertEqual(main.read_text().splitlines()[:-1], self.ENTRY.splitlines()[:-1])
            self.assertEqual(lts.read_text(), before)
            self.assertEqual(self.run_it(tmp, "--undo").returncode, 0)
            self.assertEqual(main.read_text(), self.ENTRY)
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["a_linux-lts.conf", "a_linux.conf"])

    def test_strange_entry_is_left_alone(self):
        for text in (self.ENTRY.replace("root=PARTUUID=abc-1 ", ""), self.ENTRY + "options extra\n"):
            with tempfile.TemporaryDirectory() as tmp:
                entry = Path(tmp, "boot/loader/entries/a.conf")
                entry.parent.mkdir(parents=True)
                entry.write_text(text)
                self.assertNotEqual(self.run_it(tmp).returncode, 0)
                self.assertEqual(entry.read_text(), text)


class CleanTests(unittest.TestCase):
    def test_only_copies_that_git_has_are_deleted(self):
        import os, subprocess
        with tempfile.TemporaryDirectory() as tmp:
            home, repo, down = (Path(tmp, n) for n in ("home", "repo", "home/Downloads"))
            for folder in (home / ".cache/yay", repo, down / "folder"):
                folder.mkdir(parents=True)
            git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
            (repo / "config.kdl").write_text("old\n")
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            for text in ("old\n", "new\n"):
                (repo / "config.kdl").write_text(text)
                subprocess.run([*git, "add", "-A"], check=True)
                subprocess.run([*git, "commit", "-qm", "x"], check=True)
            (down / "config_1.kdl").write_text("old\n")
            (down / "config_2.kdl").write_text("mine\n")
            (down / "resume.pdf").write_text("resume\n")
            (down / "folder/config.kdl").write_text("old\n")
            (home / ".cache/yay/x").write_text("x" * 5000)
            for part in ("files", "info"):
                (home / ".local/share/Trash" / part).mkdir(parents=True)
            for name in ("old.pdf", "resume today.pdf"):
                (home / ".local/share/Trash/files" / name).write_text("x")
                (home / ".local/share/Trash/info" / f"{name}.trashinfo").write_text("x")
            os.utime(home / ".local/share/Trash/info/old.pdf.trashinfo", (1, 1))
            env = dict(os.environ, HOME=str(home), S10_REPO=str(repo), S10_DOWNLOADS=str(down))
            script = str(Path(__file__).resolve().parents[1] / ".local/bin/s10-clean")
            subprocess.run(["bash", script], env=env, input="n\n", text=True, capture_output=True)
            self.assertTrue((down / "config_1.kdl").exists())
            subprocess.run(["bash", script], env=env, input="y\n", text=True, capture_output=True)
            left = sorted(str(p.relative_to(down)) for p in down.rglob("*") if p.is_file())
            self.assertEqual(left, ["config_2.kdl", "folder/config.kdl", "resume.pdf"])
            self.assertFalse((home / ".cache/yay").exists())
            self.assertEqual([p.name for p in (home / ".local/share/Trash/files").iterdir()], ["resume today.pdf"])


class SafetyTests(unittest.TestCase):
    def test_no_script_restarts_journald(self):
        """Restarting journald from a live desktop kills every app niri started (grey screen, 29 Dec)."""
        import re
        root = Path(__file__).resolve().parents[1]
        for f in (root / ".local/bin").iterdir():
            if f.is_file():
                text = f.read_text(errors="ignore")
                self.assertIsNone(re.search(r"(restart|stop)\s+systemd-journald", text), f.name)


class LightPanelTests(unittest.TestCase):
    def setUp(self):
        import os
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for name, top in (("acpi_video0", 10), ("intel_backlight", 19200)):
            d = self.root / "backlight" / name
            d.mkdir(parents=True)
            (d / "max_brightness").write_text(str(top))
            (d / "brightness").write_text("0")
        os.environ["S10_SYS"] = str(self.root)
        self.addCleanup(os.environ.pop, "S10_SYS")
        self.addCleanup(self.tmp.cleanup)
        script = Path(__file__).resolve().parents[1] / ".local/bin/s10-bright-panel"
        self.panel = runpy.run_path(str(script), run_name="s10_bright_panel")

    def test_uses_the_real_screen_and_clamps(self):
        screen = self.panel["Light"].screen()
        self.assertEqual(screen.path.name, "intel_backlight")
        screen.set_raw(999999)
        self.assertEqual(screen.raw(), 19200)

    def test_keyboard_commands_and_default_white(self):
        aura = self.panel["Aura"].__new__(self.panel["Aura"])
        aura.colour, aura.effect = "ffffff", "static"
        self.assertEqual(aura.command(), ["asusctl", "aura", "effect", "static", "-c", "ffffff"])
        aura.effect = "breathe"
        self.assertEqual(aura.command()[4:], ["--colour", "ffffff", "--colour2", "000000", "--speed", "low"])
        self.assertEqual(self.panel["SWATCHES"][0], "ffffff")

    def test_menu_never_builds_rows_with_printf(self):
        """'100%' + newline inside a printf format dropped every row after the first (29 Dec)."""
        text = (Path(__file__).resolve().parents[1] / ".local/bin/s10-bright").read_text()
        self.assertNotIn('printf "$', text)


class DesktopWatchTests(unittest.TestCase):
    def test_covered_follows_windows_and_workspaces(self):
        d = module["Desktop"]
        space = lambda i, active, win: {"id": i, "output": "eDP-1", "is_active": active, "active_window_id": win}
        d.feed({"WorkspacesChanged": {"workspaces": [space(1, True, None), space(2, False, 7)]}})
        self.assertFalse(d.covered)
        d.feed({"WorkspaceActivated": {"id": 2, "focused": True}})
        self.assertTrue(d.covered)
        d.feed({"WorkspaceActiveWindowChanged": {"workspace_id": 2, "active_window_id": None}})
        self.assertFalse(d.covered)


class OneInFrontTests(unittest.TestCase):
    """Nothing opens on top of something that is still open."""

    def test_every_popup_makes_room(self):
        here = Path(__file__).resolve().parents[1]
        text = {n: (here / ".local/bin" / n).read_text() for n in ("s10-panels", "s10-bright", "s10-bright-panel", "s10-dash", "s10-hand", "s10-widgets")}
        keys = (here / ".config/niri/config.kdl").read_text()
        for name, where in (("bright", text["s10-bright"]), ("dash", text["s10-dash"]), ("widgets", text["s10-widgets"]), ("hand", keys), ("clipboard", keys)):
            self.assertRegex(where, rf"front.{{1,8}}'{name}'", name)
        for action, program in (("close", "s10-bright-panel"), ("hide", "s10-dash"), ("rest", "s10-hand")):
            self.assertIn(f'SimpleAction.new("{action}", None)', text[program], program)
        self.assertIn('"SubscribeV2"', text["s10-panels"])

    def test_cancelling_the_clipboard_menu_keeps_what_you_copied(self):
        here = Path(__file__).resolve().parents[1]
        for name in (".config/niri/config.kdl", ".local/bin/s10-launchpad", ".local/bin/quick-actions"):
            self.assertNotIn("-p clipboard | cliphist", (here / name).read_text(), name)


class BatteryAlertTests(unittest.TestCase):
    def test_each_level_warns_once_and_charger_rearms(self):
        alert = module["BatteryAlert"]
        alert.warned = 101
        at = lambda pct, ac=False: alert.check({"charge": pct, "ac": ac, "raw": "Charging" if ac else "Discharging", "eta": "20m left"})
        self.assertIsNone(at(21))
        self.assertEqual(at(20)[0], "normal")
        self.assertIsNone(at(19))
        self.assertEqual(at(10)[0], "critical")
        self.assertIsNone(at(11))
        self.assertIn("Plug in now", at(4)[1])
        self.assertIsNone(at(3))
        self.assertIsNone(at(3, ac=True))
        self.assertIsNotNone(at(15))


class LockSafetyTests(unittest.TestCase):
    root = Path(__file__).resolve().parents[1]

    def test_unlock_has_one_guarded_path(self):
        ui = (self.root / ".local/bin/s10-lock-ui").read_text()
        self.assertEqual(ui.count(".unlock()"), 1)
        self.assertIn("if accepted is True:", ui)

    def test_boot_lock_needs_no_run_permission_and_background_is_black(self):
        niri = (self.root / ".config/niri/config.kdl").read_text()
        self.assertIn('spawn-sh-at-startup "sh ~/.local/bin/s10-session-start"', niri)
        self.assertIn('background-color "#000000"', niri)
        self.assertIn('sh "$HOME/.local/bin/s10-lock" -f', (self.root / ".local/bin/s10-session-start").read_text())
        self.assertIn('/usr/bin/python3 "$BIN/s10-lock-ui"', (self.root / ".local/bin/s10-lock").read_text())

    def test_everything_locks_through_the_safety_net(self):
        for f in (".config/niri/config.kdl", ".local/bin/s10-awake", ".local/bin/s10-powerscreen", ".local/bin/quick-actions",
                  ".local/bin/s10-session-start"):
            text = (self.root / f).read_text()
            self.assertIn("s10-lock", text, f)
            self.assertNotIn('"hyprlock"', text, f)


class LockInfoTests(unittest.TestCase):
    def setUp(self):
        script = Path(__file__).resolve().parents[1] / ".local/bin/s10-lockinfo"
        self.lock = runpy.run_path(str(script), run_name="s10_lockinfo")
        self.g = self.lock["now"].__globals__

    def test_battery_time_left_and_low_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            bat = Path(tmp, "BAT1")
            bat.mkdir()
            for k, v in dict(capacity=12, status="Discharging", charge_now=3000000, charge_full=4000000, current_now=2000000).items():
                (bat / k).write_text(str(v))
            self.g["POWER"] = Path(tmp)
            out = self.lock["battery"]()
        self.assertIn("1h 30m left", out)
        self.assertIn(self.g["RED"], out)

    def test_track_is_escaped_and_playing_wins(self):
        import xml.dom.minidom
        fake = type("R", (), {"stdout": "mpv\tPaused\tOld\tX\t1\t2\nspotify\tPlaying\tA & B <live>\tR&B\t50\t100\n"})()
        with mock.patch.object(self.g["subprocess"], "run", return_value=fake):
            out = self.lock["now"]()
        xml.dom.minidom.parseString(f"<a>{out}</a>")
        self.assertIn("A &amp; B &lt;live&gt;", out)


if __name__ == "__main__":
    unittest.main()
