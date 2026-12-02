"""시민 공지 분야·세부 분류 그림(SVG)을 만든다.

시제품 포스터(assets/posters/*.svg)와 같은 720×540 양식이다: 단색 배경, 영문 머리말, 한글 2줄 문구, 단순한 사물 그림.
특정 공지의 사실을 말하지 않는 분위기 문구만 쓰고, 아래에 '분야 · 세부'와 분류 그림이라는 표시를 넣는다.
분류 규칙은 lib/data/illustrations.dart가 원본이다. 여기 ID와 그쪽 ID가 같아야 한다(시험이 파일 존재를 확인).

사용: python3 tool/make_kind_posters.py   (assets/posters/kinds/에 <id>-1.svg, <id>-2.svg를 쓴다)
"""
import math
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parent.parent / "assets/posters/kinds"

# (배경, 글자, 강조1, 강조2, 밝은 면)
PALETTES = {
    "forest": ("#173c34", "#f4e9c8", "#e8d6a8", "#8fb8a0", "#2c5a4e"),
    "sky": ("#d9e6f0", "#23384f", "#e9875f", "#5f8fb3", "#ffffff"),
    "mustard": ("#f2c14e", "#3b2f1e", "#e2673f", "#4c7a5f", "#fff4dc"),
    "plum": ("#563a69", "#f4e9c8", "#f2c14e", "#d7b9e8", "#6e4f84"),
    "sand": ("#e8ddd0", "#3a352f", "#8a5a44", "#6f7d63", "#f8f3ec"),
    "navy": ("#244a73", "#f3efe6", "#f2b134", "#8fc1e3", "#35608f"),
    "blush": ("#f3d9d2", "#4a2b2b", "#d9544d", "#7a9e7e", "#fff8f5"),
    "sage": ("#dfe8d5", "#2f3d2a", "#e07a3f", "#5f8a5a", "#ffffff"),
    "charcoal": ("#2f2f33", "#f2ede4", "#f2c14e", "#e9875f", "#46464d"),
    "coral": ("#ef8a6a", "#2e2220", "#fff1d6", "#2f5d62", "#f7b49c"),
}

CATEGORY_NAMES = {
    "education": "교육·배움",
    "culture": "행사·문화",
    "construction_traffic": "공사·교통",
    "support": "지원·혜택",
    "living": "생활정보",
}


# ---- 사물 그림. c=(배경, 글자, 강조1, 강조2, 밝은 면). 그림 영역은 대략 x 400~690, y 220~500.
def kite(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M560 230 L630 310 L560 400 L490 310 Z" fill="{a1}"/>'
            f'<path d="M560 230 L560 400 M490 310 L630 310" stroke="{ink}" stroke-width="4" opacity=".55"/>'
            f'<path d="M560 400 q-20 30 0 50 t0 50" stroke="{ink}" stroke-width="3" fill="none" opacity=".6"/>'
            f'<rect x="430" y="430" width="52" height="52" rx="6" fill="{a2}"/><rect x="488" y="448" width="34" height="34" rx="5" fill="{hi}"/>')


def phone(c):
    bg, ink, a1, a2, hi = c
    return (f'<g transform="rotate(12 560 360)"><rect x="495" y="235" width="140" height="250" rx="22" fill="{ink}"/>'
            f'<rect x="507" y="255" width="116" height="210" rx="10" fill="{hi}"/>'
            f'<rect x="522" y="275" width="38" height="38" rx="9" fill="{a1}"/><rect x="570" y="275" width="38" height="38" rx="9" fill="{a2}"/>'
            f'<rect x="522" y="330" width="86" height="9" rx="4" fill="{a2}" opacity=".6"/><rect x="522" y="348" width="62" height="9" rx="4" fill="{a2}" opacity=".6"/>'
            f'<rect x="545" y="243" width="40" height="5" rx="2" fill="{hi}" opacity=".5"/></g>')


def cake(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="470" y="360" width="200" height="110" rx="10" fill="{a2}"/>'
            f'<path d="M470 372 q25 30 50 0 t50 0 t50 0 t50 0 V360 H470 Z" fill="{hi}"/>'
            f'<rect x="490" y="300" width="160" height="65" rx="8" fill="{a1}"/>'
            f'<path d="M490 312 q20 22 40 0 t40 0 t40 0 t40 0 V300 H490 Z" fill="{hi}"/>'
            f'<circle cx="570" cy="285" r="15" fill="{a1}"/><rect x="568" y="262" width="4" height="12" fill="{ink}"/>'
            f'<rect x="455" y="470" width="230" height="10" rx="5" fill="{ink}" opacity=".35"/>')


