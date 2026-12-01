import re

import pytest
from fastapi.testclient import TestClient

from app.db import Store
from app.tracker import assign, on_print_status, on_tray
from app.web import create_app
from tests.helpers import tray


@pytest.fixture
def s():
    return Store(":memory:")


@pytest.fixture
def changes():
    return []


@pytest.fixture
def client(s, changes):
    async def on_change():
        changes.append(1)
    return TestClient(create_app(s, on_change))


def make_held(s, slot, task, grams):
    on_tray(s, slot, tray(material="PETG", color="#888888"), False)
    on_print_status(s, "active", task, 0, None, None, False, "t0")
    on_print_status(s, "finished", task, 100, grams, {slot: grams}, False, "t1")


def make_applied(s, grams):
    i = s.add_spool("A", "PLA", "#000000")
    on_tray(s, "ams1_tray1", tray(), False); assign(s, "ams1_tray1", i)
    on_print_status(s, "active", "x", 0, None, None, False, "t0")
    on_print_status(s, "finished", "x", 100, grams, {"ams1_tray1": grams}, False, "t1")
    return s.usage_for_print(s.list_prints()[0].id)[0].id, i


def test_trays_page_shows_unassigned_and_held_banner(client, s):
    make_held(s, "ams1_tray4", "bracket_v3", 42.0)
    html = client.get("/").text
    assert "UNASSIGNED" in html and "bracket_v3, 42 g on Tray 4" in html


def test_trays_page_shows_assigned_spool_and_grams(client, s):
    i = s.add_spool("eSun", "PLA+", "#000000", remaining_g=612.4)
    on_tray(s, "ams1_tray1", tray(), False); assign(s, "ams1_tray1", i)
    html = client.get("/").text
    assert "eSun PLA+" in html and "612 g" in html and "Change" in html


def test_pick_page_lists_spools_and_ticks_apply_held(client, s):
    make_held(s, "ams1_tray4", "bracket_v3", 42.0)
    s.add_spool("Siddament", "PETG", "#888888")
    html = client.get("/slot/ams1_tray4/pick").text
    assert "Siddament PETG" in html and "New spool" in html and "Nothing loaded" in html
    assert re.search(r'name="apply_held"[^>]*checked', html)


def test_assign_with_apply_held(client, s, changes):
    make_held(s, "ams1_tray4", "bracket_v3", 42.0); i = s.add_spool("A", "PETG", "#888")
    r = client.post("/slot/ams1_tray4/assign", data={"spool_id": i, "apply_held": "on"}, follow_redirects=False)
    assert r.status_code == 303
    assert s.get_spool(i).remaining_g == 958.0 and changes


def test_assign_blank_means_nothing(client, s):
    i = s.add_spool("A", "PLA", "#000"); assign(s, "ams1_tray1", i)
    client.post("/slot/ams1_tray1/assign", data={"spool_id": ""})
    assert s.get_slot("ams1_tray1").spool_id is None


def test_unknown_slot_is_404(client):
    assert client.get("/slot/ams9_tray9/pick").status_code == 404


def test_runout_question_and_answer(client, s):
    i = s.add_spool("A", "PLA", "#000"); on_tray(s, "ams1_tray2", tray(), False); assign(s, "ams1_tray2", i)
    on_print_status(s, "active", "x", 0, None, None, False, "t0")
    on_tray(s, "ams1_tray2", tray(empty=True), printing=True)
    on_print_status(s, "finished", "x", 100, 5.0, {"ams1_tray2": 5.0}, False, "t1")
    assert "Did the spool in Tray 2 run out?" in client.get("/").text
    client.post("/slot/ams1_tray2/runout", data={"ran_out": "yes"})
    assert s.get_spool(i).status == "archived"
    assert "run out?" not in client.get("/").text


def test_reweigh(client, s):
    i = s.add_spool("A", "PLA", "#000")
    client.post(f"/spools/{i}/reweigh", data={"gross_g": 640, "reel_g": 228})
    assert s.get_spool(i).remaining_g == 412.0


def test_reweigh_clamps_at_zero(client, s):
    i = s.add_spool("A", "PLA", "#000")
    client.post(f"/spools/{i}/reweigh", data={"gross_g": 100, "reel_g": 228})
    assert s.get_spool(i).remaining_g == 0


def test_new_spool_form_defaults_to_1000(client):
    assert 'name="start_g" value="1000"' in client.get("/spools").text


def test_add_spool_full_and_part_used(client, s):
    client.post("/spools", data={"brand": "eSun", "material": "PLA+", "color_hex": "#112233",
                                 "start_g": "1000", "remaining_g": ""})
    client.post("/spools", data={"brand": "X", "material": "PETG", "color_hex": "#445566",
                                 "start_g": "1000", "remaining_g": "412"})
    got = [(sp.brand, sp.remaining_g) for sp in s.list_spools()]
    assert got == [("eSun", 1000.0), ("X", 412.0)]


