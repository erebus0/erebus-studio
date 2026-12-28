r"""Local web dashboard for reviewing, approving and publishing drafts.

Run: .\.venv\Scripts\python -m pipeline.webapp
Open: http://127.0.0.1:5000
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template_string, request, send_file, url_for

from .config import ROOT, load_sources_config
from .db import connect, iso, utc_now
from .drafting import create_draft, get_draft
from .publish import PublishError, publish_carousel
from .render_carousel import render_carousel
from .telegram import send_draft_message
from .cloud_queue import next_slot, schedule_draft_to_cloud

app = Flask(__name__)
app.secret_key = os.environ.get("STUDIO_WEB_SECRET") or secrets.token_hex(24)


def _db_path() -> str:
    return load_sources_config()["settings"].get("db_path", "data/news.db")


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(_db_path())
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


BASE_STYLE = """
<style>
  :root { --paper:#F3EFE6; --paper2:#FAF7F1; --ink:#1C1B18; --muted:#6C665B; --soft:#3E3B35; --rule:#D3CABB; --accent:#9A5B32; --good:#3D6B4F; --warn:#8A6A1F; --bad:#8A3B32; }
  * { box-sizing: border-box; }
  body { margin:0; background:linear-gradient(165deg,#F7F4EC,#EFEAE0); color:var(--ink); font-family:"Segoe UI","Helvetica Neue",Arial,sans-serif; line-height:1.5; }
  a { color:var(--ink); }
  .wrap { max-width:1180px; margin:0 auto; padding:28px 22px 64px; }
  header.top { display:flex; justify-content:space-between; align-items:center; gap:16px; border-bottom:1px solid var(--rule); padding-bottom:18px; margin-bottom:26px; }
  .brand { display:flex; align-items:center; gap:12px; text-decoration:none; font-weight:800; letter-spacing:.15em; font-size:15px; }
  .mark { width:32px; height:32px; border-radius:50%; background:var(--ink); color:var(--paper); display:inline-flex; align-items:center; justify-content:center; font-family:Georgia,serif; font-size:18px; letter-spacing:0; }
  .sub { color:var(--muted); font-size:13px; letter-spacing:.12em; text-transform:uppercase; }
  h1,h2,h3 { font-family:Georgia,"Times New Roman",serif; font-weight:700; letter-spacing:-.02em; margin:0; }
  h1 { font-size:36px; line-height:1.1; }
  h2 { font-size:26px; line-height:1.15; }
  h3 { font-size:19px; }
  .muted { color:var(--muted); }
  .flash { padding:12px 16px; border:1px solid var(--rule); background:var(--paper2); border-radius:8px; margin-bottom:16px; }
  .flash.err { border-color:#D9B3AD; background:#F8ECE9; color:#6E2B22; }
  .grid { display:grid; gap:18px; }
  .cards { grid-template-columns:1fr; }
  .card { background:var(--paper2); border:1px solid var(--rule); border-radius:10px; padding:20px 22px; }
  .row { display:flex; gap:14px; flex-wrap:wrap; align-items:center; }
  .between { justify-content:space-between; }
  .pill { display:inline-block; padding:3px 10px; border-radius:999px; border:1px solid var(--rule); font-size:12px; letter-spacing:.08em; text-transform:uppercase; font-weight:700; }
  .pill.draft,.pill.sent { background:#F1EADF; color:var(--warn); }
  .pill.approved { background:#E7EFE8; color:var(--good); border-color:#BDD0C2; }
  .pill.scheduled { background:#E8EEF4; color:#35566E; border-color:#C3D1DD; }
  .pill.published { background:#1C1B18; color:#F3EFE6; border-color:#1C1B18; }
  .pill.rejected,.pill.superseded { background:#F4E5E2; color:var(--bad); }
  .btn { display:inline-block; border:1px solid var(--ink); background:var(--ink); color:var(--paper); padding:10px 18px; border-radius:999px; text-decoration:none; font-weight:700; font-size:14px; cursor:pointer; font-family:inherit; }
  .btn.ghost { background:transparent; color:var(--ink); }
  .btn.accent { background:var(--accent); border-color:var(--accent); color:#FFF9F2; }
  .btn.danger { background:transparent; color:var(--bad); border-color:#C9A29B; }
  .btn:hover { opacity:.9; }
  .btn.small { padding:7px 14px; font-size:13px; }
  .kicker { color:var(--accent); font-weight:700; letter-spacing:.16em; font-size:12px; text-transform:uppercase; margin-bottom:8px; }
  .detail { display:grid; grid-template-columns: minmax(0, 380px) minmax(0, 1fr); gap:26px; align-items:start; }
  @media (max-width: 900px) { .detail { grid-template-columns: 1fr; } }
  .preview { width:100%; border:1px solid var(--rule); border-radius:8px; background:#E4DED2; display:block; }
  .thumbs { display:grid; grid-template-columns:repeat(3, 1fr); gap:8px; margin-top:10px; }
  .thumbs img { width:100%; border:1px solid var(--rule); border-radius:4px; display:block; }
  .panel { background:var(--paper2); border:1px solid var(--rule); border-radius:10px; padding:20px 22px; margin-bottom:18px; }
  .panel h3 { margin-bottom:10px; }
  .caption-box { width:100%; min-height:250px; padding:14px 16px; border:1px solid var(--rule); border-radius:6px; background:#FFF; color:var(--ink); font:inherit; font-size:15px; line-height:1.55; resize:vertical; }
  .readonly { white-space:pre-wrap; background:#FFF; border:1px solid var(--rule); border-radius:6px; padding:14px 16px; font-size:15px; line-height:1.55; }
  ul.clean { margin:8px 0 0; padding-left:20px; }
  ul.clean li { margin-bottom:6px; }
  .source a { word-break:break-all; font-size:13px; color:var(--muted); }
  .actions { display:flex; gap:10px; flex-wrap:wrap; align-items:center; margin-top:12px; }
  .meta { font-size:13px; color:var(--muted); }
  .script { white-space:pre-wrap; font-size:14px; line-height:1.55; }
  .frame-list { margin:10px 0 0; padding-left:20px; font-size:14px; }
  .frame-list li { margin-bottom:6px; }
  .empty { text-align:center; padding:48px 20px; color:var(--muted); }
</style>
"""


def _head(title: str) -> str:
    return BASE_STYLE + f"<title>{title} - Erebus Studio</title>"


@app.route("/")
def dashboard():
    rows = db().execute(
        """
        SELECT d.id, d.story_id, d.status, d.created_at, d.approved_at, d.prompt_tokens, d.completion_tokens,
               s.title, s.rank_score,
               (SELECT p.permalink FROM publications p WHERE p.draft_id = d.id AND p.status = 'published' ORDER BY p.id DESC LIMIT 1) AS permalink
        FROM drafts d JOIN stories s ON s.id = d.story_id
        ORDER BY d.id DESC LIMIT 50
        """
    ).fetchall()
    flash_html = ""
    html = render_template_string(
        """
        <!doctype html><html><head>{{ head|safe }}</head><body><div class="wrap">
          <header class="top">
            <a class="brand" href="{{ url_for('dashboard') }}"><span class="mark">E</span><span>THE EREBUS OFFICIAL &nbsp;·&nbsp; STUDIO</span></a>
            <span class="sub">Approval dashboard</span>
          </header>
          <div class="row between" style="margin-bottom:18px">
            <div><div class="kicker">Draft queue</div><h1>Review, approve, publish</h1></div>
            <div class="meta">Local dashboard · {{ rows|length }} draft(s)</div>
          </div>
          {% with messages = get_flashed_messages(with_categories=true) %}
            {% for cat, msg in messages %}<div class="flash {{ 'err' if cat == 'error' else '' }}">{{ msg }}</div>{% endfor %}
          {% endwith %}
          {% if not rows %}<div class="card empty">No drafts yet. Run <code>python -m pipeline.cli draft</code> to create one.</div>{% endif %}
          <div class="grid cards">
          {% for r in rows %}
            <div class="card">
              <div class="row between">
                <div>
                  <div class="kicker">Draft #{{ r.id }} · {{ r.created_at[:16].replace('T',' ') }} UTC</div>
                  <h2>{{ r.title }}</h2>
                </div>
                <span class="pill {{ r.status }}">{{ r.status }}</span>
              </div>
              <div class="row between" style="margin-top:14px">
                <div class="meta">Story score {{ '%.1f'|format(r.rank_score or 0) }} · {{ r.prompt_tokens + r.completion_tokens }} tokens used</div>
                <div class="row">
                  {% if r.permalink %}<a class="btn ghost small" href="{{ r.permalink }}" target="_blank" rel="noopener">Open live post</a>{% endif %}
                  <a class="btn small" href="{{ url_for('draft_detail', draft_id=r.id) }}">Open draft</a>
                </div>
              </div>
            </div>
          {% endfor %}
          </div>
        </div></body></html>
        """,
        head=_head("Dashboard"),
        rows=rows,
    )
    return html


def _render_dir(draft_id: int) -> Path:
    return ROOT / "data" / "renders" / f"draft_{draft_id}" / "carousel"


@app.route("/draft/<int:draft_id>")
def draft_detail(draft_id: int):
    try:
        draft = get_draft(db(), draft_id)
    except ValueError:
        abort(404)
    pack = draft["pack"]
    rdir = _render_dir(draft_id)
    preview_exists = (rdir / "preview.png").exists()
    slides = sorted(rdir.glob("slide_*.png"))
    pub = db().execute(
        "SELECT * FROM publications WHERE draft_id = ? AND status = 'published' ORDER BY id DESC LIMIT 1", (draft_id,)
    ).fetchone()
    html = render_template_string(
        """
        <!doctype html><html><head>{{ head|safe }}</head><body><div class="wrap">
          <header class="top">
            <a class="brand" href="{{ url_for('dashboard') }}"><span class="mark">E</span><span>THE EREBUS OFFICIAL &nbsp;·&nbsp; STUDIO</span></a>
            <a class="sub" href="{{ url_for('dashboard') }}">← Back to queue</a>
          </header>
          {% with messages = get_flashed_messages(with_categories=true) %}
            {% for cat, msg in messages %}<div class="flash {{ 'err' if cat == 'error' else '' }}">{{ msg }}</div>{% endfor %}
          {% endwith %}
          <div class="row between" style="margin-bottom:18px">
            <div>
              <div class="kicker">Draft #{{ draft.id }} · Story {{ draft.story_id }}</div>
              <h1>{{ pack.headline }}</h1>
            </div>
            <span class="pill {{ draft.status }}">{{ draft.status }}</span>
          </div>
          <div class="detail">
            <div>
              <div class="panel" style="padding:12px">
                {% if preview_exists %}
                  <a href="{{ url_for('draft_preview', draft_id=draft.id) }}?v={{ draft.updated_at }}" target="_blank"><img class="preview" src="{{ url_for('draft_preview', draft_id=draft.id) }}?v={{ draft.updated_at }}" alt="Carousel preview"></a>
                {% else %}
                  <div class="empty">No carousel rendered yet.<br>Approve to render it.</div>
                {% endif %}
                {% if slides %}
                <div class="thumbs">
                  {% for s in slides %}
                    <a href="{{ url_for('draft_slide', draft_id=draft.id, n=loop.index) }}?v={{ draft.updated_at }}" target="_blank"><img src="{{ url_for('draft_slide', draft_id=draft.id, n=loop.index) }}?v={{ draft.updated_at }}" alt="Slide {{ loop.index }}"></a>
                  {% endfor %}
                </div>
                {% endif %}
              </div>
              <div class="panel">
                <h3>Fact-check before posting</h3>
                <ul class="clean">{% for n in pack.fact_check_notes %}<li>{{ n }}</li>{% else %}<li class="muted">No notes.</li>{% endfor %}</ul>
                <h3 style="margin-top:16px">Sources</h3>
                <ul class="clean source">
                {% for s in pack.sources[:6] %}<li><strong>{{ s.publisher or s.source_name }}</strong> — <a href="{{ s.url }}" target="_blank" rel="noopener">{{ s.url }}</a></li>{% endfor %}
                </ul>
              </div>
            </div>
            <div>
              <div class="panel">
                <div class="kicker">Summary</div>
                <p style="margin:0 0 8px">{{ pack.summary }}</p>
                {% if pack.why_it_matters %}<ul class="clean">{% for x in pack.why_it_matters %}<li>{{ x }}</li>{% endfor %}</ul>{% endif %}
                <div class="meta" style="margin-top:10px">Recommended format: <strong>{{ pack.format_recommendation }}</strong> · Needs more info: {{ 'yes' if pack.needs_more_info else 'no' }}</div>
              </div>

              <div class="panel">
                <div class="kicker">Caption</div>
                {% if draft.status in ['draft', 'sent'] %}
                <form method="post" action="{{ url_for('save_caption', draft_id=draft.id) }}">
                  <textarea class="caption-box" name="caption" maxlength="2200">{{ pack.caption }}</textarea>
                  <div class="row between" style="margin-top:8px">
                    <span class="meta">Editable before approval. Max 2,200 characters.</span>
                    <button class="btn ghost small" type="submit">Save caption</button>
                  </div>
                </form>
                {% else %}
                <div class="readonly">{{ pack.caption }}</div>
                <div class="meta" style="margin-top:8px">Caption is locked after approval.</div>
                {% endif %}
              </div>

              <div class="panel">
                <div class="row between">
                  <div><div class="kicker">Actions</div>
                  {% if draft.status in ['draft', 'sent'] %}
                    <div class="meta">Approve to render the carousel; then publish from here or Telegram.</div>
                  {% elif draft.status == 'approved' %}
                    <div class="meta">Approved. Schedule it to AWS (recommended — laptop can be off), or publish immediately from this laptop.</div>
                  {% elif draft.status == 'scheduled' %}
                    <div class="meta">Scheduled in the AWS cloud queue. The laptop can be turned off; AWS will publish it and notify you on Telegram.</div>
                  {% elif draft.status == 'published' %}
                    <div class="meta">Published{% if pub %} on {{ pub.published_at }}{% endif %}.</div>
                  {% else %}
                    <div class="meta">This draft is {{ draft.status }}.</div>
                  {% endif %}
                  </div>
                </div>
                <div class="actions">
                  {% if draft.status in ['draft', 'sent'] %}
                    <form method="post" action="{{ url_for('approve_draft', draft_id=draft.id) }}"><button class="btn accent" type="submit">Approve &amp; render</button></form>
                    <form method="post" action="{{ url_for('send_telegram', draft_id=draft.id) }}"><button class="btn ghost" type="submit">Send to Telegram</button></form>
                    <form method="post" action="{{ url_for('reject_draft', draft_id=draft.id) }}"><button class="btn danger" type="submit">Reject</button></form>
                  {% elif draft.status == 'approved' %}
                    <form method="post" action="{{ url_for('schedule_cloud', draft_id=draft.id) }}" onsubmit="return confirm('Upload this draft to AWS and schedule it for the next slot?');"><button class="btn accent" type="submit">Schedule to AWS cloud (next slot)</button></form>
                    <form method="post" action="{{ url_for('publish_draft', draft_id=draft.id) }}" onsubmit="return confirm('Publish this carousel to @theerebusofficial now from this laptop?');"><button class="btn ghost" type="submit">Publish now (local)</button></form>
                    <form method="post" action="{{ url_for('render_draft', draft_id=draft.id) }}"><button class="btn ghost" type="submit">Re-render slides</button></form>
                  {% elif draft.status == 'published' and pub %}
                    <a class="btn" href="{{ pub.permalink }}" target="_blank" rel="noopener">Open live post</a>
                  {% endif %}
                </div>
              </div>

              {% if pack.reel_script and pack.reel_script.voiceover_full %}
              <div class="panel">
                <div class="kicker">Reel script · {{ pack.reel_script.duration_seconds }}s</div>
                <div class="script">{{ pack.reel_script.voiceover_full }}</div>
                {% if pack.reel_script.frames %}
                <ol class="frame-list">
                  {% for f in pack.reel_script.frames %}<li><strong>{{ f.time }}</strong> — {{ f.on_screen }}{% if f.visual %} <span class="muted">({{ f.visual }})</span>{% endif %}</li>{% endfor %}
                </ol>
                {% endif %}
              </div>
              {% endif %}

              {% if pack.carousel_slides %}
              <div class="panel">
                <div class="kicker">Carousel outline</div>
                <ol class="frame-list">
                  {% for s in pack.carousel_slides %}<li><strong>{{ s.title }}</strong> — {{ s.body }}</li>{% endfor %}
                </ol>
              </div>
              {% endif %}
            </div>
          </div>
        </div></body></html>
        """,
        head=_head(f"Draft {draft_id}"),
        draft=draft,
        pack=pack,
        pub=pub,
        preview_exists=preview_exists,
        slides=slides,
    )
    return html


@app.route("/draft/<int:draft_id>/preview.png")
def draft_preview(draft_id: int):
    path = _render_dir(draft_id) / "preview.png"
    if not path.exists():
        abort(404)
    return send_file(path)


@app.route("/draft/<int:draft_id>/slide/<int:n>.png")
def draft_slide(draft_id: int, n: int):
    path = _render_dir(draft_id) / f"slide_{n:02d}.png"
    if not path.exists():
        abort(404)
    return send_file(path)


@app.post("/draft/<int:draft_id>/approve")
def approve_draft(draft_id: int):
    conn = db()
    draft = get_draft(conn, draft_id)
    if draft["status"] not in {"draft", "sent"}:
        flash(f"Draft #{draft_id} is already {draft['status']}.", "error")
        return redirect(url_for("draft_detail", draft_id=draft_id))
    now = iso(utc_now())
    conn.execute("UPDATE drafts SET status='approved', approved_at=?, updated_at=? WHERE id=?", (now, now, draft_id))
    conn.execute("UPDATE stories SET status='approved', updated_at=? WHERE id=?", (now, draft["story_id"]))
    conn.commit()
    try:
        manifest = render_carousel(draft_id)
        flash(f"Approved and rendered {manifest['slide_count']} slides (theme: {manifest.get('theme')}).")
    except Exception as exc:  # noqa: BLE001
        flash(f"Approved, but rendering failed: {type(exc).__name__}: {str(exc)[:200]}", "error")
    return redirect(url_for("draft_detail", draft_id=draft_id))


@app.post("/draft/<int:draft_id>/reject")
def reject_draft(draft_id: int):
    conn = db()
    draft = get_draft(conn, draft_id)
    now = iso(utc_now())
    conn.execute("UPDATE drafts SET status='rejected', rejected_at=?, updated_at=? WHERE id=?", (now, now, draft_id))
    conn.execute("UPDATE stories SET status='rejected', updated_at=? WHERE id=?", (now, draft["story_id"]))
    conn.commit()
    flash(f"Draft #{draft_id} rejected.")
    return redirect(url_for("draft_detail", draft_id=draft_id))


@app.post("/draft/<int:draft_id>/save_caption")
def save_caption(draft_id: int):
    conn = db()
    draft = get_draft(conn, draft_id)
    if draft["status"] not in {"draft", "sent"}:
        flash("Caption is locked after approval.", "error")
        return redirect(url_for("draft_detail", draft_id=draft_id))
    caption = (request.form.get("caption") or "").strip()
    if not caption:
        flash("Caption cannot be empty.", "error")
        return redirect(url_for("draft_detail", draft_id=draft_id))
    if len(caption) > 2200:
        flash("Caption is longer than 2,200 characters.", "error")
        return redirect(url_for("draft_detail", draft_id=draft_id))
    pack = draft["pack"]
    pack["caption"] = caption
    conn.execute("UPDATE drafts SET pack_json=?, updated_at=? WHERE id=?", (json.dumps(pack, ensure_ascii=False), iso(utc_now()), draft_id))
    conn.commit()
    flash("Caption saved.")
    return redirect(url_for("draft_detail", draft_id=draft_id))


@app.post("/draft/<int:draft_id>/send_telegram")
def send_telegram(draft_id: int):
    try:
        send_draft_message(db(), draft_id)
        flash("Draft sent to Telegram.")
    except Exception as exc:  # noqa: BLE001
        flash(f"Could not send to Telegram: {type(exc).__name__}: {str(exc)[:160]}", "error")
    return redirect(url_for("draft_detail", draft_id=draft_id))


@app.post("/draft/<int:draft_id>/render")
def render_draft(draft_id: int):
    try:
        manifest = render_carousel(draft_id)
        flash(f"Re-rendered {manifest['slide_count']} slides (theme: {manifest.get('theme')}).")
    except Exception as exc:  # noqa: BLE001
        flash(f"Render failed: {type(exc).__name__}: {str(exc)[:200]}", "error")
    return redirect(url_for("draft_detail", draft_id=draft_id))


@app.post("/draft/<int:draft_id>/schedule_cloud")
def schedule_cloud(draft_id: int):
    try:
        when = next_slot()
        result = schedule_draft_to_cloud(draft_id, when)
        flash(f"Scheduled to AWS cloud for {when.strftime('%Y-%m-%d %I:%M %p %Z')}. Laptop can be turned off; Telegram will confirm when it's live.")
    except Exception as exc:  # noqa: BLE001
        flash(f"Cloud scheduling failed: {type(exc).__name__}: {str(exc)[:220]}", "error")
    return redirect(url_for("draft_detail", draft_id=draft_id))


@app.post("/draft/<int:draft_id>/publish")
def publish_draft(draft_id: int):
    try:
        result = publish_carousel(draft_id, dry_run=False)
        flash(f"Published to Instagram: {result.get('permalink') or result.get('media_id')}")
    except PublishError as exc:
        flash(f"Publishing failed: {exc}", "error")
    except Exception as exc:  # noqa: BLE001
        flash(f"Publishing failed: {type(exc).__name__}: {str(exc)[:200]}", "error")
    return redirect(url_for("draft_detail", draft_id=draft_id))


@app.post("/draft/<int:draft_id>/regenerate")
def regenerate_draft(draft_id: int):
    conn = db()
    draft = get_draft(conn, draft_id)
    try:
        new_id, _pack = create_draft(conn, draft["story_id"], force=True)
        flash(f"New draft #{new_id} created.")
        return redirect(url_for("draft_detail", draft_id=new_id))
    except Exception as exc:  # noqa: BLE001
        flash(f"Regeneration failed: {type(exc).__name__}: {str(exc)[:200]}", "error")
        return redirect(url_for("draft_detail", draft_id=draft_id))


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m pipeline.webapp")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args(argv)
    print(f"Erebus Studio dashboard: http://{args.host}:{args.port}", flush=True)
    app.run(host=args.host, port=args.port, debug=False, use_reloader=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
