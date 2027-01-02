"""Build a self-contained, read-only section review document."""

from base64 import b64encode
from dataclasses import asdict
from hashlib import sha256
from html import escape
from json import dumps
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .review import Review


_STYLE = """
:root {color-scheme:light; font:15px system-ui,sans-serif; color:#152a40; background:#eef2f6}
body {overflow-wrap:anywhere; max-width:1360px; margin:0 auto; padding:1.4rem}
h1,h2,p {margin:0 0 .6rem}
h2 {font-size:1.06rem}
header,.panel {background:white; padding:1rem; border:1px solid #cfdae4; border-radius:.45rem}
header,.selection,.figures,section {margin-bottom:1rem}
.selection {display:flex; gap:.65rem 1rem; flex-wrap:wrap; align-items:center}
select,button {font:inherit; padding:.3rem; color:inherit}
.figures,.sections {display:grid; grid-template-columns:1fr 1fr; gap:1rem}
.sections {margin-bottom:1rem}
canvas {display:block; width:100%; height:auto; aspect-ratio:2/1}
canvas[data-select] {cursor:crosshair}
figure {margin:0; min-width:0}
figcaption,.fine {font-size:.86rem; color:#41596e}
table {border-collapse:collapse; width:100%}
th,td {text-align:left; padding:.28rem .5rem; border-bottom:1px solid #dce4ea; overflow-wrap:anywhere}
th {font-weight:600}
dt {font-weight:600}
dd {margin:0 0 .36rem}
.baseline {color:#23578c}
.option {color:#a34814}
.missing {color:#812452}
@media (max-width:800px) {.figures,.sections {grid-template-columns:1fr}}
"""