def test_add_spool_for_a_slot_offers_held_grams_and_applies_only_when_ticked(client, s):
    make_held(s, "ams1_tray4", "bracket_v3", 42.0)
    html = client.get("/spools?for_slot=ams1_tray4").text
    assert 'name="apply_held"' in html and "42 g" in html
    client.post("/spools", data={"brand": "X", "material": "PETG", "color_hex": "#888888",
                                 "start_g": "1000", "remaining_g": "", "for_slot": "ams1_tray4"})
    sp = s.list_spools()[0]
    assert s.get_slot("ams1_tray4").spool_id == sp.id and sp.remaining_g == 1000.0
    client.post("/spools", data={"brand": "Y", "material": "PETG", "color_hex": "#888888",
                                 "start_g": "1000", "remaining_g": "", "for_slot": "ams1_tray4",
                                 "apply_held": "on"})
    assert s.list_spools()[1].remaining_g == 958.0


def test_edit_and_archive_spool(client, s):
    i = s.add_spool("A", "PLA", "#000")
    client.post(f"/spools/{i}", data={"brand": "B", "material": "PETG", "color_hex": "#FFFFFF",
                                      "remaining_g": "250"})
    sp = s.get_spool(i)
    assert (sp.brand, sp.material, sp.color_hex, sp.remaining_g) == ("B", "PETG", "#FFFFFF", 250.0)
    client.post(f"/spools/{i}/archive")
    assert s.get_spool(i).status == "archived"


def test_archiving_a_loaded_spool_empties_its_slot(client, s):
    i = s.add_spool("A", "PLA", "#000"); on_tray(s, "ams1_tray1", tray(), False); assign(s, "ams1_tray1", i)
    client.post(f"/spools/{i}/archive")
    assert s.get_slot("ams1_tray1").spool_id is None


def test_edit_usage_adjusts_spool_by_difference(client, s):
    u, i = make_applied(s, grams=20.0)          # spool now 980
    client.post(f"/usage/{u}", data={"grams": 35})
    assert s.get_spool(i).remaining_g == 965.0
    assert s.get_usage(u).grams == 35.0


def test_history_puts_needs_split_first_and_split_form_works(client, s):
    a = s.add_spool("A", "PLA", "#000"); b = s.add_spool("B", "PLA", "#000")
    on_tray(s, "ams1_tray1", tray(), False); assign(s, "ams1_tray1", a)
    on_tray(s, "ams1_tray2", tray(), False); assign(s, "ams1_tray2", b)
    on_print_status(s, "active", "needs_it", 0, None, None, False, "t0")
    on_print_status(s, "finished", "needs_it", 100, 50.0, None, False, "t1")
    on_print_status(s, "active", "fine_one", 0, None, None, False, "t2")
    on_print_status(s, "finished", "fine_one", 100, 10.0, {"ams1_tray1": 10.0}, False, "t3")
    html = client.get("/history").text
    assert html.index("needs_it") < html.index("fine_one") and 'name="grams_ams1_tray1"' in html
    pid = [p for p in s.list_prints() if p.task_name == "needs_it"][0].id
    client.post(f"/prints/{pid}/split", data={"grams_ams1_tray1": "35", "grams_ams1_tray2": "15",
                                             "grams_ams1_tray3": "", "grams_ams1_tray4": ""})
    assert (s.get_spool(a).remaining_g, s.get_spool(b).remaining_g) == (955.0, 985.0)


def test_mark_reviewed_clears_flag(client, s):
    p = s.start_print("k", "x", "t0"); s.close_print(p, "finished", 100, "t1", review=True)
    client.post(f"/prints/{p}/reviewed")
    assert s.get_print(p).review is False


def test_no_absolute_links(client, s):
    make_held(s, "ams1_tray4", "bracket_v3", 42.0); s.add_spool("A", "PLA", "#000")
    for path in ("/", "/spools", "/history", "/slot/ams1_tray4/pick"):
        html = client.get(path).text
        assert 'href="/' not in html and 'action="/' not in html and 'src="/' not in html