def palette(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M560 250 c80 0 120 50 110 110 c-6 36 -40 30 -60 40 c-20 10 -5 50 -50 60 c-70 15 -130 -40 -125 -110 c4 -60 55 -100 125 -100 Z" fill="{hi}"/>'
            f'<circle cx="520" cy="310" r="18" fill="{a1}"/><circle cx="575" cy="295" r="16" fill="{a2}"/><circle cx="625" cy="330" r="15" fill="{ink}" opacity=".7"/>'
            f'<circle cx="500" cy="370" r="16" fill="{a2}" opacity=".7"/><circle cx="560" cy="430" r="14" fill="{bg}"/>'
            f'<g transform="rotate(-35 470 420)"><rect x="380" y="412" width="150" height="14" rx="7" fill="{ink}"/><path d="M530 405 l40 12 l-40 12 Z" fill="{a1}"/></g>')


def cap(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M560 255 L690 315 L560 375 L430 315 Z" fill="{ink}"/>'
            f'<path d="M490 345 v60 q70 40 140 0 v-60 l-70 32 Z" fill="{ink}" opacity=".85"/>'
            f'<path d="M560 315 L650 340 V420" stroke="{a1}" stroke-width="5" fill="none"/><circle cx="650" cy="428" r="10" fill="{a1}"/>'
            f'<rect x="430" y="455" width="230" height="22" rx="11" fill="{a2}" opacity=".8"/>')


def bulb(c):
    bg, ink, a1, a2, hi = c
    return (f'<circle cx="560" cy="320" r="78" fill="{a1}"/><circle cx="535" cy="295" r="22" fill="{hi}" opacity=".55"/>'
            f'<rect x="525" y="390" width="70" height="40" rx="8" fill="{ink}" opacity=".85"/>'
            f'<rect x="530" y="436" width="60" height="12" rx="6" fill="{ink}" opacity=".7"/><rect x="540" y="454" width="40" height="12" rx="6" fill="{ink}" opacity=".55"/>'
            f'<path d="M455 250 l-25 -18 M665 250 l25 -18 M450 330 h-30 M670 330 h30" stroke="{a2}" stroke-width="6" stroke-linecap="round"/>')


def sprout(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M500 390 h140 l-18 90 h-104 Z" fill="{a1}"/><rect x="490" y="378" width="160" height="22" rx="6" fill="{ink}" opacity=".8"/>'
            f'<path d="M570 380 V300" stroke="{a2}" stroke-width="8"/>'
            f'<path d="M570 320 c-10 -55 -70 -60 -95 -40 c20 40 60 55 95 40 Z" fill="{a2}"/>'
            f'<path d="M570 300 c10 -60 75 -70 100 -45 c-20 45 -65 60 -100 45 Z" fill="{a2}" opacity=".8"/>')


def mic(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="525" y="240" width="80" height="140" rx="40" fill="{ink}"/>'
            f'<path d="M538 270 h54 M538 295 h54 M538 320 h54" stroke="{hi}" stroke-width="5" opacity=".45"/>'
            f'<path d="M495 330 q0 90 70 90 q70 0 70 -90" stroke="{a1}" stroke-width="10" fill="none" stroke-linecap="round"/>'
            f'<rect x="560" y="420" width="10" height="45" fill="{a1}"/><rect x="510" y="462" width="110" height="14" rx="7" fill="{a1}"/>')


def guitar(c):
    bg, ink, a1, a2, hi = c
    return (f'<g transform="rotate(-30 560 370)"><circle cx="560" cy="420" r="62" fill="{a1}"/><circle cx="560" cy="350" r="48" fill="{a1}"/>'
            f'<circle cx="560" cy="395" r="18" fill="{ink}"/><rect x="551" y="210" width="18" height="170" fill="{ink}"/>'
            f'<rect x="540" y="195" width="40" height="34" rx="6" fill="{ink}"/><rect x="535" y="450" width="50" height="10" rx="4" fill="{ink}"/></g>')


