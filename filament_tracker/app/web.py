"""FastAPI pages, served through Home Assistant ingress.

Every link, form action and redirect is relative: ingress serves the app under a path prefix.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Awaitable, Callable

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.db import SLOTS, Store
from app.tracker import assign, pick_list, resolve_runout, split_print, waiting_trays

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
NEW = "+new"  # the "Add new" choice in a brand or material dropdown


def slot_label(slot: str) -> str:
    return "Ext" if slot == "external" else f"Tray {slot[-1]}"


def grams(value) -> str:
    return f"{round(value or 0):.0f} g"


def ams_view(slots, spools) -> list[dict]:
    """What the AMS picture draws for each slot, in SLOTS order (Tray 1..4, then Ext)."""
    out = []
    for s in slots:
        sp = spools.get(s.spool_id) if s.spool_id else None
        label = "Ext" if s.slot == "external" else f"T{s.slot[-1]}"
        if sp:
            fill = min(1.0, max(0.0, sp.remaining_g / sp.start_g)) if sp.start_g > 0 else 0.0
            out.append(dict(slot=s.slot, label=label, color=sp.color_hex or "", state="assigned",
                            fill=fill, text=grams(sp.remaining_g)))
        elif s.loaded:
            out.append(dict(slot=s.slot, label=label, color=s.color_hex or "", state="unassigned",
                            fill=None, text="?"))
        else:
            out.append(dict(slot=s.slot, label=label, color="", state="empty", fill=None, text="empty"))
    return out


TEMPLATES.env.filters["grams"] = grams
TEMPLATES.env.globals["slot_label"] = slot_label
TEMPLATES.env.globals["NEW"] = NEW


def _root(request: Request) -> str:
    """Relative path from this page back to the app root, e.g. '../../' for /slot/x/pick."""
    depth = request.url.path.strip("/").count("/")
    return "../" * depth if depth else "./"


def _float(raw, default=None):
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        return default


def _choice(store: Store, form, field: str) -> str:
    """A brand or material from the dropdown, or the new value typed beside it, in its existing spelling."""
    typed = str(form.get(f"{field}_new") or "").strip()
    picked = str(form.get(field) or "").strip()
    return store.canonical(field, typed or ("" if picked == NEW else picked))


def create_app(store: Store, on_change: Callable[[], Awaitable], ams_model: str = "ams",
               clock: Callable[[], float] = time.monotonic) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    def page(request: Request, name: str, **ctx) -> HTMLResponse:
        return TEMPLATES.TemplateResponse(request, name, {"root": _root(request), **ctx})

    async def back(request: Request, target: str = "") -> RedirectResponse:
        await on_change()
        return RedirectResponse(_root(request) + target, status_code=303)

    def check_slot(slot: str) -> None:
        if slot not in SLOTS:
            raise HTTPException(404)

    def spool_or_404(spool_id: int):
        sp = store.get_spool(spool_id)
        if sp is None:
            raise HTTPException(404)
        return sp

    # -- trays -------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    async def trays(request: Request):
        spools = {sp.id: sp for sp in store.list_spools(include_archived=True)}
        prints = {p.id: p for p in store.list_prints(limit=500)}
        open_print = store.open_print()
        held = [(u, prints.get(u.print_id)) for u in store.held_usage()]
        runout = [] if open_print else [s for s in store.list_slots() if s.emptied_in_print]
        to_split = [p for p in prints.values() if p.needs_split]
        slots = store.list_slots()
        return page(request, "trays.html", slots=slots, spools=spools, held=held, runout=runout,
                    to_split=to_split, ams=ams_view(slots, spools), ams_model=ams_model)

    @app.get("/slot/{slot}/pick", response_class=HTMLResponse)
    async def pick(request: Request, slot: str):
        check_slot(slot)
        return page(request, "pick.html", slot=store.get_slot(slot), choices=pick_list(store, slot),
                    held=store.held_usage(slot))

    @app.post("/slot/{slot}/assign")
    async def do_assign(request: Request, slot: str):
        check_slot(slot)
        form = await request.form()
        raw = str(form.get("spool_id") or "").strip()
        spool_id = int(raw) if raw else None
        if spool_id is not None:
            spool_or_404(spool_id)
        assign(store, slot, spool_id, apply_held=form.get("apply_held") == "on")
        return await back(request)

    @app.post("/slot/{slot}/runout")
    async def do_runout(request: Request, slot: str):
        check_slot(slot)
        form = await request.form()
        resolve_runout(store, slot, form.get("ran_out") == "yes")
        return await back(request)

    # -- spools ------------------------------------------------------------
    @app.get("/spools", response_class=HTMLResponse)
    async def spools(request: Request, for_slot: str = ""):
        in_slot = {s.spool_id: s.slot for s in store.list_slots() if s.spool_id is not None}
        for_slot = for_slot if for_slot in SLOTS else ""
        return page(request, "spools.html", spools=store.list_spools(), in_slot=in_slot,
                    brands=store.known_values("brand"), materials=store.known_values("material"),
                    for_slot=for_slot, held=store.held_usage(for_slot) if for_slot else [])

    @app.post("/spools")
    async def add_spool(request: Request):
        form = await request.form()
        start = _float(form.get("start_g"), 1000.0)
        spool_id = store.add_spool(
            _choice(store, form, "brand") or "Unknown",
            _choice(store, form, "material") or "Unknown",
            str(form.get("color_hex") or "#000000").strip(),
            start_g=start, remaining_g=_float(form.get("remaining_g")))
        for_slot = str(form.get("for_slot") or "")
        if for_slot in SLOTS:
            assign(store, for_slot, spool_id, apply_held=form.get("apply_held") == "on")
            return await back(request)
        return await back(request, "spools")

    @app.post("/spools/{spool_id}")
    async def edit_spool(request: Request, spool_id: int):
        spool_or_404(spool_id)
        form = await request.form()
        fields = {k: v for k in ("brand", "material") if (v := _choice(store, form, k))}
        if form.get("color_hex"):
            fields["color_hex"] = str(form.get("color_hex")).strip()
        store.update_spool(spool_id, **fields)
        remaining = _float(form.get("remaining_g"))
        if remaining is not None:
            store.set_remaining(spool_id, remaining)
        return await back(request, "spools")

    @app.post("/spools/{spool_id}/reweigh")
    async def reweigh(request: Request, spool_id: int):
        spool_or_404(spool_id)
        form = await request.form()
        gross, reel = _float(form.get("gross_g")), _float(form.get("reel_g"), 0.0)
        if gross is not None:
            store.set_remaining(spool_id, gross - reel)
        return await back(request, "spools")

    @app.get("/spool/{spool_id}", response_class=HTMLResponse)
    async def spool_page(request: Request, spool_id: int):
        sp = spool_or_404(spool_id)
        in_slot = next((s.slot for s in store.list_slots() if s.spool_id == spool_id), None)
        trays = [] if sp.status == "archived" else waiting_trays(store)
        return page(request, "spool.html", sp=sp, in_slot=in_slot, waiting=trays,
                    held={t: store.held_usage(t) for t in trays},
                    linking=store.tag_link(clock()) == spool_id)

    @app.post("/spool/{spool_id}/tag/link")
    async def link_tag(request: Request, spool_id: int):
        spool_or_404(spool_id)
        store.begin_tag_link(spool_id, clock())
        return await back(request, f"spool/{spool_id}")

    @app.post("/spool/{spool_id}/tag/unlink")
    async def unlink_tag(request: Request, spool_id: int):
        spool_or_404(spool_id)
        if store.tag_link(clock()) == spool_id:
            store.end_tag_link()
        store.set_tag(spool_id, None)
        return await back(request, f"spool/{spool_id}")

    @app.post("/spools/{spool_id}/archive")
    async def archive(request: Request, spool_id: int):
        spool_or_404(spool_id)
        for s in store.list_slots():
            if s.spool_id == spool_id:
                assign(store, s.slot, None)
        store.archive(spool_id)
        return await back(request, "spools")

    # -- history -----------------------------------------------------------
    @app.get("/history", response_class=HTMLResponse)
    async def history(request: Request):
        spools = {sp.id: sp for sp in store.list_spools(include_archived=True)}
        rows = []
        for p in store.list_prints(limit=100):
            usage = store.usage_for_print(p.id)
            attention = p.needs_split or p.review or any(u.estimated or u.state == "held" for u in usage)
            rows.append((p, usage, attention))
        rows.sort(key=lambda r: not r[2])  # stable: attention first, otherwise newest first
        return page(request, "history.html", rows=rows, spools=spools, split_slots=SLOTS)

    @app.post("/prints/{print_id}/split")
    async def do_split(request: Request, print_id: int):
        if store.get_print(print_id) is None:
            raise HTTPException(404)
        form = await request.form()
        split = {slot: g for slot in SLOTS if (g := _float(form.get(f"grams_{slot}"))) is not None}
        split_print(store, print_id, split)
        return await back(request, "history")

    @app.post("/prints/{print_id}/reviewed")
    async def reviewed(request: Request, print_id: int):
        if store.get_print(print_id) is None:
            raise HTTPException(404)
        store.set_print_flags(print_id, review=False)
        return await back(request, "history")

    @app.post("/usage/{usage_id}")
    async def edit_usage(request: Request, usage_id: int):
        if store.get_usage(usage_id) is None:
            raise HTTPException(404)
        form = await request.form()
        g = _float(form.get("grams"))
        if g is not None:
            store.set_usage_grams(usage_id, g)
        return await back(request, "history")

    return app