def test_redirects_are_relative(client, s):
    i = s.add_spool("A", "PLA", "#000")
    r = client.post(f"/spools/{i}/reweigh", data={"gross_g": 640, "reel_g": 228}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "../../spools"
    r = client.post("/slot/ams1_tray1/assign", data={"spool_id": ""}, follow_redirects=False)
    assert r.headers["location"] == "../../"


def test_page_is_phone_friendly(client):
    html = client.get("/").text
    assert 'name="viewport"' in html and "min-height: 44px" in html


def test_split_form_includes_external_spool(client, s):
    a = s.add_spool("A", "PLA", "#000"); e = s.add_spool("E", "PLA", "#FFF")
    on_tray(s, "ams1_tray1", tray(), False); assign(s, "ams1_tray1", a)
    on_tray(s, "ams1_tray2", tray(), False); assign(s, "external", e)
    on_print_status(s, "active", "x", 0, None, None, False, "t0")
    on_print_status(s, "finished", "x", 100, 50.0, None, False, "t1")
    assert 'name="grams_external"' in client.get("/history").text
    client.post(f"/prints/{s.list_prints()[0].id}/split", data={"grams_ams1_tray1": "30", "grams_external": "20"})
    assert (s.get_spool(a).remaining_g, s.get_spool(e).remaining_g) == (970.0, 980.0)


def test_spool_form_offers_known_brands_and_materials_as_dropdowns(client, s):
    s.add_spool("eSun", "PLA+", "#000"); s.add_spool("Bambu", "PETG", "#000")
    html = client.get("/spools").text
    assert re.search(r'<select[^>]*name="brand"', html) and re.search(r'<select[^>]*name="material"', html)
    assert '<option value="Bambu"' in html and '<option value="eSun"' in html
    assert '<option value="PETG"' in html and '<option value="PLA+"' in html
    assert 'name="brand_new"' in html and 'name="material_new"' in html


def test_add_spool_with_a_new_brand_and_material(client, s):
    s.add_spool("eSun", "PLA+", "#000")
    client.post("/spools", data={"brand": "", "brand_new": "Polymaker", "material": "",
                                 "material_new": "PETG-CF", "color_hex": "#112233", "start_g": "1000"})
    sp = s.list_spools()[-1]
    assert (sp.brand, sp.material) == ("Polymaker", "PETG-CF")
    html = client.get("/spools").text
    assert '<option value="Polymaker"' in html and '<option value="PETG-CF"' in html


def test_typed_brand_matching_an_existing_one_reuses_its_spelling(client, s):
    s.add_spool("eSun", "PLA+", "#000")
    client.post("/spools", data={"brand": "", "brand_new": "ESUN", "material": "pla+",
                                 "color_hex": "#112233", "start_g": "1000"})
    sp = s.list_spools()[-1]
    assert (sp.brand, sp.material) == ("eSun", "PLA+")


def test_edit_form_preselects_the_spools_brand_and_material(client, s):
    i = s.add_spool("eSun", "PLA+", "#000"); s.add_spool("Bambu", "PETG", "#000")
    html = client.get("/spools").text
    form = html[html.index(f'spools/{i}"'):]
    form = form[:form.index("</form>")]
    assert '<option value="eSun" selected' in form and '<option value="PLA+" selected' in form


def test_edit_spool_with_a_new_brand(client, s):
    i = s.add_spool("eSun", "PLA+", "#000")
    client.post(f"/spools/{i}", data={"brand": "", "brand_new": "Sunlu", "material": "PLA+"})
    assert s.get_spool(i).brand == "Sunlu"


def test_new_spool_form_is_a_dialog_behind_a_button(client, s):
    html = client.get("/spools").text
    assert re.search(r'<dialog[^>]*id="new"', html)
    assert re.search(r'<button[^>]*data-open="new"[^>]*>\s*New spool', html)
    assert html.index("</dialog>") > html.index('name="start_g"') > html.index('<dialog')


def test_new_spool_dialog_opens_itself_when_coming_from_a_tray(client):
    assert re.search(r'<dialog[^>]*data-autoopen', client.get("/spools?for_slot=ams1_tray2").text)
    assert not re.search(r'<dialog[^>]*data-autoopen', client.get("/spools").text)


def test_spools_page_has_view_filter_and_sort_controls(client, s):
    a = s.add_spool("eSun", "PLA+", "#000", remaining_g=300); s.add_spool("Bambu", "PETG", "#000")
    on_tray(s, "ams1_tray1", tray(), False); assign(s, "ams1_tray1", a)
    html = client.get("/spools").text
    for name in ("view", "f_brand", "f_material", "f_where", "sort"):
        assert f'name="{name}"' in html
    assert 'value="table"' in html and 'value="cards"' in html
    assert re.search(rf'data-id="{a}"[^>]*data-brand="eSun"[^>]*data-material="PLA\+"'
                     rf'[^>]*data-where="tray"[^>]*data-grams="300"', html)


# -- AMS picture ----------------------------------------------------------------
from app.web import ams_view  # noqa: E402


def test_ams_view_states(s):
    i = s.add_spool("eSun", "PLA", "#112233", start_g=1000, remaining_g=250)
    on_tray(s, "ams1_tray1", tray(), False); assign(s, "ams1_tray1", i)
    on_tray(s, "ams1_tray2", tray(material="PETG", color="#888888"), False)
    on_tray(s, "ams1_tray3", tray(empty=True), False)
    spools = {sp.id: sp for sp in s.list_spools(include_archived=True)}
    v = ams_view(s.list_slots(), spools)
    assert [x["label"] for x in v] == ["T1", "T2", "T3", "T4", "Ext"]
    assert v[0]["state"] == "assigned" and v[0]["fill"] == 0.25 and v[0]["text"] == "250 g"
    assert v[0]["color"] == "#112233"
    assert v[1]["state"] == "unassigned" and v[1]["color"] == "#888888"
    assert v[1]["fill"] is None and v[1]["text"] == "?"
    assert v[2]["state"] == "empty" and v[2]["text"] == "empty"
    assert v[3]["state"] == "empty" and v[4]["state"] == "empty"


def test_ams_view_fill_clamps(s):
    a = s.add_spool("A", "PLA", "#000", start_g=0, remaining_g=0)
    b = s.add_spool("B", "PLA", "#000", start_g=1000, remaining_g=1200)
    assign(s, "ams1_tray1", a); assign(s, "ams1_tray2", b)
    spools = {sp.id: sp for sp in s.list_spools(include_archived=True)}
    v = ams_view(s.list_slots(), spools)
    assert v[0]["fill"] == 0.0 and v[1]["fill"] == 1.0


def test_trays_page_draws_ams(client, s):
    html = client.get("/").text
    assert "<svg" in html and 'class="ams ams-ams"' in html
    assert 'href="./slot/ams1_tray1/pick"' in html and 'href="./slot/external/pick"' in html

    async def noop():
        pass
    pro = TestClient(create_app(s, noop, ams_model="ams_2_pro")).get("/").text
    assert 'class="ams ams-ams_2_pro"' in pro


# -- NFC tags ----------------------------------------------------------------
@pytest.fixture
def clock():
    return [1000.0]


@pytest.fixture
def tclient(s, changes, clock):
    async def on_change():
        changes.append(1)
    return TestClient(create_app(s, on_change, clock=lambda: clock[0]))


def test_spool_page_shows_spool_and_link_button(tclient, s):
    i = s.add_spool("Sid", "PETG", "#222222", remaining_g=640)
    html = tclient.get(f"/spool/{i}").text
    assert "Sid PETG" in html and "640 g" in html and "Link NFC tag" in html and "Unlink" not in html
    assert f'action="../spool/{i}/tag/link"' in html


def test_unknown_spool_page_is_404(tclient):
    assert tclient.get("/spool/99").status_code == 404


def test_link_opens_window_and_page_says_tap_now(tclient, s, clock):
    i = s.add_spool("Sid", "PETG", "#222222")
    r = tclient.post(f"/spool/{i}/tag/link", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"../../../spool/{i}"
    assert s.tag_link(now=clock[0]) == i
    html = tclient.get(f"/spool/{i}").text
    assert "Tap the spool's tag" in html and 'http-equiv="refresh"' in html


def test_linked_spool_page_offers_unlink(tclient, s, changes):
    i = s.add_spool("Sid", "PETG", "#222222"); s.set_tag(i, "abc")
    html = tclient.get(f"/spool/{i}").text
    assert "NFC tag linked" in html and "Unlink" in html and 'http-equiv="refresh"' not in html
    r = tclient.post(f"/spool/{i}/tag/unlink", follow_redirects=False)
    assert r.headers["location"] == f"../../../spool/{i}" and s.get_spool(i).nfc_tag is None


def test_spool_page_offers_waiting_trays(tclient, s):
    i = s.add_spool("Sid", "PETG", "#222222")
    on_tray(s, "ams1_tray2", tray(material="PETG"), False)
    on_tray(s, "ams1_tray3", tray(material="PETG"), False)
    html = tclient.get(f"/spool/{i}").text
    assert 'action="../slot/ams1_tray2/assign"' in html and 'action="../slot/ams1_tray3/assign"' in html
    r = tclient.post("/slot/ams1_tray3/assign", data={"spool_id": str(i), "apply_held": "on"})
    assert r.status_code == 200 and s.get_slot("ams1_tray3").spool_id == i


def test_spools_page_links_each_spool_page(tclient, s):
    i = s.add_spool("Sid", "PETG", "#222222")
    assert f'href="./spool/{i}"' in tclient.get("/spools").text


def test_spool_page_has_no_absolute_links(tclient, s):
    i = s.add_spool("Sid", "PETG", "#222222"); s.begin_tag_link(i, now=1000.0)
    on_tray(s, "ams1_tray2", tray(material="PETG"), False)
    html = tclient.get(f"/spool/{i}").text
    assert 'href="/' not in html and 'action="/' not in html