def pencil(c):
    bg, ink, a1, a2, hi = c
    return (f'<g transform="rotate(-38 560 360)"><rect x="430" y="335" width="230" height="50" fill="{a1}"/>'
            f'<rect x="430" y="335" width="230" height="16" fill="{hi}" opacity=".35"/><rect x="400" y="335" width="34" height="50" rx="6" fill="{a2}"/>'
            f'<path d="M660 335 L715 360 L660 385 Z" fill="{hi}"/><path d="M698 352 L715 360 L698 368 Z" fill="{ink}"/></g>'
            f'<rect x="430" y="470" width="220" height="10" rx="5" fill="{ink}" opacity=".3"/>')


def bunting(c):
    bg, ink, a1, a2, hi = c
    flags = "".join(f'<path d="M{410 + i * 56} {250 + (i % 2) * 6} l28 50 l28 -50 Z" fill="{(a1, a2, hi)[i % 3]}"/>' for i in range(5))
    return (f'<path d="M400 250 q140 30 290 0" stroke="{ink}" stroke-width="3" fill="none" opacity=".6"/>{flags}'
            f'<rect x="520" y="340" width="80" height="110" rx="34" fill="{a1}"/><rect x="545" y="325" width="30" height="18" rx="4" fill="{ink}"/>'
            f'<path d="M520 395 h80" stroke="{hi}" stroke-width="4" opacity=".7"/><rect x="550" y="450" width="20" height="22" rx="4" fill="{ink}"/>')


def ball(c):
    bg, ink, a1, a2, hi = c
    return (f'<circle cx="540" cy="360" r="95" fill="{hi}"/>'
            f'<path d="M540 325 l33 24 l-12 39 h-42 l-12 -39 Z" fill="{ink}"/>'
            f'<path d="M540 325 V275 M573 349 l45 -15 M561 388 l25 40 M519 388 l-25 40 M507 349 l-45 -15" stroke="{ink}" stroke-width="5"/>'
            f'<rect x="635" y="420" width="50" height="60" rx="6" fill="{a1}"/><path d="M625 380 h70 v20 q0 30 -35 30 q-35 0 -35 -30 Z" fill="{a1}"/>')


def note(c):
    bg, ink, a1, a2, hi = c
    lines = "".join(f'<path d="M400 {300 + i * 28} H690" stroke="{hi}" stroke-width="3" opacity=".5"/>' for i in range(5))
    return (f'{lines}<path d="M540 250 L640 230 V420" stroke="{a1}" stroke-width="16" fill="none"/>'
            f'<path d="M540 250 V440" stroke="{a1}" stroke-width="16"/><path d="M540 250 L640 230 V275 L540 295 Z" fill="{a1}"/>'
            f'<ellipse cx="510" cy="445" rx="38" ry="26" fill="{a1}" transform="rotate(-20 510 445)"/>'
            f'<ellipse cx="610" cy="425" rx="38" ry="26" fill="{a1}" transform="rotate(-20 610 425)"/>')


def frame(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="440" y="240" width="240" height="200" rx="6" fill="{a1}"/><rect x="460" y="260" width="200" height="160" fill="{hi}"/>'
            f'<path d="M460 420 L530 340 L580 390 L615 355 L660 420 Z" fill="{a2}"/><circle cx="625" cy="300" r="20" fill="{a1}"/>'
            f'<rect x="520" y="455" width="80" height="12" rx="6" fill="{ink}" opacity=".35"/>')


def clapper(c):
    bg, ink, a1, a2, hi = c
    stripes = "".join(f'<path d="M{455 + i * 45} 300 l30 -38 h22 l-30 38 Z" fill="{hi}"/>' for i in range(5))
    return (f'<rect x="450" y="300" width="230" height="160" rx="10" fill="{ink}"/>'
            f'<g transform="rotate(-12 450 300)"><rect x="450" y="262" width="230" height="38" rx="6" fill="{ink}"/>{stripes}</g>'
            f'<rect x="470" y="330" width="120" height="10" rx="5" fill="{hi}" opacity=".5"/><rect x="470" y="355" width="80" height="10" rx="5" fill="{hi}" opacity=".5"/>'
            f'<circle cx="640" cy="420" r="18" fill="{a1}"/>')


