"""Tests for link_admin.py: which tabs KITT LINK shows (admin tabs only in admin mode), the number keys,
the --tab rule, ordering beer from KITT LINK, and the text of the Users & totals and Roster tabs.
Temporary folders and made-up names only; no hardware, no real password."""

import datetime as dt
import json
import pathlib
import tempfile
import unittest

from services.pi_services import kitt_backup as kb
from services.pi_services import kitt_users as ku
from services.pi_services import link_admin as lad
from services.pi_services import link_locos as llo
from services.pi_services import link_monitor as lm

NOW = dt.datetime(2026, 12, 10, 15, 0).astimezone()


class TabTests(unittest.TestCase):
    def test_admin_tabs_only_in_admin_mode(self) -> None:
        normal = lad.visible_tabs(False)
        self.assertEqual(normal, ("monitor", "sensors", "system", "wiring", "schedule", "statistics", "orders",
                                  "console"))
        self.assertEqual(lad.TAB_TITLES["orders"], "Orders")
        self.assertEqual(lad.visible_tabs(True), tuple(t for t in lad.TABS if t not in lad.DEVELOPER_TABS))
        self.assertEqual(lad.visible_tabs(True, developer=True), lad.TABS)
        for tab in lad.ADMIN_TABS:
            self.assertNotIn(tab, normal)
        self.assertNotIn("debug", lad.TABS)
        self.assertEqual(lad.TAB_TITLES["test"], "Test & routes")

    def test_developer_tabs_only_behind_the_preview_gate(self) -> None:
        """Cirkitt Designer is a developer-mode tab; until developer mode exists it shows only with
        --cirkitt-preview (the placeholder gate), in normal or admin mode alike."""
        self.assertEqual(lad.DEVELOPER_TABS, ("cirkitt",))
        self.assertEqual(lad.TAB_TITLES["cirkitt"], "Cirkitt Designer")
        self.assertNotIn("cirkitt", lad.visible_tabs(False))
        self.assertNotIn("cirkitt", lad.visible_tabs(True))
        self.assertIn("cirkitt", lad.visible_tabs(False, developer=True))
        self.assertNotIn("users", lad.visible_tabs(False, developer=True))
        self.assertIn("--cirkitt-preview", lad.check_tab_arg("cirkitt", False, False))
        self.assertIn("--cirkitt-preview", lad.check_tab_arg("cirkitt", True, True))
        self.assertEqual(lad.check_tab_arg("cirkitt", False, False, developer=True), "")
        twelve = lad.visible_tabs(True, developer=True)
        self.assertEqual(len(twelve), 12)
        self.assertEqual(lad.keys_text(twelve), "1-9, 0, - (first 11)")      # no key for the twelfth tab
        self.assertIsNone(lad.tab_for_key("x", twelve))
        self.assertIn("admin mode", lad.check_tab_arg("users", False, False, developer=True))

    def test_a_running_lap_keeps_its_stop_button_in_view(self) -> None:
        shown = lad.visible_tabs(False, lap_running=True)
        self.assertIn("test", shown)
        self.assertNotIn("users", shown)
        self.assertNotIn("roster", shown)

    def test_lap_terminal_keys_only_in_admin_mode(self) -> None:
        self.assertEqual(lad.lap_key(True, False, "G"), lad.LAP_KEY_TO_LAP)
        self.assertEqual(lad.lap_key(True, True, "c"), lad.LAP_KEY_TO_LAP)     # Ctrl-C reaches the lap itself
        for key in ("G", "O", "N", "Return", "y"):
            self.assertEqual(lad.lap_key(False, False, key), lad.LAP_KEY_DROP)  # no GO outside admin mode
        self.assertEqual(lad.lap_key(False, True, "c"), lad.LAP_KEY_STOP)
        self.assertEqual(lad.lap_key(False, True, "C"), lad.LAP_KEY_STOP)

    def test_gui_admin_handlers_check_again_after_their_question(self) -> None:
        """A confirm dialog may stay open past the idle re-lock: Delete and Restore check admin mode again
        once it is answered."""
        import ast

        source = (lm.REPO / "services" / "pi_services" / "link_monitor_gui.py").read_text()
        functions = {node.name: node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.FunctionDef)}

        def calls(fn: ast.FunctionDef, name: str):
            return [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Name) and n.func.id == name]

        for handler in ("delete_clicked", "restore_clicked"):
            fn = functions[handler]
            asked = calls(fn, "confirm")
            self.assertEqual(len(asked), 1, handler)
            self.assertTrue(any(line > asked[0] for line in calls(fn, "admin_allowed")), handler)

    def test_number_keys_only_reach_shown_tabs(self) -> None:
        normal = lad.visible_tabs(False)
        self.assertEqual(lad.tab_for_key("1", normal), "monitor")
        self.assertEqual(lad.tab_for_key("7", normal), "orders")
        self.assertEqual(lad.tab_for_key("8", normal), "console")
        self.assertIsNone(lad.tab_for_key("9", normal))
        self.assertIsNone(lad.tab_for_key("0", normal))
        self.assertIsNone(lad.tab_for_key("minus", normal))
        admin = lad.visible_tabs(True)
        self.assertEqual(lad.tab_for_key("9", admin), "test")
        self.assertEqual(lad.tab_for_key("0", admin), "users")
        self.assertEqual(lad.tab_for_key("minus", admin), "roster")      # the eleventh tab
        self.assertIsNone(lad.tab_for_key("x", admin))
        self.assertEqual(lad.keys_text(normal), "1-8")
        self.assertEqual(lad.keys_text(admin), "1-9, 0, -")
        self.assertEqual(lad.keys_text(lad.visible_tabs(False, lap_running=True)), "1-9")
        self.assertEqual(lad.check_tab_arg("orders", False, False), "")      # the Orders tab is for everyone

    def test_tab_argument(self) -> None:
        self.assertEqual(lad.check_tab_arg("statistics", False, False), "")
        self.assertEqual(lad.check_tab_arg("console", False, False), "")
        for tab in lad.ADMIN_TABS:
            self.assertIn("admin mode", lad.check_tab_arg(tab, False, False))
            self.assertIn("admin mode", lad.check_tab_arg(tab, True, False))
            self.assertEqual(lad.check_tab_arg(tab, True, True), "")
        self.assertIn("needs --snapshot", lad.check_tab_arg("users", False, True))
        self.assertIn("needs --snapshot", lad.check_tab_arg("monitor", False, True))

    def test_parser_knows_the_tabs_and_no_debug_tab(self) -> None:
        parser = lm.build_parser()
        args = parser.parse_args(["--gui", "--tab", "users", "--snapshot", "/tmp/x.png", "--snapshot-admin"])
        self.assertEqual(args.tab, "users")
        self.assertTrue(args.snapshot_admin)
        with self.assertRaises(SystemExit):
            parser.parse_args(["--gui", "--tab", "debug"])

    def test_gui_refuses_an_admin_tab_without_a_snapshot(self) -> None:
        from services.pi_services import link_monitor_gui as gui

        for argv in (["--gui", "--demo", "--tab", "test"], ["--gui", "--demo", "--tab", "users", "--snapshot-admin"]):
            args = lm.build_parser().parse_args(argv)
            self.assertEqual(gui.run_gui(args), 2)

    def test_banner(self) -> None:
        text = lad.banner_text("pi", 14 * 60 + 5)
        self.assertTrue(text.startswith("ADMIN MODE · pi · re-locks after 15 min idle"))
        self.assertIn("15 min left", text)
        self.assertIn("test snapshot only", lad.banner_text("pi", 0, snapshot=True))


class OrderAndUsersTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self._tmp.name) / "data"
        seed = pathlib.Path(self._tmp.name) / "staff.json"
        seed.write_text(json.dumps({"staff": ["Alex Moss", "Jordan Hale"]}))
        self.users = ku.Users(self.data, seed_file=seed)     # real time: orders are stamped now

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_lookup_and_suggestions(self) -> None:
        self.assertEqual(lad.lookup(self.users, "  alex   moss "), ("Alex Moss", []))
        found, similar = lad.lookup(self.users, "Alx Moss")
        self.assertIsNone(found)
        self.assertIn("Alex Moss", similar)
        self.assertEqual(lad.lookup(self.users, "   "), (None, []))

    def test_order_for_a_saved_name_counts_in_the_totals(self) -> None:
        ok, message = lad.place_order(self.users, 2, "jordan hale", False, lad.order_by("pi", "Statistics tab"))
        self.assertTrue(ok, message)
        self.assertIn("Ordered 2 beers for Jordan Hale", message)
        row = self.users.totals().row("Jordan Hale")
        self.assertEqual((row.all_time, row.week, row.orders), (2, 2, 1))

    def test_new_name_is_added_only_when_asked(self) -> None:
        ok, message = lad.place_order(self.users, 1, "Sam Reed", False, "test")
        self.assertFalse(ok)
        self.assertIn("Add it first", message)
        self.assertIsNone(self.users.find("Sam Reed"))
        ok, message = lad.place_order(self.users, 1, "Sam Reed", True, "test")
        self.assertTrue(ok, message)
        self.assertTrue(message.startswith("Added Sam Reed. Ordered 1 beer for Sam Reed"))
        self.assertEqual(self.users.find("sam reed"), "Sam Reed")

    def test_quantity_limits(self) -> None:
        for qty in (0, lad.MAX_ORDER_QTY + 1, "two"):
            ok, _ = lad.place_order(self.users, qty, "Alex Moss", False, "test")
            self.assertFalse(ok)
        self.assertEqual(self.users.totals().orders, 0)

    def test_user_rows_totals_and_audit_lines(self) -> None:
        lad.place_order(self.users, 3, "Alex Moss", False, "test")
        self.users.adjust_total("Alex Moss", -1, "spilt", by="admin")
        self.users.rename("Jordan Hale", "Jordan H", by="admin")
        totals = self.users.totals()
        rows = {r[0]: r for r in lad.user_rows(totals)}
        self.assertEqual(rows["Alex Moss"][1:6], ("Not set", "2", "2", "3 in 1 order(s)", "-1"))
        self.assertTrue(rows["Jordan H"][8])
        self.assertIn("2 beers all time", lad.totals_line(totals))
        lines = lad.audit_lines(self.data / ku.AUDIT_FILE)
        self.assertTrue(lines[0].endswith("rename: name Jordan Hale → name Jordan H"), lines)
        self.assertIn("adjust_total", lines[1])
        self.assertEqual(lad.audit_lines(self.data / "missing.jsonl"), [])

    def test_user_rows_category_filter_and_category_line(self) -> None:
        lad.place_order(self.users, 3, "Alex Moss", False, "test")
        self.users.set_category("Alex Moss", ku.SPECIAL_GUEST, by="admin")
        self.users.set_category("Jordan Hale", ku.MEMBER, by="admin")
        self.users.set_email("Jordan Hale", "pat@example.org", by="admin")
        totals = self.users.totals()
        rows = {r[0]: r for r in lad.user_rows(totals)}
        self.assertEqual(rows["Alex Moss"][1], "Special guest (client)")
        self.assertEqual((rows["Jordan Hale"][1], rows["Jordan Hale"][6]), ("Our organisation", "pat@example.org"))
        self.assertEqual([r[0] for r in lad.user_rows(totals, ku.SPECIAL_GUEST)], ["Alex Moss"])
        self.assertEqual([r[0] for r in lad.user_rows(totals, ku.GUEST)], [])
        self.assertEqual(lad.category_filter(lad.ALL_CATEGORIES), None)
        self.assertEqual(lad.category_filter(ku.NOT_SET), ku.NOT_SET)
        self.assertEqual(lad.category_filter("nonsense"), None)
        self.assertEqual([v for v, _ in lad.category_choices()], list(ku.CATEGORIES))
        line = lad.category_line(totals.by_category())
        self.assertIn("Special guest (client): 1 person, 3 beers (3 this week)", line)
        self.assertIn("Our organisation: 1 person, 0 beers", line)
        self.assertNotIn("Guest:", line)
        self.assertEqual(lad.category_line([]), "By category: nobody saved yet.")

    def test_backup_rows_and_daily_backup_never_raise(self) -> None:
        lad.place_order(self.users, 1, "Alex Moss", False, "test")
        ok, message = lad.daily_backup(self.data, NOW)
        self.assertTrue(ok, message)
        self.assertIn("daily backup made", message)
        ok, message = lad.daily_backup(self.data, NOW)
        self.assertEqual((ok, message), (True, "today's backup was already made"))
        rows = lad.backup_rows(kb.list_backups(self.data))
        self.assertEqual(rows[0][0], NOW.date().isoformat())
        self.assertIn("orders.db", rows[0][3])
        blocked = pathlib.Path(self._tmp.name) / "file"
        blocked.write_text("not a folder")
        ok, message = lad.daily_backup(blocked, NOW)
        self.assertFalse(ok)
        self.assertIn("daily backup failed", message)


