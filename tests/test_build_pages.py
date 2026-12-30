"""build_pages rendering on synthetic rows (no database)."""

import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_pages
from export_deals import route_slug, slugify
from stats_page import QUERIES

AS_OF = date(2026, 12, 4)


def row(out: date, price: str, op: str = "r_pl", deal: bool = False, url: str | None = None,
        dest: str = "HRG", name: str = "Hurghada") -> dict:
    ret = date.fromordinal(out.toordinal() + 7)
    return {"origin_iata": "KTW", "dest_iata": dest, "dest_name": name, "dest_country": "Egipt",
            "zone": "medium", "flight_key": f"{op}|KTW|{dest}|{out}", "operator": op, "outbound_date": out, "return_date": ret, "stay_days": 7,
            "price": Decimal(price), "offer_url": url, "flight_no": "ENT1/ENT2", "is_deal": deal}


def route_data(html: str) -> str:
    m = re.search(r'id="route-data">(.*?)</script>', html, re.DOTALL)
    assert m
    return m[1]


def test_slugs_are_ascii_and_unique_per_destination():
    assert slugify("Łódź – Kreta - Heraklion") == "lodz-kreta-heraklion"
    assert route_slug("KTW", "Hurghada", "HRG") == "katowice-hurghada-hrg"
    assert route_slug("XXX", "Sycylia - Katania", "CTA") == "xxx-sycylia-katania-cta"


def test_route_page_has_prices_calendar_data_and_safe_links():
    long_url = "https://www.itaka.pl/booking?q=" + "x" * 400
    rows = [row(date(2027, 1, 10), "1299", url="https://r.pl/x?a=1&b=2"),
            row(date(2027, 1, 10), "999", op="itaka", deal=True, url=long_url),
            row(date(2027, 2, 3), "1499", op="tui", url="javascript:alert(1)")]
    html = build_pages.render_route("katowice-hurghada-hrg", rows, AS_OF)
    assert "<h1>Katowice – Hurghada</h1>" in html
    assert f'<meta property="og:image" content="{build_pages.SITE_URL}/trasy/og/katowice-hurghada-hrg.png">' in html
    assert "999 zł" in html and "Najtańszy miesiąc wylotu: styczeń 2027" in html
    assert "Okazje na tej trasie" in html
    assert 'href="https://r.pl/x?a=1&amp;b=2"' in html
    assert "javascript:" not in html and long_url not in html  # unsafe and over-long links dropped
    data = json.loads(route_data(html))
    assert data["as_of"] == "2026-12-04"
    assert data["flights"][0] == ["2027-01-10", "2027-01-17", "itaka", 999.0, 1, None]
    assert len(data["flights"]) == 3


def test_json_cannot_close_the_script_tag():
    html = build_pages.render_route("s", [row(date(2027, 1, 10), "999", name="</script><b>")], AS_OF)
    script = route_data(html)
    assert "</" not in script and json.loads(script)


def test_feed_shows_the_rule_with_the_bag_it_was_counted_with():
    deal = {"flight_key": "tui|x", "as_of": "2026-12-24", "origin_name": "Poznań", "dest_name": "Teneryfa", "current_price": 1800.0,
            "discount_pct": 15.92, "outbound_date": "2026-12-31", "return_date": "2027-01-07", "stay_days": 7, "operator": "tui",
            "baseline_used": 2167.33, "baseline_flights": 9, "bag_fee": 140}
    feed = build_pages.render_feed({"generated_at": "2026-12-24T09:00:00Z", "params": {"discount_threshold": 0.15}, "deals": [deal]})
    text = feed.replace("\u00a0", " ")
    assert "1 940 zł z bagażem ≤ 0.85 × 2 307 zł" in text and "Do ceny 1 800 zł dolicz 140 zł" in text