def books(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="440" y="420" width="230" height="44" rx="6" fill="{a1}"/><rect x="455" y="376" width="200" height="44" rx="6" fill="{a2}"/>'
            f'<rect x="430" y="332" width="215" height="44" rx="6" fill="{hi}"/><rect x="470" y="288" width="170" height="44" rx="6" fill="{a1}" opacity=".85"/>'
            f'<path d="M455 442 h190 M470 398 h160 M445 354 h180 M485 310 h130" stroke="{ink}" stroke-width="3" opacity=".35"/>'
            f'<path d="M600 240 l18 30 l-18 -8 l-18 8 Z" fill="{a2}"/>')


def scissors(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="440" y="250" width="200" height="200" rx="12" fill="{hi}" transform="rotate(6 540 350)"/>'
            f'<path d="M470 300 h140 M470 340 h110 M470 380 h130" stroke="{a2}" stroke-width="8" stroke-linecap="round" opacity=".7"/>'
            f'<g transform="rotate(-25 600 420)"><path d="M600 420 L690 380" stroke="{ink}" stroke-width="12" stroke-linecap="round"/>'
            f'<path d="M600 420 L690 460" stroke="{ink}" stroke-width="12" stroke-linecap="round"/>'
            f'<circle cx="575" cy="395" r="20" fill="none" stroke="{a1}" stroke-width="10"/><circle cx="575" cy="447" r="20" fill="none" stroke="{a1}" stroke-width="10"/></g>')


def rosette(c):
    bg, ink, a1, a2, hi = c
    petals = "".join(f'<circle cx="{560 + 70 * math.cos(i * 0.785):.1f}" cy="{320 + 70 * math.sin(i * 0.785):.1f}" r="32" fill="{a1}"/>' for i in range(8))
    return (f'<path d="M520 360 L490 480 L525 460 L545 495 L560 380 Z" fill="{a2}"/><path d="M600 360 L630 480 L595 460 L575 495 L560 380 Z" fill="{a2}"/>'
            f'{petals}<circle cx="560" cy="320" r="70" fill="{hi}"/><circle cx="560" cy="320" r="48" fill="{a1}"/>'
            f'<path d="M560 290 l9 18 l20 3 l-15 14 l4 20 l-18 -10 l-18 10 l4 -20 l-15 -14 l20 -3 Z" fill="{hi}"/>')


def stall(c):
    bg, ink, a1, a2, hi = c
    scallops = "".join(f'<path d="M{450 + i * 46} 300 q23 34 46 0 Z" fill="{a1}"/>' for i in range(5))
    return (f'<path d="M440 300 L470 250 H650 L680 300 Z" fill="{a1}"/>{scallops}'
            f'<path d="M470 250 L460 300 M520 250 L515 300 M575 250 L575 300 M630 250 L635 300" stroke="{hi}" stroke-width="10" opacity=".7"/>'
            f'<rect x="460" y="330" width="210" height="140" fill="{hi}"/><rect x="460" y="420" width="210" height="50" fill="{a2}"/>'
            f'<rect x="485" y="385" width="50" height="35" rx="6" fill="{a1}"/><rect x="545" y="375" width="40" height="45" rx="6" fill="{bg}"/>'
            f'<path d="M465 300 V330 M665 300 V330" stroke="{ink}" stroke-width="4"/>')


def ticket(c):
    bg, ink, a1, a2, hi = c
    return (f'<g transform="rotate(-10 560 360)"><path d="M440 290 h240 v40 a22 22 0 0 0 0 44 v40 h-240 v-40 a22 22 0 0 0 0 -44 Z" fill="{a1}"/>'
            f'<path d="M600 295 V410" stroke="{hi}" stroke-width="4" stroke-dasharray="10 9"/>'
            f'<rect x="465" y="320" width="110" height="14" rx="7" fill="{hi}" opacity=".8"/><rect x="465" y="348" width="80" height="12" rx="6" fill="{hi}" opacity=".6"/>'
            f'<circle cx="640" cy="352" r="16" fill="{hi}"/></g>')


def cone(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="420" y="330" width="130" height="26" rx="4" fill="{hi}"/>'
            f'<path d="M430 330 l20 26 M470 330 l20 26 M510 330 l20 26" stroke="{a1}" stroke-width="12"/>'
            f'<rect x="430" y="356" width="10" height="110" fill="{ink}" opacity=".7"/><rect x="530" y="356" width="10" height="110" fill="{ink}" opacity=".7"/>'
            f'<path d="M600 260 L655 450 H545 Z" fill="{a1}"/><path d="M587 305 h26 l9 32 h-44 Z M572 360 h56 l9 32 h-74 Z" fill="{hi}"/>'
            f'<rect x="520" y="450" width="160" height="22" rx="5" fill="{a1}"/>')