class RosterTextTests(unittest.TestCase):
    def test_roster_rows_by_priority_with_no_history_column(self) -> None:
        roster, problem = llo.load_roster(overrides=None)
        self.assertEqual(problem, "")
        rows = lad.roster_rows(roster)
        self.assertEqual([r[0] for r in rows], [3176, 6313, 645, 688])
        by_id = {r[0]: r for r in rows}
        self.assertEqual(by_id[6313], (6313, "Kokanee Express 1", "EMD SD40-2", "EMDX", "PRECIOUS CARGO",
                                       "1 (highest)"))
        self.assertEqual(by_id[645][4:], ("FREIGHT", "2"))
        self.assertFalse(any("Squamish" in cell or "http" in cell for r in rows for cell in map(str, r)))
        self.assertEqual(lad.type_cell(roster[3176]), "PRECIOUS CARGO · 1 (highest)")
        self.assertEqual(lad.type_cell(None), "not on the roster · none (last)")
        self.assertIn("Serial number: 6088-08", lad.history_tooltip(roster[688]))
        self.assertNotIn("Source:", lad.history_tooltip(roster[688]))          # sources only in admin mode
        self.assertIn("Source: https://", lad.history_tooltip(roster[688], admin=True))
        self.assertEqual(lad.type_choices(), [("beer", "PRECIOUS CARGO"), ("freight", "FREIGHT"),
                                              ("passenger", "PASSENGER"), ("", "NO TYPE")])
        lines = "\n".join(lad.loco_lines(roster))
        self.assertIn("MLW M420B", lines)
        self.assertIn("Priority: 1 is highest", lines)
        self.assertIn("PRECIOUS CARGO, priority 1 (highest)", lines)

    def test_audit_lines_name_the_type_of_a_type_priority_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit = pathlib.Path(tmp) / "admin_audit.jsonl"
            audit.write_text(json.dumps({"when": "2026-12-11T10:00:00", "by": "Pat Example", "what": "type priority",
                                         "type": "beer", "before": 1, "after": 2}) + "\n")
            self.assertEqual(lad.audit_lines(audit),
                             ["2026-12-11 10:00:00  Pat Example  type priority PRECIOUS CARGO: 1 → 2"])


