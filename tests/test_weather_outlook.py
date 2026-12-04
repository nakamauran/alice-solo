"""天気の返事に気温と1日の見通し（最高・最低・降水確率）を付ける。v1.0.2。"""
import os
import random
import sys
import tempfile
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APPDATA"] = tempfile.mkdtemp()
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from alice_solo import config as C
from alice_solo.engine.affinity import Affinity
from alice_solo.engine.dialogue_engine import DialogueEngine
from alice_solo.engine.phrase_pool import PhrasePool
from alice_solo.engine.state_manager import StateManager
from alice_solo.services.weather_service import WeatherService

C.ensure_dirs()
PACK = ROOT / "assets" / "characters" / "koyuki"
TMP = Path(tempfile.mkdtemp())
NOW = datetime(2026, 12, 4, 9, 0)

passed = failed = 0


def check(name, cond, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print(f"  OK   {name}")
    else:
        failed += 1
        print(f"  FAIL {name} {detail}")


def raw(pop_today=10, with_daily=True):
    hours = [f"2026-12-04T{h:02d}:00" for h in range(24)]
    data = {
        "hourly": {"time": hours, "temperature_2m": [8.0] * 24,
                   "weather_code": [0] * 24},
        "current": {"temperature_2m": 9.4, "weather_code": 0},
    }
    if with_daily:
        data["daily"] = {
            "time": ["2026-12-04", "2026-12-05"],
            "weather_code": [0, 63],
            "temperature_2m_max": [14.6, 11.2],
            "temperature_2m_min": [3.1, 5.0],
            "precipitation_probability_max": [pop_today, 80],
        }
    return data


def service(data):
    w = WeatherService({"label": "東京都", "latitude": 35.68, "longitude": 139.69},
                       path=TMP / f"w{random.random()}.json")
    parsed = WeatherService._parse(data, NOW)
    parsed["date"] = "2026-12-04"
    w.data = parsed
    return w


print("== 日ごとの見通しの解釈 ==")
w = service(raw())
d0 = w.day_summary(NOW, 0)
d1 = w.day_summary(NOW, 1)
check("今日の最高", d0 and d0["max"] == 15, d0)
check("今日の最低", d0 and d0["min"] == 3, d0)
check("今日の降水確率", d0 and d0["pop"] == 10, d0)
check("明日の天気", d1 and d1["text"] == "雨", d1)
check("明日の降水確率", d1 and d1["pop"] == 80, d1)
check("その先は無い", w.day_summary(NOW, 2) is None)
old = service(raw(with_daily=False))
check("日ごとが無い古い控えは None", old.day_summary(NOW, 0) is None)
check("古い控えでも current は使える", old.current(NOW)["key"] == "weather.sunny")


class Fixed(WeatherService):
    """day_summary / current に固定の NOW を使わせる。"""

    def current(self, now=None):
        return super().current(NOW)

    def forecast(self, now=None):
        return super().forecast(NOW)


def engine(w, seed=3):
    pool = PhrasePool(PACK / "phrases.yaml", rng=random.Random(seed))
    de = DialogueEngine(pool, Affinity(TMP / f"a{seed}.json"),
                        StateManager(TMP / f"s{seed}.json"),
                        character={"display_name": "こゆき", "first_person": "わたし"},
                        weather_provider=w, rng=random.Random(seed))
    return de, pool


def fixed(data):
    w = Fixed({"label": "東京都", "latitude": 35.68, "longitude": 139.69},
              path=TMP / f"f{random.random()}.json")
    parsed = WeatherService._parse(data, NOW)
    parsed["date"] = "2026-12-04"
    w.data = parsed
    return w


print("== 「天気は？」の返事 ==")
for seed in range(6):
    de, pool = engine(fixed(raw()), seed)
    r = de.handle_user_message("天気は？", NOW)
    reply = r["reply"]
    check(f"[{seed}] 最高・最低が入る", "15" in reply and "3" in reply, reply)
    check(f"[{seed}] いまの気温が入る", "9度" in reply, reply)
    check(f"[{seed}] 降水確率が入る", "10%" in reply, reply)
    check(f"[{seed}] 波括弧が残らない", "{" not in reply, reply)
    check(f"[{seed}] 10%では傘を言わない", "傘" not in reply, reply)

de, pool = engine(fixed(raw(pop_today=60)), 1)
r = de.handle_user_message("天気どう？", NOW)
check("降水確率が高ければ傘の一言", "傘" in r["reply"], r["reply"])

print("== 「明日の天気は？」 ==")
de, pool = engine(fixed(raw()), 2)
r = de.handle_user_message("明日の天気は？", NOW)
check("明日の天気が入る", "雨" in r["reply"], r["reply"])
check("明日の最高・最低が入る", "11" in r["reply"] and "5" in r["reply"], r["reply"])
check("明日の降水確率が入る", "80%" in r["reply"], r["reply"])
check("80%なら傘", "傘" in r["reply"], r["reply"])
check("今日の値は混ぜない", "15" not in r["reply"], r["reply"])

print("== 日ごとのデータが無いとき ==")
de, pool = engine(fixed(raw(with_daily=False)), 4)
r = de.handle_user_message("天気は？", NOW)
check("いまの天気だけは答える", "晴" in r["reply"], r["reply"])
check("見通しは付けない", "%" not in r["reply"], r["reply"])
r = de.handle_user_message("明日の天気は？", NOW)
check("明日が分からなくても黙らない", bool(r["reply"]), r["reply"])

print("== 取得できていないとき ==")
de, pool = engine(Fixed({"label": "東京都", "latitude": 1, "longitude": 1},
                        path=TMP / "none.json"), 5)
r = de.handle_user_message("天気は？", NOW)
check("分からないと言う",
      any(c in r["reply"] for c in pool.candidates("weather_unavailable", r["tier"])),
      r["reply"])
check("分からないのに見通しは付けない", "%" not in r["reply"], r["reply"])

print("== 台詞の件数 ==")
pool = PhrasePool(PACK / "phrases.yaml")
for key in ("weather_temp_now", "weather_day_range", "weather_day_pop", "weather_umbrella",
            "weather_tomorrow"):
    n = len(pool.candidates(key, "accept"))
    check(f"{key} は5件以上", n >= C.PHRASE_MIN_COUNT, n)

print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