def signal(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="545" y="390" width="20" height="95" fill="{ink}" opacity=".75"/>'
            f'<rect x="500" y="230" width="110" height="200" rx="26" fill="{ink}"/>'
            f'<circle cx="555" cy="276" r="24" fill="#e2673f"/><circle cx="555" cy="330" r="24" fill="{a1}" opacity=".45"/><circle cx="555" cy="384" r="24" fill="#5aa06f" opacity=".45"/>'
            f'<path d="M420 470 h270" stroke="{hi}" stroke-width="8" stroke-dasharray="30 22"/>')


def parking(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="555" y="350" width="14" height="130" fill="{ink}" opacity=".75"/>'
            f'<rect x="480" y="230" width="164" height="164" rx="24" fill="{a2}"/>'
            f'<path d="M532 360 V265 h40 a30 30 0 0 1 0 60 h-40" stroke="{hi}" stroke-width="20" fill="none" stroke-linejoin="round"/>'
            f'<rect x="420" y="470" width="260" height="10" rx="5" fill="{ink}" opacity=".3"/>')


def bus(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="425" y="270" width="265" height="170" rx="26" fill="{a1}"/><rect x="445" y="290" width="225" height="70" rx="10" fill="{hi}"/>'
            f'<path d="M520 290 V360 M595 290 V360" stroke="{a1}" stroke-width="6"/><rect x="425" y="385" width="265" height="14" fill="{ink}" opacity=".25"/>'
            f'<circle cx="480" cy="445" r="26" fill="{ink}"/><circle cx="635" cy="445" r="26" fill="{ink}"/><circle cx="480" cy="445" r="9" fill="{hi}"/><circle cx="635" cy="445" r="9" fill="{hi}"/>'
            f'<rect x="452" y="410" width="30" height="12" rx="6" fill="{hi}"/><rect x="635" y="410" width="30" height="12" rx="6" fill="{hi}"/>')


def roadsign(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="551" y="380" width="18" height="100" fill="{ink}" opacity=".75"/>'
            f'<path d="M560 230 L660 330 L560 430 L460 330 Z" fill="{a1}" stroke="{ink}" stroke-width="8" stroke-linejoin="round"/>'
            f'<path d="M540 380 V320 h40 l-20 -25 M580 320 l-20 25" stroke="{ink}" stroke-width="12" fill="none" stroke-linecap="round" stroke-linejoin="round"/>')


def plane(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M420 360 L690 250 L600 460 L560 390 Z" fill="{hi}"/><path d="M560 390 L690 250 L585 410 Z" fill="{a2}"/>'
            f'<path d="M560 390 L575 440 L600 460" fill="{a2}" opacity=".7"/>'
            f'<path d="M410 440 q40 -40 90 -30 t90 -10" stroke="{a1}" stroke-width="5" fill="none" stroke-dasharray="14 12" stroke-linecap="round"/>')


def house(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M560 240 L690 350 H430 Z" fill="{a1}"/><rect x="455" y="350" width="210" height="125" fill="{hi}"/>'
            f'<rect x="535" y="395" width="50" height="80" rx="4" fill="{a2}"/><rect x="475" y="375" width="40" height="40" rx="4" fill="{bg}"/>'
            f'<rect x="605" y="375" width="40" height="40" rx="4" fill="{bg}"/><rect x="620" y="262" width="26" height="55" fill="{ink}" opacity=".7"/>')


def gift(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="460" y="330" width="200" height="140" rx="8" fill="{a1}"/><rect x="445" y="300" width="230" height="45" rx="8" fill="{a1}"/>'
            f'<rect x="545" y="300" width="30" height="170" fill="{hi}"/>'
            f'<path d="M560 300 c-30 -60 -95 -40 -70 -5 Z M560 300 c30 -60 95 -40 70 -5 Z" fill="{a2}"/>'
            f'<path d="M560 420 c-22 -18 -45 -2 -30 18 l30 25 l30 -25 c15 -20 -8 -36 -30 -18 Z" fill="{hi}" transform="translate(-60 -10)"/>')