_SCRIPT = """
'use strict';
const data = JSON.parse(document.getElementById('review-data').textContent);
const byId = id => document.getElementById(id);
const station = byId('station');
const sides = ['baseline', 'option'];
const colors = ['#23578c', '#a34814'];
const marks = new Map();
const number = new Intl.NumberFormat('en', {maximumFractionDigits: 6, useGrouping: false});
const format = value => value === null ? 'Missing' : number.format(value);
const metres = value => value === null ? 'Missing' : format(value) + ' m';
const difference = (baseline, option) => baseline === null || option === null ? null : option - baseline;
const inWindow = s => s >= data.window.start_m && s <= data.window.end_m;
const editable = s => data.window.editable.some(([start, end]) => s > start && s < end);
const scope = s => !inWindow(s) ? 'Context' : editable(s) ? 'Editable' : 'Locked';

function extent(values) {
    const known = values.filter(value => value !== null);
    if (!known.length) return [-1, 1];
    const min = known.reduce((a, b) => Math.min(a, b));
    const max = known.reduce((a, b) => Math.max(a, b));
    const padding = (max - min) * .05 || 1;
    return [min - padding, max + padding];
}
function plot(canvas, xs, ys, xLabel, yLabel, equal = false, reverseX = false) {
    const ctx = canvas.getContext('2d');
    const scale = window.devicePixelRatio || 1;
    const width = 720, height = 360;
    canvas.width = width * scale;
    canvas.height = height * scale;
    ctx.scale(scale, scale);
    const left = 88, right = width - 30, top = 25, bottom = height - 54;
    let [loX, hiX] = extent(xs);
    let [loY, hiY] = extent(ys);
    if (equal) {
        const unit = Math.max((hiX - loX) / (right - left), (hiY - loY) / (bottom - top));
        const midX = (loX + hiX) * .5, midY = (loY + hiY) * .5;
        loX = midX - unit * (right - left) * .5;
        hiX = midX + unit * (right - left) * .5;
        loY = midY - unit * (bottom - top) * .5;
        hiY = midY + unit * (bottom - top) * .5;
    }
    const x = value => reverseX
        ? right - (value - loX) / (hiX - loX) * (right - left)
        : left + (value - loX) / (hiX - loX) * (right - left);
    const y = value => bottom - (value - loY) / (hiY - loY) * (bottom - top);
    return {ctx, width, height, left, right, top, bottom, loX, hiX, loY, hiY, x, y, xLabel, yLabel};
}
function axes(p) {
    const {ctx, left, right, top, bottom, loX, hiX, loY, hiY, x, y, xLabel, yLabel} = p;
    ctx.font = '13px system-ui';
    ctx.lineWidth = 1;
    ctx.strokeStyle = '#c9d7e3';
    ctx.fillStyle = '#243d53';
    for (let i = 0; i <= 4; i++) {
        const xv = loX + (hiX - loX) * i / 4;
        const yv = loY + (hiY - loY) * i / 4;
        ctx.beginPath();
        ctx.moveTo(x(xv), top);
        ctx.lineTo(x(xv), bottom);
        ctx.moveTo(left, y(yv));
        ctx.lineTo(right, y(yv));
        ctx.stroke();
        ctx.textAlign = 'center';
        ctx.fillText(format(Number(xv.toPrecision(9))), x(xv), bottom + 18);
        ctx.textAlign = 'right';
        ctx.fillText(format(Number(yv.toPrecision(9))), left - 6, y(yv) + 4);
    }
    ctx.textAlign = 'center';
    ctx.fillText(xLabel, (left + right) / 2, bottom + 43);
    ctx.textAlign = 'left';
    ctx.fillText(yLabel, left, top - 9);
}
function shade(p, from, to, color) {
    p.ctx.fillStyle = color;
    p.ctx.fillRect(p.x(from), p.top, p.x(to) - p.x(from), p.bottom - p.top);
}
function line(p, coords, color, dashed = false) {
    const ctx = p.ctx;
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.setLineDash(dashed ? [5, 4] : []);
    ctx.beginPath();
    let connected = false;
    for (const [x, y] of coords) {
        if (y === null) {
            connected = false;
        } else if (connected) {
            ctx.lineTo(p.x(x), p.y(y));
        } else {
            ctx.moveTo(p.x(x), p.y(y));
            connected = true;
        }
    }
    ctx.stroke();
    ctx.setLineDash([]);
    for (const [x, y] of coords) {
        if (y !== null) dot(p, p.x(x), p.y(y), color, 1.8);
    }
}
function dot(p, x, y, color, radius) {
    p.ctx.beginPath();
    p.ctx.fillStyle = color;
    p.ctx.arc(x, y, radius, 0, Math.PI * 2);
    p.ctx.fill();
}
function missing(p, x) {
    p.ctx.fillStyle = '#812452';
    p.ctx.textAlign = 'center';
    p.ctx.fillText('x', p.x(x), p.bottom - 6);
}
function target(p, x, y, index, targets) {
    targets.push([p.x(x), p.y(y), index]);
}
const rows = data.rows;
const points = sides.map(side => rows.map(row => row[side]));
const chainages = rows.map(row => row.s_m);
const planEast = points.flatMap(alignment => alignment.map(point => point.east_m));
const planNorth = points.flatMap(alignment => alignment.map(point => point.north_m));
const profileElevations = points.flatMap(alignment => alignment.flatMap(point => [point.design_m, point.ground_m]));

function update(index) {
    const row = rows[index];
    station.selectedIndex = index;
    byId('summary').textContent = scope(row.s_m) + ' · Baseline ' + metres(row.s_m)
        + ' · Depth change ' + metres(row.delta_m);
    byId('changes').textContent = 'Option minus baseline · Design '
        + metres(difference(row.baseline.design_m, row.option.design_m))
        + ' · Terrain ' + metres(difference(row.baseline.ground_m, row.option.ground_m));
    const plan = plot(byId('plan'), planEast, planNorth, 'Easting (m)', 'Northing (m)', true);
    axes(plan);
    const profile = plot(byId('profile'), chainages, profileElevations, 'Baseline ground chainage (m)', 'Elevation (m)');
    shade(profile, profile.loX, data.window.start_m, '#e6ebf0');
    shade(profile, data.window.end_m, profile.hiX, '#e6ebf0');
    for (const [start, end] of data.window.editable) shade(profile, start, end, '#def1e8');
    axes(profile);
    const planTargets = [], profileTargets = [];
    const offsetValues = [0, ...sides.flatMap(side => row[side].offsets.map(([offset]) => offset))];
    const sectionElevations = sides.flatMap(side => {
        const point = row[side];
        return [point.design_m, point.ground_m, ...point.offsets.map(([, ground]) => ground)];
    });

    sides.forEach((side, sideIndex) => {
        const color = colors[sideIndex], point = row[side], alignment = points[sideIndex];
        line(plan, alignment.map(p => [p.east_m, p.north_m]), color, true);
        line(plan, rows.filter(r => inWindow(r.s_m)).map(r => [r[side].east_m, r[side].north_m]), color);
        alignment.forEach((p, i) => target(plan, p.east_m, p.north_m, i, planTargets));
        line(profile, alignment.map((p, i) => [rows[i].s_m, p.design_m]), color);
        line(profile, alignment.map((p, i) => [rows[i].s_m, p.ground_m]), color, true);
        alignment.forEach((p, i) => {
            if (p.ground_m === null) missing(profile, rows[i].s_m);
            target(profile, rows[i].s_m, p.design_m, i, profileTargets);
            if (p.ground_m !== null) target(profile, rows[i].s_m, p.ground_m, i, profileTargets);
        });

        const section = plot(byId(side + '-section'), offsetValues, sectionElevations,
            'Native offset (m) · positive left', 'Elevation (m)', false, true);
        axes(section);
        line(section, point.offsets, '#306c54');
        for (const [offset, ground] of point.offsets) if (ground === null) missing(section, offset);
        if (point.ground_m !== null) dot(section, section.x(0), section.y(point.ground_m), '#306c54', 4);
        dot(section, section.x(0), section.y(point.design_m), color, 5);
        byId(side + '-title').textContent = side + ' native section · ' + metres(point.s_m);
        byId(side + '-section-note').textContent = point.offsets.length
            ? 'Centreline design dot · Green terrain · x Missing offset terrain'
            : 'No lateral terrain samples · Centreline design dot';
        for (const [key, value] of Object.entries({
            alignment: point.alignment,
            location: metres(point.s_m) + ' · E ' + metres(point.east_m) + ' · N ' + metres(point.north_m),
            source: point.source + ' · ' + metres(point.resolution_m),
            design: metres(point.design_m),
            ground: metres(point.ground_m),
            depth: metres(point.depth_m),
            coverage: point.ground_m !== null ? 'Sampled' : 'Missing · ' + (point.reason || 'No sample'),
            offsets: point.offsets.length
                ? point.offsets.filter(([, ground]) => ground === null).length + ' missing of ' + point.offsets.length
                : 'No samples'
        })) byId(side + '-' + key).textContent = value;
    });

    sides.forEach((side, i) => {
        const point = row[side], color = colors[i];
        dot(plan, plan.x(point.east_m), plan.y(point.north_m), color, 5);
        dot(profile, profile.x(row.s_m), profile.y(point.design_m), color, 5);
        if (point.ground_m !== null) dot(profile, profile.x(row.s_m), profile.y(point.ground_m), color, 5);
    });
    marks.set('plan', [plan.width, plan.height, planTargets]);
    marks.set('profile', [profile.width, profile.height, profileTargets]);
}
for (const id of ['plan', 'profile']) {
    const canvas = byId(id);
    canvas.addEventListener('click', event => {
        const [width, height, targets] = marks.get(id);
        const box = canvas.getBoundingClientRect();
        const x = (event.clientX - box.left) * width / box.width;
        const y = (event.clientY - box.top) * height / box.height;
        const nearest = targets.reduce((best, [tx, ty, index]) => {
            const distance = id === 'profile' ? Math.abs(tx - x) : Math.hypot(tx - x, ty - y);
            return distance < best.distance ? {distance, index} : best;
        }, {distance: Infinity, index: 0});
        update(nearest.index);
    });
}
rows.forEach(row => {
    const item = document.createElement('option');
    item.textContent = metres(row.s_m) + ' · ' + scope(row.s_m);
    station.append(item);
});
station.addEventListener('change', () => update(station.selectedIndex));
byId('previous').addEventListener('click', () => update(Math.max(0, station.selectedIndex - 1)));
byId('next').addEventListener('click', () => update(Math.min(rows.length - 1, station.selectedIndex + 1)));
const critical = byId('critical');
for (const index of data.critical) {
    const row = rows[index], button = document.createElement('button');
    button.type = 'button';
    button.textContent = metres(row.s_m) + ' (' + metres(row.delta_m) + ')';
    button.addEventListener('click', () => update(index));
    critical.append(button);
}
if (!data.critical.length) critical.append('No known comparisons');
update(data.initial ?? data.critical[0] ?? rows.findIndex(row => inWindow(row.s_m)));
"""