class ConsoleLookTests(unittest.TestCase):
    """The Console's Markdown-style output (console_spans: pure, no GTK), its font and its colours."""

    def test_heading(self) -> None:
        self.assertEqual(lad.console_spans("# Commands"), [("Commands", (lad.H1,))])
        self.assertEqual(lad.console_spans("## Status now"), [("Status now", (lad.H2,))])
        self.assertEqual(lad.console_spans("### Small"), [("Small", (lad.H3,))])
        self.assertEqual(lad.console_spans("#nospace"), [("#nospace", ())])          # not a heading
        self.assertEqual(lad.console_spans("# 3 saved names"), [("3 saved names", (lad.H1,))])   # no tint inside

    def test_bold_and_code(self) -> None:
        self.assertEqual(lad.console_spans("Admin mode **on** for `pat`."),
                         [("Admin mode ", ()), ("on", (lad.BOLD,)), (" for ", ()), ("pat", (lad.CODE,)), (".", ())])
        self.assertEqual(lad.console_spans("**bold `code` here**"),
                         [("bold ", (lad.BOLD,)), ("code", (lad.BOLD, lad.CODE)), (" here", (lad.BOLD,))])

    def test_markers_never_shown_but_unclosed_ones_are_kept(self) -> None:
        for line in ("# Commands", "- `help`  this list", "**bold** and `code`"):
            plain = lad.console_plain(line)
            self.assertNotIn("**", plain)
            self.assertNotIn("`", plain)
            self.assertFalse(plain.startswith(("#", "- ")))
        self.assertEqual(lad.console_plain("2 * 3 and a ` tick"), "2 * 3 and a ` tick")
        self.assertEqual(lad.console_plain("** spaced **"), "** spaced **")
        self.assertEqual(lad.console_plain("open **bold"), "open **bold")

    def test_bullets_and_notes(self) -> None:
        self.assertEqual(lad.console_spans("- `status`  what KITT sees"),
                         [("• ", (lad.BULLET,)), ("status", (lad.CODE,)), ("  what KITT sees", ())])
        self.assertEqual(lad.console_spans("  * nested")[0], ("  • ", (lad.BULLET,)))
        self.assertEqual(lad.console_spans("> a note"), [("a note", (lad.QUOTE,))])

    def test_numbers_and_strings_are_tinted_in_plain_text(self) -> None:
        self.assertEqual(lad.console_spans('loco 6313 at "west curve"'),
                         [("loco ", ()), ("6313", (lad.NUMBER,)), (" at ", ()), ('"west curve"', (lad.STRING,))])
        self.assertEqual(lad.console_spans("`<t 6313 0 1>`"), [("<t 6313 0 1>", (lad.CODE,))])   # not inside code

    def test_backslash_escapes(self) -> None:
        self.assertEqual(lad.console_plain("\\# not a heading"), "# not a heading")
        self.assertEqual(lad.console_plain("\\*\\*Sam\\*\\*"), "**Sam**")
        self.assertEqual(lad.console_plain("\\- not a bullet"), "- not a bullet")

    def test_font_falls_back(self) -> None:
        self.assertEqual(lad.console_font(["DejaVu Sans Mono", "JetBrains Mono", "Sans"]), "JetBrains Mono")
        self.assertEqual(lad.console_font(["jetbrains mono"]), "JetBrains Mono")
        self.assertEqual(lad.console_font(["DejaVu Sans Mono", "Sans"]), "DejaVu Sans Mono")
        self.assertEqual(lad.console_font(["Sans"]), lad.CONSOLE_FONT_FALLBACK)

    def test_console_uses_link_colours(self) -> None:
        """The Console matches the rest of KITT LINK (owner, 2026-12-11); only the lap terminal stays dark."""
        import pathlib
        gui = pathlib.Path(lad.__file__).with_name("link_monitor_gui.py").read_text()
        link = {"#0B6E99", "#1A7F37", "#C62828", "#8A8A8A", "#6A1B9A"}   # KITT LINK's blue, green, red, dim, admin
        self.assertTrue(link <= set(lad.LINK_CONSOLE.values()))
        self.assertEqual(lad.LAP_TERMINAL, {"bg": "#2B2B2B", "fg": "#A9B7C6"})
        self.assertNotIn("DARCULA", gui)
        self.assertNotIn("kitt-console", gui)          # no dark styling on the Console tab
        for colour in link:
            self.assertIn(colour, gui)

    def test_ui_font_only_when_d_din_is_installed(self) -> None:
        self.assertEqual(lad.ui_font(["DejaVu Sans", "D-DIN", "Nunito Sans"]), "D-DIN")
        self.assertEqual(lad.ui_font(["d-din"]), "D-DIN")
        self.assertIsNone(lad.ui_font(["DejaVu Sans", "Nunito Sans"]))
        self.assertIsNone(lad.ui_font(["D-DIN Condensed", "D-DIN Exp"]))   # only the plain family counts

    def test_ui_font_css_keeps_terminal_views_monospace(self) -> None:
        css = lad.ui_font_css("D-DIN").decode()
        self.assertIn('* { font-family: "D-DIN"; }', css)
        for selector in (".monospace", "textview.monospace text", "." + lad.MONO_CLASS):
            self.assertIn(selector, css)
        self.assertTrue(css.rstrip().endswith("{ font-family: monospace; }"))

    def test_svg_font(self) -> None:
        self.assertEqual(lad.svg_font_family("sans-serif"), "D-DIN, sans-serif")
        self.assertEqual(lad.svg_font_family("DejaVu Sans, sans-serif"), "D-DIN, DejaVu Sans, sans-serif")
        self.assertEqual(lad.svg_font_family("D-DIN, sans-serif"), "D-DIN, sans-serif")
        self.assertEqual(lad.svg_font_family(None), "D-DIN, sans-serif")
        svg = '<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" font-family="sans-serif"><text/></svg>'
        self.assertIn('font-family="D-DIN, sans-serif"', lad.svg_with_font(svg))
        bare = '<svg width="10"><g font-family="x"/></svg>'
        out = lad.svg_with_font(bare)
        self.assertTrue(out.startswith('<svg width="10" font-family="D-DIN, sans-serif">'))
        self.assertIn('<g font-family="x"/>', out)         # only the root changes
        self.assertEqual(lad.svg_with_font("not svg"), "not svg")

if __name__ == "__main__":
    unittest.main()