def briefcase(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="525" y="265" width="70" height="40" rx="12" fill="none" stroke="{ink}" stroke-width="12"/>'
            f'<rect x="440" y="295" width="240" height="170" rx="18" fill="{a1}"/><rect x="440" y="355" width="240" height="18" fill="{ink}" opacity=".25"/>'
            f'<rect x="545" y="345" width="30" height="38" rx="6" fill="{hi}"/>')


def heart(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M560 330 c-40 -70 -130 -40 -110 30 c15 45 110 100 110 100 c0 0 95 -55 110 -100 c20 -70 -70 -100 -110 -30 Z" fill="{a1}"/>'
            f'<path d="M420 430 q60 60 140 50 q80 10 140 -50 v40 q-60 40 -140 38 q-80 2 -140 -38 Z" fill="{hi}"/>'
            f'<circle cx="515" cy="330" r="14" fill="{hi}" opacity=".5"/>')


def leaf(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M450 460 C440 330 540 240 690 240 C690 380 600 470 450 460 Z" fill="{a2}"/>'
            f'<path d="M450 460 C520 400 590 330 660 270" stroke="{hi}" stroke-width="7" fill="none" stroke-linecap="round"/>'
            f'<path d="M520 405 l-10 -45 M565 365 l-5 -50 M610 320 l0 -40 M540 385 l45 5 M590 340 l45 0" stroke="{hi}" stroke-width="5" stroke-linecap="round" opacity=".8"/>')


def coins(c):
    bg, ink, a1, a2, hi = c
    stack = "".join(f'<rect x="460" y="{440 - i * 26}" width="120" height="28" rx="14" fill="{a1 if i % 2 == 0 else hi}"/>' for i in range(6))
    return (f'{stack}<circle cx="625" cy="330" r="55" fill="{a1}"/><circle cx="625" cy="330" r="38" fill="{hi}" opacity=".6"/>'
            f'<path d="M610 310 l15 40 l15 -40 M605 330 h40" stroke="{ink}" stroke-width="6" fill="none" stroke-linecap="round"/>')


def library(c):
    bg, ink, a1, a2, hi = c
    cols = "".join(f'<rect x="{468 + i * 50}" y="330" width="24" height="110" fill="{hi}"/>' for i in range(4))
    return (f'<path d="M560 240 L690 310 H430 Z" fill="{a1}"/><rect x="440" y="310" width="240" height="20" fill="{ink}" opacity=".7"/>'
            f'{cols}<rect x="430" y="440" width="260" height="20" fill="{ink}" opacity=".7"/><rect x="415" y="460" width="290" height="16" fill="{a1}"/>')


def recycle(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M475 300 h170 l-18 175 h-134 Z" fill="{a2}"/><rect x="460" y="275" width="200" height="30" rx="8" fill="{ink}" opacity=".85"/>'
            f'<rect x="535" y="255" width="50" height="22" rx="6" fill="{ink}" opacity=".85"/>'
            f'<path d="M560 340 l28 48 h-56 Z" fill="none" stroke="{hi}" stroke-width="9" stroke-linejoin="round"/>'
            f'<path d="M520 420 h80" stroke="{hi}" stroke-width="8" stroke-linecap="round"/>')


def bubbles(c):
    bg, ink, a1, a2, hi = c
    return (f'<rect x="425" y="240" width="190" height="120" rx="26" fill="{hi}"/><path d="M470 355 l-10 45 l45 -45 Z" fill="{hi}"/>'
            f'<rect x="510" y="330" width="180" height="110" rx="26" fill="{a1}"/><path d="M650 435 l10 40 l-45 -40 Z" fill="{a1}"/>'
            f'<circle cx="475" cy="300" r="10" fill="{ink}" opacity=".6"/><circle cx="520" cy="300" r="10" fill="{ink}" opacity=".6"/><circle cx="565" cy="300" r="10" fill="{ink}" opacity=".6"/>'
            f'<rect x="545" y="372" width="110" height="12" rx="6" fill="{hi}" opacity=".8"/><rect x="545" y="396" width="70" height="12" rx="6" fill="{hi}" opacity=".8"/>')


def megaphone(c):
    bg, ink, a1, a2, hi = c
    return (f'<path d="M470 320 L620 250 V450 L470 380 Z" fill="{a1}"/><rect x="430" y="315" width="50" height="70" rx="10" fill="{ink}"/>'
            f'<path d="M480 380 l15 70 h30 l-12 -60" fill="{ink}" opacity=".8"/><rect x="615" y="250" width="22" height="200" rx="10" fill="{hi}"/>'
            f'<path d="M660 300 q25 50 0 100 M680 280 q40 70 0 140" stroke="{a2}" stroke-width="7" fill="none" stroke-linecap="round"/>')


