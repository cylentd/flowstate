"""Fixture pages for the blind-discovery tests: a card over a button, and a pad game whose prompt lands on the pad."""

CARD_PAGE = """<!doctype html><body style="margin:0"><button id="build" style="position:absolute;left:20px;top:100px;width:60px;height:36px">Build</button>
<div class="welcome" style="position:absolute;left:10px;top:{card_top}px;width:200px;height:200px">Hello</div></body>"""

# A top-down walk: holding a thumb on `.pad` moves world.pos, turned by a camera angle the walker is never told.
# Within PROMPT_RADIUS of the shop a prompt button appears at {prompt_left}px; at 10px it sits on the pad, at 260px it does not.
PAD_PAGE = """<!doctype html><body style="margin:0;touch-action:none">
<div id="surface" style="position:absolute;inset:0;background:#cde"></div>
<div class="pad" style="position:absolute;left:0;top:600px;width:200px;height:244px;background:#99a"></div>
<button id="prompt" style="position:absolute;left:{prompt_left}px;top:640px;width:100px;height:44px;display:none;z-index:5">Enter</button>
<script>
window.world = {{pos: {{x: 0, z: 0}}}};
const CAMERA = 0.7, SPEED = 10, SHOP = [20, 0], PROMPT_RADIUS = 10, THROW_PX = 40;
let origin = null, vector = [0, 0], last = performance.now();
addEventListener('touchstart', (e) => {{ if (!e.target.closest('button')) {{ origin = [e.touches[0].clientX, e.touches[0].clientY]; vector = [0, 0]; }} }});
addEventListener('touchmove', (e) => {{ if (origin) vector = [e.touches[0].clientX - origin[0], e.touches[0].clientY - origin[1]]; }});
addEventListener('touchend', () => {{ origin = null; vector = [0, 0]; }});
(function frame(now) {{
  const dt = (now - last) / 1000; last = now;
  world.pos.x += (vector[0] * Math.cos(CAMERA) - vector[1] * Math.sin(CAMERA)) / THROW_PX * SPEED * dt;
  world.pos.z += (vector[0] * Math.sin(CAMERA) + vector[1] * Math.cos(CAMERA)) / THROW_PX * SPEED * dt;
  const near = Math.hypot(world.pos.x - SHOP[0], world.pos.z - SHOP[1]) < PROMPT_RADIUS;
  document.getElementById('prompt').style.display = near ? 'block' : 'none';
  requestAnimationFrame(frame);
}})(last);
</script></body>"""

PAD_DIV = '<div class="pad" style="position:absolute;left:0;top:600px;width:200px;height:244px;background:#99a"></div>\n'
NOWHERE_PAGE = PAD_PAGE.replace(PAD_DIV, '')  # the same game with the pad drawn nowhere

BROKEN_LEFT = 10  # prompt over the pad
FIXED_LEFT = 260  # prompt clear of the pad
VIEWPORT = {'id': 'phone', 'width': 390, 'height': 844, 'touch': True}
MOVE = {'selector': '.pad', 'surface': '#surface', 'probe': '() => [world.pos.x, world.pos.z]'}
AT_MOVE = {'at': [0.25, 0.78], 'surface': '#surface', 'probe': MOVE['probe']}  # the same pad, declared by where a thumb starts it