_FIELDS = (
    ("alignment", "Alignment revision"),
    ("location", "Native location"),
    ("source", "Terrain source and resolution"),
    ("design", "Centreline design"),
    ("ground", "Centreline terrain"),
    ("depth", "Depth (+ fill, - cut)"),
    ("coverage", "Centreline terrain coverage"),
    ("offsets", "Offset terrain coverage"),
)


def review_html(review: Review, *, initial_s_m: float | None = None, comment: str = "") -> str:
    """Return a standalone UTF-8 HTML document for browsing the sampled review.

    Supply an exact sampled baseline distance in metres to reopen a saved view.
    The caller owns file creation. All display data are embedded as JSON and
    handled as text or numerical samples. No external assets are required.
    """
    chainage_indices = {row.s_m: index for index, row in enumerate(review.rows)}
    rows: list[dict[str, object]] = []
    for row in review.rows:
        baseline = asdict(row.baseline) | {"depth_m": row.baseline.depth_m}
        option = asdict(row.option) | {"depth_m": row.option.depth_m}
        rows.append({"s_m": row.s_m, "delta_m": row.delta_m, "baseline": baseline, "option": option})
    payload = dumps(
        {
            "initial": None if initial_s_m is None else chainage_indices[review.at(initial_s_m).s_m],
            "window": asdict(review.window),
            "rows": rows,
            "critical": [chainage_indices[row.s_m] for row in review.critical()],
        },
        ensure_ascii=True,
        allow_nan=False,
        separators=(",", ":"),
    ).replace("<", "\\u003c")
    note = f"<p><strong>Review note</strong> {escape(comment)}</p>" if comment else ""
    name = escape(review.name)
    frame = review.frame
    ref = frame.ref
    frame_text = escape(f"{ref.project_id}/{ref.entity_id}@{ref.revision_id}")
    script_hash = b64encode(sha256(_SCRIPT.encode()).digest()).decode("ascii")
    details = "\n".join(
        f'<tr><th scope="row">{label}</th><td id="baseline-{key}"></td><td id="option-{key}"></td></tr>'
        for key, label in _FIELDS
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{script_hash}'; base-uri 'none'; form-action 'none'">
<title>{name} · Section review</title>
<style>{_STYLE}</style>
</head>
<body>
<header>
<h1>{name}</h1>
{note}
<p>Sampled alignment screening · {escape(review.level)}</p>
<p class="fine">Frame {frame_text} · CRS {escape(frame.horizontal_crs)} · Vertical datum {escape(frame.vertical_datum)}</p>
<p class="fine">Baseline window {review.window.start_m:g} to {review.window.end_m:g} m · Up to {review.window.context_m:g} m context each side</p>
</header>
<noscript><p>Enable JavaScript to inspect the linked screening samples.</p></noscript>
<div class="selection panel">
<label for="station">Baseline ground chainage</label><select id="station"></select>
<button type="button" id="previous">Previous sample</button><button type="button" id="next">Next sample</button>
<output id="summary" aria-live="polite"></output>
<span id="changes" class="fine"></span>
</div>
<div class="selection panel" id="critical"><strong>Largest sampled depth changes</strong></div>
<div class="figures">
<figure class="panel"><h2>Plan</h2>
<canvas id="plan" data-select role="img" aria-label="Plan. Select a sample using the chainage control or click the trace."></canvas>
<figcaption><span class="baseline">Baseline</span> · <span class="option">Option</span> · Dashed context · Equal plan scale</figcaption>
</figure>
<figure class="panel"><h2>Longitudinal profile</h2>
<canvas id="profile" data-select role="img" aria-label="Profile. Select a sample using the chainage control or click the trace."></canvas>
<figcaption>Solid design · Dashed terrain · Green editable · Grey context · x Missing terrain</figcaption>
</figure>
</div>
<div class="sections">
<figure class="panel"><h2 id="baseline-title">Baseline native section</h2>
<canvas id="baseline-section" role="img" aria-label="Baseline native offset section"></canvas>
<figcaption id="baseline-section-note"></figcaption></figure>
<figure class="panel"><h2 id="option-title">Option native section</h2>
<canvas id="option-section" role="img" aria-label="Option native offset section"></canvas>
<figcaption id="option-section-note"></figcaption></figure>
</div>
<section class="panel"><h2>Selected sample evidence</h2>
<table><thead><tr><th scope="col">Evidence</th><th scope="col">Baseline</th><th scope="col">Option</th></tr></thead>
<tbody>{details}</tbody></table>
</section>
<p class="fine">Connecting lines guide the eye between samples. Section offsets are relative to each alignment.
Centreline depths combine the displayed design and terrain revisions.</p>
<script type="application/json" id="review-data">{payload}</script>
<script>{_SCRIPT}</script>
</body>
</html>
"""