def calendar(c):
    bg, ink, a1, a2, hi = c
    cells = "".join(f'<rect x="{468 + (i % 4) * 46}" y="{340 + (i // 4) * 38}" width="34" height="26" rx="5" fill="{a2 if i == 6 else bg}" opacity="{1 if i == 6 else .55}"/>' for i in range(12))
    return (f'<rect x="450" y="270" width="210" height="200" rx="16" fill="{hi}"/><rect x="450" y="270" width="210" height="52" rx="16" fill="{a1}"/>'
            f'<rect x="450" y="300" width="210" height="22" fill="{a1}"/><rect x="490" y="250" width="14" height="40" rx="7" fill="{ink}"/><rect x="606" y="250" width="14" height="40" rx="7" fill="{ink}"/>{cells}')


# id, 분야, 영문 머리말, 문구 2줄, 그림, 색 조합 2종
KINDS = [
    ("edu-kids", "education", "어린이·가족", "FAMILY & KIDS", ("아이와 함께,", "배우는 시간."), kite, ("sky", "blush")),
    ("edu-digital", "education", "AI·디지털", "DIGITAL LIFE", ("새로운 기술,", "천천히 같이."), phone, ("navy", "sky")),
    ("edu-cooking", "education", "요리·베이킹", "KITCHEN CLASS", ("손으로 만드는", "맛있는 하루."), cake, ("mustard", "blush")),
    ("edu-craft", "education", "공예·미술", "ART & CRAFT", ("내 손으로", "완성하는 작품."), palette, ("sand", "plum")),
    ("edu-career", "education", "자격증·진로", "CAREER & SKILLS", ("다음 걸음을", "준비하는 배움."), cap, ("sage", "navy")),
    ("edu-life", "education", "평생학습", "LIFELONG LEARNING", ("배움에는", "끝이 없어요."), bulb, ("charcoal", "sand")),
    ("edu-nature", "education", "환경·농촌", "NATURE & FARM", ("자연에서", "배우는 하루."), sprout, ("forest", "sage")),
    ("edu-talk", "education", "강연·인문", "TALKS & IDEAS", ("이야기를", "함께 듣는 자리."), mic, ("plum", "coral")),
    ("edu-music", "education", "음악·운동", "MOVE & PLAY", ("몸과 소리로", "즐기는 배움."), guitar, ("coral", "mustard")),
    ("education", "education", "교육·배움", "LEARNING", ("동네에서", "배우는 시간."), pencil, ("sky", "sage")),
    ("cul-festival", "culture", "축제", "FESTIVAL", ("함께 모여", "즐기는 날."), bunting, ("plum", "mustard")),
    ("cul-sports", "culture", "체육·대회", "SPORTS DAY", ("땀 흘리며", "함께 뛰어요."), ball, ("forest", "navy")),
    ("cul-stage", "culture", "공연·음악", "ON STAGE", ("가까운 무대에서", "만나는 공연."), note, ("plum", "charcoal")),
    ("cul-exhibit", "culture", "전시", "EXHIBITION", ("천천히", "머무는 전시."), frame, ("sand", "sky")),
    ("cul-film", "culture", "영화", "CINEMA", ("함께 보는", "한 편의 영화."), clapper, ("mustard", "coral")),
    ("cul-books", "culture", "도서관·책", "LIBRARY", ("책장 사이", "작은 즐거움."), books, ("forest", "blush")),
    ("cul-hands", "culture", "체험·만들기", "HANDS-ON", ("직접 해 보는", "즐거운 체험."), scissors, ("sage", "mustard")),
    ("cul-ceremony", "culture", "기념식·행사", "CELEBRATION", ("함께 축하하는", "우리 동네 날."), rosette, ("navy", "blush")),
    ("cul-town", "culture", "마을·장터", "TOWN & MARKET", ("이웃과 함께,", "동네의 하루."), stall, ("mustard", "sand")),
    ("culture", "culture", "행사·문화", "CULTURE", ("가까운 곳의", "문화 소식."), ticket, ("coral", "plum")),
    ("ct-road", "construction_traffic", "도로·보도 공사", "ROAD WORKS", ("길과 보도의", "공사 소식."), cone, ("charcoal", "mustard")),
    ("ct-traffic", "construction_traffic", "교통 통제", "TRAFFIC NOTICE", ("오가는 길의", "교통 소식."), signal, ("sky", "sand")),
    ("ct-parking", "construction_traffic", "주정차", "PARKING", ("주차와 정차", "안내 소식."), parking, ("sand", "sky")),
    ("ct-transit", "construction_traffic", "버스·셔틀", "BUS & SHUTTLE", ("버스와 셔틀", "운행 소식."), bus, ("sage", "navy")),
    ("construction_traffic", "construction_traffic", "공사·교통", "STREETS", ("우리 동네", "길 소식."), roadsign, ("mustard", "charcoal")),
    ("sup-youth", "support", "청년", "FOR YOUTH", ("청년의 내일을", "응원해요."), plane, ("navy", "coral")),
    ("sup-housing", "support", "주거", "HOME", ("머물 곳을", "함께 살펴요."), house, ("blush", "sage")),
    ("sup-giving", "support", "기부·나눔", "GIVING", ("나누면", "더 따뜻해요."), gift, ("coral", "plum")),
    ("sup-work", "support", "일자리·창업", "WORK & START-UP", ("일과 도전을", "돕는 지원."), briefcase, ("sand", "navy")),
    ("sup-care", "support", "복지·생활비", "CARE & SUPPORT", ("필요한 도움을", "함께 챙겨요."), heart, ("blush", "forest")),
    ("sup-green", "support", "환경·차량", "GREEN LIFE", ("깨끗한 공기를", "위한 선택."), leaf, ("sage", "forest")),
    ("support", "support", "지원·혜택", "SUPPORT", ("챙겨 두면", "좋은 지원."), coins, ("mustard", "sage")),
    ("liv-library", "living", "도서관 운영", "LIBRARY NOTICE", ("도서관", "이용 안내."), library, ("forest", "sand")),
    ("liv-clean", "living", "쓰레기·환경", "CLEAN TOWN", ("깨끗한 동네,", "함께 지켜요."), recycle, ("sage", "sky")),
    ("liv-voice", "living", "주민 의견", "YOUR VOICE", ("주민 의견을", "묻는 소식."), bubbles, ("navy", "blush")),
    ("liv-recruit", "living", "모집·채용", "NOW RECRUITING", ("함께할 사람", "모집 소식."), megaphone, ("coral", "charcoal")),
    ("living", "living", "생활정보", "DAILY LIFE", ("알아 두면", "좋은 생활 소식."), calendar, ("sky", "mustard")),
]