def test_build_writes_pages_index_feed_sitemap(tmp_path, monkeypatch):
    monkeypatch.setattr(build_pages, "SITE_URL", "https://example.pl")
    rows = [row(date(2027, 1, 10), "999"), row(date(2027, 1, 12), "899", dest="SSH", name="Szarm el-Szejk")]
    payload = {"generated_at": "2026-12-04T09:00:00Z", "as_of": "2026-12-04",
               "params": {"discount_threshold": 0.15},
               "deals": [{"flight_key": "r_pl|KTW|HRG|2027-01-10|2027-01-17|ENT1/ENT2", "as_of": "2026-12-04",
                          "deal_since": "2026-12-03", "origin_name": "Katowice", "dest_name": "Hurghada",
                          "origin_iata": "KTW", "dest_iata": "HRG",
                          "current_price": 999.0, "discount_pct": 20.4, "outbound_date": "2027-01-10",
                          "return_date": "2027-01-17", "stay_days": 7, "operator": "r_pl",
                          "baseline_used": 1255.0, "baseline_flights": 9}]}
    (tmp_path / "trasy").mkdir()
    (tmp_path / "trasy" / "old-route.html").write_text("stale")
    assert build_pages.build(tmp_path, rows, payload, AS_OF, ([], []), None, {name: [] for name in QUERIES}) == 2
    assert not (tmp_path / "trasy" / "old-route.html").exists()
    assert (tmp_path / "trasy" / "katowice-hurghada-hrg.html").exists()
    from PIL import Image
    with Image.open(tmp_path / "trasy" / "og" / "katowice-hurghada-hrg.png") as img:
        assert img.size == (1200, 630)
    assert "Szarm el-Szejk" in (tmp_path / "trasy" / "index.html").read_text(encoding="utf-8")

    rss = ET.parse(tmp_path / "feed.xml").getroot()
    [item] = rss.iter("item")
    assert item.findtext("title") == "Katowice – Hurghada za 999 zł (−20%)"
    assert item.findtext("link", "").endswith("#lot-r_pl_KTW_HRG_2027-01-10_2027-01-17_ENT1_ENT2")
    feeds = {f: ET.parse(tmp_path / f).getroot() for f in ("loty-z/katowice.xml", "loty-do/hurghada-hrg.xml", "loty-do/szarm-el-szejk-ssh.xml")}
    assert [len(list(f.iter("item"))) for f in feeds.values()] == [1, 1, 0]
    assert feeds["loty-z/katowice.xml"].findtext("channel/title") == "Czarterowe okazje z Katowic"
    with Image.open(tmp_path / "najlepsze-okazje.png") as img:
        assert img.size == (1200, 630)
    sitemap = ET.parse(tmp_path / "sitemap.xml").getroot()
    assert len(list(sitemap)) == 17  # home, index, 2 routes, 1 origin hub, 2 destination hubs, 10 extra pages
    assert (tmp_path / "ten-sam-lot.html").exists()
    hub = (tmp_path / "loty-z" / "katowice.html").read_text(encoding="utf-8")
    assert "<h1>Loty czarterowe z Katowic</h1>" in hub and "2 kierunki" in hub
    assert (tmp_path / "loty-do" / "szarm-el-szejk-ssh.html").exists()
    route = (tmp_path / "trasy" / "katowice-hurghada-hrg.html").read_text(encoding="utf-8")
    assert json.loads(route_data(route))["name"] == "Katowice – Hurghada"  # used by the watch list
    assert "Inne kierunki z Katowic" in route and 'href="/trasy/katowice-szarm-el-szejk-ssh"' in route
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', route)
    assert m and json.loads(m[1])["itemListElement"][1]["item"].endswith("/loty-z/katowice")
    assert "Sitemap: https://example.pl/sitemap.xml" in (tmp_path / "robots.txt").read_text(encoding="utf-8")

    home = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert '<link rel="canonical" href="https://example.pl/">' in home and "vercel.app" not in home
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', home)
    assert m and json.loads(m[1])["url"] == "https://example.pl/"
    index = (tmp_path / "trasy" / "index.html").read_text(encoding="utf-8")
    assert all(f'href="/loty-do/{p.stem}"' in index for p in (tmp_path / "loty-do").glob("*.html"))  # no page without a link
    assert "/404" not in (tmp_path / "sitemap.xml").read_text(encoding="utf-8")
    assert 'href="/trasy/"' in (tmp_path / "404.html").read_text(encoding="utf-8")


def test_plural():
    assert [build_pages.plural(n, "trasa", "trasy", "tras") for n in (1, 2, 5, 12, 22, 264)] == [
        "1 trasa", "2 trasy", "5 tras", "12 tras", "22 trasy", "264 trasy"]
