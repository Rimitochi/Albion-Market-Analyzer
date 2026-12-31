import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

import fama as f
import ama_updater as updater


def profile(pve=100000, avalon=25000, **extra):
    result = {"Id": "player-id", "Name": "Hero", "KillFame": 50,
              "LifetimeStatistics": {"PvE": {"Total": pve, "Avalon": avalon},
                                     "Gathering": {"All": {"Total": 400}},
                                     "Crafting": {"Total": 800},
                                     "FishingFame": 10, "FarmingFame": 20,
                                     "Timestamp": "2025-01-01T00:00:00Z"}}
    result.update(extra)
    return result


def snap(*args, **kwargs):
    return f.profile_snapshot(profile(*args, **kwargs), "player-id")


class FameTests(unittest.TestCase):
    def start(self, metric="pve", snapshot=None):
        return f.new_session("west", "Hero", metric, "Avalon", snapshot or snap(), now=1000)

    def test_real_shape_counters(self):
        self.assertEqual(snap()["values"], {"pve":100000, "avalon":25000, "gathering":400,
            "crafting":800, "fishing":10, "farming":20, "pvp":50})

    def test_alternate_public_counter_fields(self):
        p={"Id":"player-id","Name":"Hero","PvEFame":5000,"GatheringFame":900,"CraftingFame":700}
        values=f.profile_snapshot(p,"player-id")["values"]
        self.assertEqual((values["pve"],values["gathering"],values["crafting"]),(5000,900,700))
        s=self.start()
        same=f.observe(s,snap(),now=1100)
        self.assertIn("ainda não atualizado",same["last_note"])
        self.assertEqual(f.gain(same),0)

    def test_delta_and_hourly_no_double_count(self):
        s = self.start()
        new = f.observe(s, snap(140000, 55000), now=2800)
        self.assertEqual(f.gain(new), 40000)
        self.assertEqual(f.gain(new, "avalon"), 30000)
        self.assertEqual(f.hourly(new, 2800), 80000)
        self.assertIsNone(f.hourly(new, 1059))
        self.assertEqual(f.gain(f.observe(new, snap(140000, 55000), now=2900)), 40000)
        self.assertEqual(f.gain(s), 0)

    def test_counter_decrease_never_inflates_recovery(self):
        s = f.observe(self.start(), snap(140000), now=1100)
        s = f.observe(s, snap(50000), now=1200)
        self.assertEqual(f.gain(s), 40000)
        self.assertIn("menor", s["last_note"])
        s = f.observe(s, snap(150000), now=1300)
        self.assertEqual(f.gain(s), 50000)

    def test_missing_baseline_and_missing_sample(self):
        p = profile()
        del p["LifetimeStatistics"]["FishingFame"]
        s = self.start(snapshot=f.profile_snapshot(p, "player-id"))
        s = f.observe(s, snap(111000), now=1100)
        self.assertEqual(f.gain(s), 11000)
        self.assertIsNone(f.gain(s, "fishing"))
        p = profile()
        del p["LifetimeStatistics"]["PvE"]["Total"]
        s = f.observe(s, f.profile_snapshot(p, "player-id"), now=1200)
        self.assertEqual(f.gain(s), 11000)
        self.assertIn("ausente", s["last_note"])

    def test_missing_selected_category_blocks_start(self):
        p = profile()
        del p["LifetimeStatistics"]["PvE"]["Avalon"]
        with self.assertRaises(ValueError):
            self.start("avalon", f.profile_snapshot(p, "player-id"))

    def test_older_timestamp_does_not_replace(self):
        s = self.start()
        p = profile(160000)
        p["LifetimeStatistics"]["Timestamp"] = "2024-01-01T00:00:00Z"
        with self.assertRaises(ValueError):
            f.observe(s, f.profile_snapshot(p, "player-id"))

    def test_invalid_profile_and_numeric(self):
        for v in [-1, "500", True, float("nan"), 10**20]:
            self.assertIsNone(f.nonnegative(v))
        self.assertIsNone(f.profile_stamp("0001-01-01T00:00:00Z"))
        with self.assertRaises(ValueError):
            f.profile_snapshot(profile(Id="different"), "player-id")
        with self.assertRaises(ValueError):
            f.profile_snapshot({"Id":"player-id","Name":"Hero"}, "player-id")
        s = self.start()
        other = snap()
        other["id"] = "other"
        with self.assertRaises(ValueError):
            f.observe(s, other)

    def test_manual_and_avalon_subtotal(self):
        s = f.new_session("west", "Hero", "avalon", "Avalon", now=1000)
        s = f.add_manual(s, "125.000", now=1600)
        s = f.add_manual(s, "25000", now=2200)
        self.assertEqual(f.gain(s), 150000)
        self.assertEqual(f.gain(s, "pve"), 150000)
        self.assertEqual(f.hourly(s, 2200), 450000)
        self.assertIsNone(f.gain(s, "pvp"))
        for value in ("-500", "1.5", "1,000", "", "0", "9"*30):
            with self.assertRaises(ValueError):
                f.add_manual(s, value)
        with self.assertRaises(ValueError):
            f.observe(s, snap())
        with self.assertRaises(ValueError):
            f.add_manual(self.start(), "200")

    def test_separate_categories_api_and_manual(self):
        s=f.new_session("west","Hero","pve","Dia",multi=True,now=1000)
        s=f.add_manual(s,1000,now=1100,metric="pve")
        s=f.add_manual(s,750,now=1200,metric="gathering")
        self.assertEqual((f.gain(s,"pve"),f.gain(s,"gathering")),(1000,750))
        p=profile();p["LifetimeStatistics"]["Gathering"]={"Total":1000}
        a=f.new_session("west","Hero","pve","Dia",f.profile_snapshot(p,"player-id"),multi=True,now=1000)
        p["LifetimeStatistics"]["Gathering"]={"Total":1500}
        p["LifetimeStatistics"]["PvE"]["Total"]+=2000
        a=f.observe(a,f.profile_snapshot(p,"player-id"),now=1200)
        self.assertEqual((f.gain(a,"pve"),f.gain(a,"gathering")),(2000,500))

    def test_visible_icon_only_counts_primary_not_bonuses(self):
        from PIL import Image,ImageDraw
        img=Image.new("RGB",(280,80),(45,55,80));ImageDraw.Draw(img).ellipse((23,24,39,40),fill=(222,43,36))
        def word(text,x,w):return dict(text=text,x=x,y=24,w=w,h=16)
        line=dict(words=[word("+",10,10),word("761,618",43,75),word("(350,169",123,65),word("253,872",190,65)])
        icons=f.red_fame_events(img,[line],"pve")
        self.assertEqual(icons,{("pve",761618):1})
        self.assertFalse(f.red_fame_events(img,[line],None))
        self.assertFalse(f.red_fame_events(Image.new("RGB",img.size,(40,170,200)),[line],"pve"))
        tracker=f.VisibleFame();self.assertFalse(tracker.read("",None,{}))
        event=tracker.read("",None,icons)
        self.assertFalse(tracker.read("",None,icons))
        s=f.new_session("west","Hero","pve","Dia",multi=True,mode="ocr",now=1000)
        s=f.apply_visible(s,event,now=1100)
        s=f.apply_visible(s,f.visible_events("+ 200 Fama de coleta"),now=1200)
        self.assertEqual((f.gain(s,"pve"),f.gain(s,"gathering")),(761618,200))
        self.assertFalse(f.visible_events("+ 50 prata / + 100"))
        self.assertFalse(tracker.read("",None,{}));self.assertFalse(tracker.read("",None,icons))
        tracker.read("",None,{});tracker.read("",None,{})
        self.assertEqual(tracker.read("",None,icons),icons)

    def test_screen_batch_retry_and_correction(self):
        s=f.new_session("west","Hero","pve","Dia",multi=True,mode="ocr",now=1000)
        events=[(1,"pve",761618,"761,618 | 761,618",1100),(2,"gathering",57,"57 | 97 | 57",1101)]
        s=f.apply_screen_batch(s,events)
        self.assertEqual((f.gain(s,"pve"),f.gain(s,"gathering")),(761618,57))
        self.assertEqual(f.apply_screen_batch(s,events),s)
        removed=f.undo_screen_event(s,1)
        self.assertEqual((f.gain(removed,"pve"),f.gain(removed,"gathering")),(0,57))
        self.assertTrue(removed["screen_log"][0]["undone"])
        self.assertEqual(f.apply_screen_batch(removed,events),removed)
        with self.assertRaises(ValueError):f.undo_screen_event(removed,1)
        with tempfile.TemporaryDirectory() as d:
            store=f.FameStore(d);store.save(removed)
            self.assertEqual(store.history()[0],removed)

    def test_finished_session_is_frozen(self):
        s = f.finish(f.observe(self.start(), snap(120000), now=1600), now=2200)
        self.assertEqual(f.duration(s, 10000), 1200)
        self.assertEqual(f.hourly(s, 10000), 60000)
        with self.assertRaises(ValueError):
            f.observe(s, snap(130000))

    def test_store_restart_independent_sessions_and_backup(self):
        with tempfile.TemporaryDirectory() as d:
            store = f.FameStore(d)
            a = self.start()
            store.save(a)
            b = f.new_session("europe", "Second", "crafting", "Craft", now=2000)
            store.save(b)
            store.save(f.finish(f.observe(a, snap(130000), now=2200), now=2300))
            rows = f.FameStore(d).history()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["server"], "europe")
            self.assertEqual(f.gain(rows[1]), 30000)
            self.assertEqual(rows[1]["state"], "finished")
            folder = updater.backup_user_data(d)
            self.assertTrue((folder / f.DB_NAME).exists())
            self.assertEqual(f.FameStore(folder).history(), rows)

    def test_api_exact_search_and_region(self):
        get = Mock()
        results = [Mock(status_code=200), Mock(status_code=200)]
        results[0].json.return_value = {"players": [{"Id":"bad-id","Name":"HeroTest"},
                                                     {"Id":"player-id","Name":"Hero"}]}
        results[1].json.return_value = profile()
        get.side_effect = results
        api = f.ProfileAPI(get)
        self.assertEqual(api.find("europe","hero")["id"], "player-id")
        self.assertIn("gameinfo-ams.albiononline.com", get.call_args_list[0].args[0])
        self.assertEqual(get.call_args_list[0].kwargs["params"], {"q":"hero"})
        self.assertTrue(get.call_args_list[1].args[0].endswith("/players/player-id"))

    def test_api_ambiguous_and_rate_limit(self):
        get = Mock()
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = {"players": [{"Name":"Hero","Id":"a"},{"Name":"hero","Id":"b"}]}
        with self.assertRaises(ValueError):
            f.ProfileAPI(get).find("west","Hero")
        self.assertEqual(get.call_count, 1)
        get.return_value.status_code = 429
        with self.assertRaisesRegex(ValueError, "Limite"):
            f.ProfileAPI(get).fetch("east", "player-id")

    def test_tk_panel_manual_lifecycle(self):
        import tkinter as tk
        from tkinter import ttk
        from painel_fama import FamePanel
        try:
            app = tk.Tk()
        except tk.TclError:
            self.skipTest("Sem display Tk.")
        try:
            app.withdraw()
            side = ttk.Frame(app)
            app.cfg = {"servidor":"west"}
            app.catnav = ttk.Frame(side)
            app.catnav.pack()
            with tempfile.TemporaryDirectory() as d:
                panel = FamePanel(app, side, Path(d))
                panel.open()
                app.update_idletasks()
                panel.name.set("Hero")
                panel.mode.set("Manual")
                panel.start()
                panel.amount.set("150.000")
                panel.add()
                self.assertEqual(panel.gain_var.get(), "150.000")
                panel.window.withdraw()
                panel.open()
                self.assertEqual(panel.gain_var.get(), "150.000")
                panel.end()
                self.assertEqual(len(panel.store.history()), 1)
                self.assertEqual(f.gain(panel.store.history()[0]), 150000)
                panel.shutdown()
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