def poster(kind, palette_name):
    kid, category, name, kicker, (line1, line2), draw, _ = kind
    c = PALETTES[palette_name]
    bg, ink = c[0], c[1]
    font = 'font-family="sans-serif"'
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="720" height="540" viewBox="0 0 720 540">'
        f'<rect width="720" height="540" fill="{bg}"/>'
        f'<text x="40" y="54" {font} font-size="17" letter-spacing="2" fill="{ink}" opacity=".75">{escape(kicker)}</text>'
        f'<text x="40" y="132" {font} font-size="54" font-weight="700" fill="{ink}">{escape(line1)}</text>'
        f'<text x="40" y="200" {font} font-size="54" font-weight="700" fill="{ink}">{escape(line2)}</text>'
        f'{draw(c)}'
        f'<text x="40" y="468" {font} font-size="18" font-weight="600" fill="{ink}">{escape(CATEGORY_NAMES[category] + " · " + name)}</text>'
        f'<text x="40" y="505" {font} font-size="12" fill="{ink}" opacity=".7">여기:it 분류 그림 · 공지 원본 이미지가 아니에요</text>'
        '</svg>\n'
    )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    expected = set()
    for kind in KINDS:
        for index, palette_name in enumerate(kind[6], start=1):
            path = OUT / f"{kind[0]}-{index}.svg"
            path.write_text(poster(kind, palette_name), encoding="utf-8")
            expected.add(path.name)
    # 규칙에서 빠진 옛 그림은 지운다(자산에 남지 않게).
    for stale in OUT.glob("*.svg"):
        if stale.name not in expected:
            stale.unlink()
    print(f"{len(expected)} posters in {OUT}")


if __name__ == "__main__":
    main()
