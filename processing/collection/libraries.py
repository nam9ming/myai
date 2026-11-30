import csv
from datetime import date
from .html_tokens import PinnedHTMLParser
from io import StringIO
import json
import re
from types import MappingProxyType
import unicodedata

from . import official_url
from .official_web import BOARDS, OFFICIAL_ORIGIN, board as board_info, board_detail_url, detail_url


_LOCATION_COLUMNS = ('시도명', '시군구명', '도서관명')
_FIELDS = {
    '소재지도로명주소': 'address',
    '휴관일': 'closed_days',
    '평일운영시작시각': 'weekday_open',
    '평일운영종료시각': 'weekday_close',
    '토요일운영시작시각': 'saturday_open',
    '토요일운영종료시각': 'saturday_close',
    '공휴일운영시작시각': 'holiday_open',
    '공휴일운영종료시각': 'holiday_close',
    '운영기관명': 'operator',
}
_VOID_TAGS = frozenset('area base br col embed hr img input link meta param source track wbr'.split())
_BLOCK_TAGS = frozenset('br div h1 h2 h3 h4 h5 h6 li p table tr'.split())
_HIDDEN_TAGS = frozenset(('script', 'style', 'template'))
_CELLS = {'td', 'th'}
_TABLE_SECTIONS = {'thead', 'tbody', 'tfoot'}
# HTML 명세에서 열린 p를 닫는 시작 태그(button 범위). li·dd·dt는 아래 선택적 닫힘에서 따로 다룬다.
_PARAGRAPH_BREAKS = frozenset('address article aside blockquote center details dialog dir div dl fieldset figcaption figure '
                              'footer form h1 h2 h3 h4 h5 h6 header hgroup hr listing main menu nav ol p plaintext pre search '
                              'section summary table ul xmp'.split())
# 새 줄에서 시작하는 블록 경계. 잘림 상자 안 이어 세기를 여기서 끊는다(잘림 상자 안에서는 display를 바꿀 수 없다).
_LINE_BOXES = _BLOCK_TAGS | _PARAGRAPH_BREAKS | {'li', 'dd', 'dt'}


def parse_library_csv(text: str) -> list[dict]:
    """전국도서관표준데이터에서 안성시의 운영 기준을 읽는다."""
    if not isinstance(text, str) or '\x00' in text:
        raise ValueError('도서관 CSV 형식이 올바르지 않습니다.')
    try:
        rows = csv.reader(StringIO(text.removeprefix('\ufeff'), newline=''), strict=True)
        header = [value.strip() for value in next(rows, [])]
        if not set(_LOCATION_COLUMNS).issubset(header) or '' in header or len(set(header)) != len(header):
            raise ValueError('도서관 CSV 머리글이 올바르지 않습니다.')
        items = []
        for number, values in enumerate((row for row in rows if row), start=1):
            if len(values) != len(header):
                raise ValueError('도서관 CSV 행의 열 개수가 올바르지 않습니다.')
            row = dict(zip(header, (value.strip() for value in values)))
            if (row['시도명'], row['시군구명']) != ('경기도', '안성시'):
                continue
            if not row['도서관명']:
                raise ValueError('안성시 도서관 이름이 비어 있습니다.')
            items.append({
                'source': 'library_portal',
                'external_id': None,
                'source_record': number,
                'title': row['도서관명'],
                'official_url': official_url(row.get('홈페이지주소', '')),
                'fields': {name: row[column] for column, name in _FIELDS.items() if row.get(column)},
            })
        return items
    except csv.Error:
        raise ValueError('도서관 CSV 형식이 올바르지 않습니다.') from None


_LIBRARY_VIEW = '/library/bbs/view.do?ptIdx=16&mId=0401010000'
_HIDDEN_ERROR = '{} 본문 영역에 화면 표시를 확정할 수 없는 숨김·미확인 표기가 있습니다.'
_MARKUP_ERROR = '{} 페이지에 브라우저와 해석이 갈리는 태그·주석·스크립트 표기가 있습니다.'
# 본문 영역은 아래 허용 목록만 받는다. 2026-11-27 실제 본문 128쪽에서 쓰인 태그·속성·스타일을 바탕으로,
# 화면에 그대로 보이는 일반 문서 요소만 더했다. 목록 밖 표기는 숨김 여부를 추정하지 않고 거부한다.
# 표의 thead·tfoot·caption은 적은 위치와 다르게 위아래로 옮겨 그려지고, details·summary는 summary를 앞으로 옮긴다.
# 줄바꿈을 막는 pre도 넘친 글자를 잘림 상자 밖으로 보낸다. 2026-11-30까지 저장한 실제 본문 676건에는 하나도 없어 받지 않는다.
_BODY_TAGS = frozenset('a abbr address article aside b big blockquote br center cite code col colgroup '
                       'dd del dfn div dl dt em figcaption figure font footer form h1 h2 h3 h4 h5 h6 header '
                       'hr i img input ins kbd label li main mark nav ol p q s samp script section small span '
                       'strike strong sub sup table tbody td th tr tt u ul var wbr'.split())
# 인라인 요소는 세로 padding·테두리와 배경이 앞 줄 글자를 덮을 수 있어 세로 여백을 작게만 받는다(실제 3px 이하).
_INLINE_TAGS = frozenset('a abbr b big cite code del dfn em font i ins kbd label mark q s samp small span strike '
                         'strong sub sup tt u var'.split())
# 표 구조 안에 바로 올 수 있는 자식. 그 밖의 태그·글자는 브라우저가 표 앞으로 옮겨(foster parenting) 순서가 바뀐다.
_TABLE_CHILDREN = {'table': {'colgroup', 'col', 'tbody', 'tr'}, 'tbody': {'tr'}, 'tr': {'td', 'th'}, 'colgroup': {'col'}}
# 기호 글꼴은 숫자·영문을 다른 모양으로 보여 준다.
_SYMBOL_FONTS = frozenset(('webdings', 'wingdings', 'wingdings 2', 'wingdings 3', 'symbol', 'marlett', 'zapf dingbats',
                           'zapfdingbats', 'ms reference specialty', 'mt extra', 'bookshelf symbol 7',
                           'bodoni ornaments', 'hoefler text ornaments'))
# 오른쪽에서 왼쪽으로 쓰는 글자와 방향 제어·표시 문자는 주변 숫자·낱말의 화면 순서를 뒤집는다(실제 본문 0건). bdi도 받지 않는다.
# AN(아랍-인도 숫자)도 숫자 묶음의 화면 순서를 뒤집는다.
_BIDI_CLASSES = frozenset(('R', 'AL', 'AN', 'RLE', 'LRE', 'RLO', 'LRO', 'PDF', 'RLI', 'LRI', 'FSI', 'PDI'))
_BIDI_MARKS = frozenset('\u200e\u200f\u061c')
# 미배정 문자도 이 범위에서는 브라우저가 오른쪽에서 왼쪽으로 본다(DerivedBidiClass 기본값). 파이썬 버전과 무관하게 막는다.
_RTL_RANGES = ((0x0590, 0x08FF), (0xFB1D, 0xFDFF), (0xFE70, 0xFEFE), (0x10800, 0x10FFF), (0x1E800, 0x1EFFF))  # U+FEFF(BOM)는 BN
_BODY_ATTRS = frozenset('abbr action align alt bgcolor border cellpadding cellspacing cite class color colspan datetime '
                        'contenteditable dir face headers height href id lang method name onclick onerror open rel reversed rowspan '
                        'scope size span src start style summary target title type valign value width'.split())
# 저절로 실행되는 onerror는 img의 이 값 하나만 받는다. 2026-11-29까지 저장한 게시판 페이지의 onerror 17건
# (문화도시 안성 경로 8쪽)이 모두 img의 이 값이었다. 공백·대소문자가 다른 값과 다른 태그의 onerror는 거부한다.
_IMG_ONERROR = "this.src='/common/img/error/error_img.png'"
# 크기·여백 속성은 숫자만 받는다(0이나 큰 값은 그림·글자를 감추거나 밀어낸다). 실제 그림 크기는 500 이상이었다.
_IMG_SIZE_ATTR = re.compile(r'[1-9]\d{1,3}|(?:[1-9]\d|100)%')
_SIZE_ATTR = re.compile(r'[1-9]\d{1,2}|(?:[1-9]\d|100)%')
_SPACING_ATTR = re.compile(r'\d{1,2}')
# 본문 안 script는 실제 본문에 있던 첨부 파일용 외부 스크립트만 받는다. 실행 결과는 해석하지 않는다.
_BODY_SCRIPT = re.compile(r'(?:/edu)?/(?:dwr/(?:interface/EgovFileMngDwr|engine|util)|common/js/common/EgovFileUtils)\.js')

_NUMBER = r'(?:\d+(?:\.\d+)?|\.\d+)'
_DIMENSION = re.compile(rf'(-?)({_NUMBER})(px|pt|em|rem|%)?')
_HEX_COLOR = re.compile(r'#(?:[0-9a-f]{3}|[0-9a-f]{6})')
_COLOR_WORD = re.compile(r'[a-z]+')
_RGB = re.compile(r'rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*(?:,\s*(?:\d*\.\d+|\d+)\s*)?\)')
_KEYWORD = re.compile(r'[a-z][a-z-]*')
_BORDER_STYLES = frozenset('none solid dashed dotted double groove ridge inset outset'.split())
_DISPLAY_VALUES = frozenset('inline inline-block block flex inline-flex list-item table table-row table-cell'.split())
_FONT_SIZE_WORDS = frozenset('medium large x-large xx-large larger inherit'.split())
_FONT_WEIGHTS = frozenset(['normal', 'bold', 'bolder', 'lighter', 'inherit'] + [str(n) for n in range(100, 1000, 100)])
# 단위별 하한(이상)과 허용 음수 크기(미만). 단위 없는 값은 '' 키로 다룬다.
_NON_NEGATIVE = {'': 0}
_SPACING = {'px': 1.5, 'pt': 1.5}  # 실제 음수는 -1px·-1.4pt까지(공사 안내 등 HWP 제목)
_WORD_SPACING = {'px': 1, 'pt': 1}
_SPACING_MAXIMUM = {'px': 20, 'pt': 20, 'em': 1, 'rem': 1}
_INDENT = {'px': 100, 'pt': 100, 'em': 5, 'rem': 5}
_SIZE_MINIMUM = {'px': 10, 'pt': 10, 'em': 1, 'rem': 1, '%': 10}
# 줄 높이가 글자보다 작으면 줄이 겹쳐 뒤 줄 배경이 앞 줄을 덮는다. 실제 최솟값은 1.3·21px 수준이다.
_LINE_HEIGHT_MINIMUM = {'': 1, 'px': 12, 'pt': 9, 'em': 1, 'rem': 1, '%': 100}
# 1보다 작은 상대 크기는 겹쳐 쓰면 글자가 0에 가까워진다(상대 단위는 실제 0건). 절대 크기는 빈 줄 문단(5pt `&nbsp;`)이
# 있어 선언에서는 4px부터 받고, 실제로 그려지는 글자의 크기는 파서가 10px 이상인지 본다(_TEXT_FONT_MINIMUM).
_FONT_SIZE_MINIMUM = {'px': 4, 'pt': 4, 'em': 1, 'rem': 1, '%': 100}
# 큰 양수 이동·여백으로 글자를 화면 밖으로 밀어내는 경우도 받지 않는다.
_MAXIMUM = {'': 10, 'px': 1000, 'pt': 1000, 'em': 50, 'rem': 50, '%': 101}


def _dimensions(value: str, minimum: dict, negative: dict | None = None, keywords=(), count=4,
                maximum: dict = _MAXIMUM) -> bool:
    """공백으로 나뉜 길이 값을 확인한다.

    양수(와 0)는 `minimum`의 단위별 하한 이상·`maximum` 미만, 음수는 `negative`의 단위별 크기 미만만 받는다.
    단위 없는 0은 0px로 본다. 단위 없는 그 밖의 수는 `minimum`에 '' 키가 있을 때만 받는다.
    """
    tokens = value.split()
    if not 1 <= len(tokens) <= count:
        return False
    for token in tokens:
        if token in keywords:
            continue
        match = _DIMENSION.fullmatch(token)
        if not match:
            return False
        sign, number, unit = match.groups()
        number, unit = float(number), unit or ''
        if unit == '' and '' not in minimum:
            if number:
                return False
            unit = 'px'
        if number >= maximum.get(unit, 0):
            return False
        if sign and number:
            if number >= (negative or {}).get(unit, 0):
                return False
        elif unit not in minimum or number < minimum[unit]:
            return False
    return True


def _color(value: str, transparent=False) -> bool:
    """글자색은 3·6자리 16진수와 색 이름만 받는다. `transparent`가 참이면(배경·테두리) 투명과 rgb()/rgba()도 받는다."""
    if value in ('transparent', 'currentcolor'):
        return transparent
    if transparent and _RGB.fullmatch(value):
        return True
    return bool(_HEX_COLOR.fullmatch(value) or _COLOR_WORD.fullmatch(value))


def _keyword(value: str) -> bool:
    return bool(_KEYWORD.fullmatch(value))


_BOX = {'px': 0, 'pt': 0, 'em': 0, 'rem': 0, '%': 0}
_PADDING_MAXIMUM = {'px': 100, 'pt': 75, 'em': 6, 'rem': 6, '%': 10}
_BORDER_MAXIMUM = {'px': 10, 'pt': 8}  # 실제 최댓값 5px
_STYLE_RULES = {
    # 큰 padding은 글자를 잘림 상자 밖으로 민다. 실제 최댓값은 66px이다.
    **dict.fromkeys(('padding', 'padding-top', 'padding-right', 'padding-bottom', 'padding-left', 'border-radius'),
                    lambda v: _dimensions(v, _BOX, maximum=_PADDING_MAXIMUM)),
    # 음수 여백은 받지 않는다. 뒤 상자를 앞 글자 위로 옮겨, flex 항목·inline-block처럼 통째로 그려지는 상자의 배경이나
    # 그림이 앞 글자를 덮을 수 있다. 2026-11-30까지 저장한 실제 본문 1,075건에 음수 여백은 없었다.
    **dict.fromkeys(('margin', 'margin-top', 'margin-right', 'margin-bottom', 'margin-left'),
                    lambda v: _dimensions(v, _BOX, keywords=('auto',))),
    # 논리 여백은 값 2개까지만 유효하다. 3·4개면 브라우저가 선언을 버리는데 내어쓰기 여유로 세면 안 된다.
    **dict.fromkeys(('margin-inline', 'margin-block'), lambda v: _dimensions(v, _BOX, keywords=('auto',), count=2)),
    # 간격은 실제 값(글자 -1.4pt~0, 낱말 0px) 가까이만 받는다. 큰 음수는 글자를 한 자리에 겹친다.
    'letter-spacing': lambda v: v == 'normal' or _dimensions(v, _BOX, _SPACING, count=1, maximum=_SPACING_MAXIMUM),
    'word-spacing': lambda v: v == 'normal' or _dimensions(v, _BOX, _WORD_SPACING, count=1, maximum=_SPACING_MAXIMUM),
    # 음수 들여쓰기는 px·pt만 받고, 같은 요소의 왼쪽 여백만큼일 때(내어쓰기)만 받는다(_unsafe_body_tag).
    'text-indent': lambda v: _dimensions(v, _BOX, {'px': 60, 'pt': 45}, count=1, maximum=_INDENT),
    # 고정 높이·폭은 넘친 글자를 잘라 내거나(`overflow: hidden`) 끝 정렬과 함께 앞 글자 위로 넘치게 한다. 실제 본문에는
    # `max-width` 720~800px만 있어 그 범위 근처(500px 이상)만 받는다.
    'max-width': lambda v: v == 'none' or _dimensions(v, {'px': 500}, count=1),
    'line-height': lambda v: v in ('normal', 'inherit') or _dimensions(v, _LINE_HEIGHT_MINIMUM, count=1,
                                                          maximum={**_MAXIMUM, '%': 1000}),
    'font-size': lambda v: v in _FONT_SIZE_WORDS or _dimensions(v, _FONT_SIZE_MINIMUM, count=1),
    'font-weight': lambda v: v in _FONT_WEIGHTS,
    'color': _color,
    'background-color': lambda v: _color(v, transparent=True),
    **dict.fromkeys(('border', 'border-top', 'border-right', 'border-bottom', 'border-left'),
                    lambda v: 1 <= len(v.split()) <= 3 and all(
                        t in _BORDER_STYLES or _color(t, transparent=True)
                        or _dimensions(t, _BOX, count=1, maximum=_BORDER_MAXIMUM)
                        for t in v.split())),
    'display': lambda v: v in _DISPLAY_VALUES,
    # 1보다 작은 불투명도는 겹쳐 쓰면 사라지고, 쌓임 맥락을 만들어 앞 요소 위에 그려진다. 실제 값 0.95만 더 받는다.
    'opacity': lambda v: v in ('1', '0.95'),
    'overflow': lambda v: v in ('visible', 'auto', 'hidden'),
    '-webkit-text-stroke-width': lambda v: _dimensions(v, {'px': 0}, count=1, maximum={'px': 1}),
    **dict.fromkeys(('orphans', 'widows'), lambda v: v.isascii() and v.isdigit()),
    # 2026-11-29 축제포털 실제 본문(200997·201208, 채팅 화면에서 붙인 서식)에 있던 값만 받는다. 줄바꿈 위치만 바꾼다.
    'overflow-wrap': lambda v: v == 'break-word',
    'text-wrap': lambda v: v == 'pretty',
    'white-space-collapse': lambda v: v == 'collapse',
    # 축제포털 실제 본문(2026-11-29)의 값이다. 모바일 글자 자동 확대만 끈다. `position`은 받지 않는다:
    # `relative` 요소는 일반 요소보다 나중에 그려져 음수 여백·배경색과 함께 앞 글자를 덮을 수 있다.
    'text-size-adjust': lambda v: v == 'none',
    # 줄바꿈 금지는 넘친 글자를 잘림 상자 밖으로 보낸다. 실제 값은 normal뿐이다.
    'white-space': lambda v: v == 'normal',
    # float는 그림에만 받는다(_unsafe_body_tag). 실제 값은 img의 left 1건뿐이다.
    'float': lambda v: v in ('none', 'left', 'right'),
    # 2026-11-30 시청·도서관 실제 본문의 값이다. 밑줄·인쇄 색상·세로 쌓기·간격만 바꾼다. 음수 여백·고정 높이·끝 정렬을
    # 받지 않으므로 세로로 쌓은 상자가 서로 겹치지 않는다. 순서를 바꾸는 `column-reverse`·`order`와 다른 값은 거부한다.
    'text-decoration': lambda v: v == 'underline',
    'print-color-adjust': lambda v: v == 'exact',
    'flex-direction': lambda v: v == 'column',
    'gap': lambda v: v == '10px',
    # 글꼴 이름은 함수·이스케이프 없이 글자만 받는다.
    'font-family': lambda v: bool(re.fullmatch(r'[\w\s\'",.-]+', v)) and not _symbol_font(v),
    # 아래 속성은 값이 낱말 하나일 때만 받는다. 낱말 값으로는 글자를 감추지 못한다.
    **dict.fromkeys(('text-align', 'vertical-align', 'font-style', 'font-variant-ligatures', 'font-variant-caps',
                     'font-variant-numeric', 'font-variant-east-asian', 'font-variant-alternates',
                     'font-variant-position', 'font-variant-emoji', 'font-feature-settings', 'font-kerning',
                     'font-optical-sizing', 'font-variation-settings', 'font-language-override', 'font-size-adjust',
                     'font-stretch', 'text-transform', 'word-break', '-ms-word-break',
                     'box-sizing', 'cursor', 'text-autospace',
                     'text-decoration-color', 'text-decoration-style', 'text-decoration-thickness'), _keyword),
}


def _style_allowed(style: str) -> bool:
    """인라인 스타일을 선언 단위로 읽어 허용 속성·값 형태만 받는다.

    shortcut: 글자색과 배경색이 같은 것처럼 색으로 감추는 조합은 해석하지 않는다. 겹치기·잘라 내기·순서 바꾸기에 쓰이는
    음수 여백·고정 높이·폭·끝 정렬·글자 방향은 받지 않는다. 실제 본문에 새 조합이 나오면 이 목록을 다시 본다.
    """
    if '/*' in style or '\\' in style:
        return False
    seen = set()
    for declaration in style.split(';'):
        if not declaration.strip():
            continue
        name, colon, value = declaration.partition(':')
        name = name.strip().lower()
        value = value.strip().lower()
        head, bang, tail = value.rpartition('!')
        if bang and tail.strip() == 'important':  # 정규식 `\s*!`는 긴 공백에서 제곱 시간이 걸린다.
            value = head.rstrip()
        if not colon or not value or '!' in value or name in seen:
            return False
        seen.add(name)
        if name.startswith('mso-'):
            # Word가 남기는 mso-* 속성은 브라우저가 해석하지 않는다.
            if '(' in value:
                return False
            continue
        rule = _STYLE_RULES.get(name)
        if rule is None or not rule(value):
            return False
    return True


def _declarations(style: str) -> dict[str, str]:
    """허용 검사를 통과한 인라인 스타일을 {속성: 값}으로 읽는다(`!important`는 뗀다)."""
    found = {}
    for declaration in style.split(';'):
        name, _, value = declaration.partition(':')
        value = value.strip().lower()
        head, bang, tail = value.rpartition('!')
        found[name.strip().lower()] = head.rstrip() if bang and tail.strip() == 'important' else value
    return found


def _length(value: str) -> tuple[float, str] | None:
    match = _DIMENSION.fullmatch(value)
    if not match:
        return None
    sign, number, unit = match.groups()
    return (-1 if sign else 1) * float(number), unit or 'px'


def _vertical_padding(style: dict) -> list[str]:
    tokens = style.get('padding', '').split()
    vertical = [tokens[0], tokens[2] if len(tokens) > 2 else tokens[0]] if tokens else []
    return vertical + [style[name] for name in ('padding-top', 'padding-bottom') if name in style]


# 줄 높이는 상속되므로 요소마다 실제 글자 크기와 줄 높이를 이어서 계산한다. 페이지 CSS는 알 수 없어 16px·normal에서 시작한다.
_FONT_WORDS_PX = {'medium': 16, 'large': 18, 'x-large': 24, 'xx-large': 32}
_TAG_FONT_SCALE = {'h1': 2, 'h2': 1.5, 'h3': 1.17, 'h5': 0.83, 'h6': 0.67, 'big': 1.2, 'small': 1 / 1.2, 'sub': 1 / 1.2,
                   'sup': 1 / 1.2}  # small·sub·sup는 브라우저의 smaller(1/1.2)다.
_FONT_SIZE_ATTR_PX = {'1': 10, '2': 13, '3': 16, '4': 18, '5': 24, '6': 32, '7': 48}
# 줄 높이가 글자 크기의 이 비율보다 작으면 줄이 많이 겹쳐 뒤 줄 배경이 앞 줄을 덮는다. 실제 본문 735건의 최솟값은
# 0.65(시청 202708: 130% 줄 높이 문단 안 24pt 제목)이고 그다음은 1.2 이상이다.
_LINE_OVERLAP = 0.6
# 쓸 수 있는 폭. 본문 영역을 보수적으로 500px로 보고(shortcut: 페이지 CSS·좁은 화면은 모른다) 모든 요소에서 좌우
# margin·padding·테두리를 빼고 max-width로 줄인다. inline-block·float는 내용만큼 넓어지되 이 폭까지라 같은 값을 쓰고,
# 다른 칸과 폭을 나누는 표 칸 아래나 px·pt 밖의 값은 폭을 모른다(None). 잘림 상자는 폭을 아는 곳에만 받고, 줄을 바꿀 자리
# 없이 이어지는 글자열(영문·숫자·기호)은 글자마다 1em에 양수 자간을 더한 폭이 쓸 수 있는 폭을 넘으면 잘린다.
_CLIP_BASE = 500
# 브라우저 기본 좌우 들여쓰기(px). 인라인 스타일로 바꿔도 그대로 빼 폭을 좁게(안전한 쪽으로) 잡는다.
_UA_INDENT = {'blockquote': 80, 'figure': 80, 'ul': 40, 'ol': 40, 'menu': 40, 'dir': 40, 'dd': 40}
_CLIP_MINIMUM = 50
_CLIP_INLINE_EXTENT = 40  # 잘림 상자 안 인라인 요소의 좌우 margin·padding·테두리 합 상한(px)
_ROOT_STATE = {'font': 16, 'line': ('factor', 1.2), 'in_flex': False, 'clip': False, 'indent': False, 'keep_all': False,
               'spacing': 0.0, 'avail': float(_CLIP_BASE), 'in_cell': False, 'opacity': 1.0, 'first_indent': 0.0,
               'line_box': True, 'word_spacing': 0.0}
_OPACITY_MINIMUM = 0.8  # 조상까지 곱한 실제 불투명도 하한(0.95는 네 겹까지)
# 줄을 바꿀 수 있는 자리. 공백과, word-break: normal에서 글자 사이에 줄을 바꾸는 한글·한자·가나다(keep-all은 잘림 상자에서 거부).
_CLIP_BREAKS = '[ \t\n\r\f\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff]'
_TEXT_FONT_MINIMUM = 10  # px. 글자가 있는 곳의 실제 크기 하한(실제 최솟값 10pt≈13.3px)


def _metrics(tag: str, attrs: dict, style: dict, parent: tuple[float, tuple[str, float]]) -> tuple:
    """(글자 크기 px, 줄 높이). 줄 높이는 ('factor', 배수) 또는 ('abs', px)로 둔다."""
    font, line = parent
    font *= _TAG_FONT_SCALE.get(tag, 1)
    if tag == 'font' and 'size' in attrs:
        # 브라우저처럼 읽는다: 앞뒤 공백을 떼고, 부호가 있으면 3에서 더하거나 빼며, 1~7로 자른다.
        match = re.match(r'[\t\n\f\r ]*([+-]?)([0-9]+)', attrs['size'] or '')
        if match:
            digits = match[2].lstrip('0') or '0'  # 앞자리 0을 떼야 `0007`이 7이 된다. 긴 수는 크게 본다.
            number = 999 if len(digits) > 3 else int(digits)
            level = 3 + number if match[1] == '+' else 3 - number if match[1] == '-' else number
            font = _FONT_SIZE_ATTR_PX[str(min(max(level, 1), 7))]
    value = style.get('font-size')
    if value == 'inherit':
        font = parent[0]  # 제목·<font size> 기본 크기보다 inherit가 앞선다.
    elif value in _FONT_WORDS_PX:
        font = _FONT_WORDS_PX[value]
    elif value == 'larger':
        font = parent[0] * 1.2
    elif value:
        match = _DIMENSION.fullmatch(value)
        if match:
            number, unit = float(match[2]), match[3] or 'px'
            font = {'px': number, 'pt': number * 4 / 3, 'em': number * parent[0], 'rem': number * 16,
                    '%': number / 100 * parent[0]}[unit]
    value = style.get('line-height')
    if value == 'normal':
        line = ('factor', 1.2)
    elif value and value != 'inherit':
        match = _DIMENSION.fullmatch(value)
        if match:
            number, unit = float(match[2]), match[3]
            line = ('factor', number) if not unit else ('abs', {
                'px': number, 'pt': number * 4 / 3, 'em': number * font, 'rem': number * 16, '%': number / 100 * font}[unit])
    return font, line


def _lines_overlap(metrics: tuple) -> bool:
    font, (kind, value) = metrics
    return (value * font if kind == 'factor' else value) < _LINE_OVERLAP * font


def _symbol_font(value: str) -> bool:
    """글꼴 목록(인라인 font-family·<font face>)에 기호 글꼴이 있는지 본다. 따옴표를 떼고 공백을 하나로 모은다."""
    return any(' '.join(name.strip().strip('\'"').split()).lower() in _SYMBOL_FONTS for name in value.split(','))


def _border_width(value: str) -> float | None:
    """테두리 단축 값의 굵기(px). 길이·키워드(thin 1, medium 3, thick 5)가 없고 선 모양이 있으면 기본 medium이다."""
    tokens = value.split()
    for token in tokens:
        if token in ('thin', 'medium', 'thick'):
            return {'thin': 1.0, 'medium': 3.0, 'thick': 5.0}[token]
        if _DIMENSION.fullmatch(token):
            length = _length(token)
            if length is None or length[1] not in ('px', 'pt'):
                return None if length is None or length[0] else 0.0
            return abs(length[0]) * (4 / 3 if length[1] == 'pt' else 1)
    return 3.0 if any(token in _BORDER_STYLES and token not in ('none', 'hidden') for token in tokens) else 0.0


def _horizontal_extent(style: dict) -> float | None:
    """좌우 margin·padding·테두리 폭의 합(px). 단축·개별·-inline을 모두 더해 크게 잡는다. px·pt 밖의 0 아닌 값이면 None."""
    total = 0.0
    values = []
    for name in ('margin', 'padding'):
        tokens = style.get(name, '').split()
        if tokens:
            values += [tokens[{1: 0, 2: 1, 3: 1, 4: 1}[len(tokens)]], tokens[{1: 0, 2: 1, 3: 1, 4: 3}[len(tokens)]]]
        values += [style[f'{name}-{side}'] for side in ('left', 'right') if f'{name}-{side}' in style]
        inline = style.get(f'{name}-inline', '').split()
        values += inline * 2 if len(inline) == 1 else inline  # 값이 하나면 양쪽에 같은 값이 적용된다.
    for name in ('border', 'border-left', 'border-right'):
        if name in style:
            width = _border_width(style[name])
            if width is None:
                return None
            total += width * (2 if name == 'border' else 1)
    for value in values:
        if value == 'auto':
            continue
        length = _length(value)
        if length is None:
            return None
        number, unit = length
        if unit not in ('px', 'pt'):
            if number:
                return None
            continue
        total += abs(number) * (4 / 3 if unit == 'pt' else 1)
    return total


def _left_edge(style: dict, name: str) -> str:
    """왼쪽 margin·padding 값. 개별(`-left`)·단축·`-inline` 중 하나만 있다고 보고(둘 이상이면 앞에서 거부) 읽는다."""
    if f'{name}-left' in style:
        return style[f'{name}-left']
    if f'{name}-inline' in style:
        return style[f'{name}-inline'].split()[0]  # 왼쪽에서 오른쪽으로 쓰는 글에서 시작 쪽이 왼쪽이다.
    tokens = style.get(name, '').split()
    return tokens[{1: 0, 2: 1, 3: 1, 4: 3}[len(tokens)]] if tokens else '0px'


def _layout_unsafe(tag: str, attrs: dict) -> bool:
    """값 하나하나는 허용 범위여도 요소 종류와 함께 보면 글자를 덮거나 옮기는 경우를 거부한다."""
    style = _declarations(attrs.get('style') or '')
    if style.get('float', 'none') != 'none' and tag != 'img':
        return True
    if tag in _INLINE_TAGS or style.get('display') == 'inline':
        for value in _vertical_padding(style):
            length = _length(value)
            if length is None or length[0] > {'px': 5, 'pt': 4}.get(length[1], 0):
                return True
        for name in ('border', 'border-top', 'border-bottom'):
            if name in style:
                width = _border_width(style[name])
                if width is None or width > 1:
                    return True
    indent = _length(style.get('text-indent', '0px'))
    if indent is not None and indent[0] < 0:
        # 내어쓰기: 같은 요소의 왼쪽 margin·padding이 들여쓰기보다 작으면 첫 줄이 상자 밖으로 나간다. 왼쪽 가장자리를
        # 둘 이상의 속성이 정하면 뒤 선언이 앞을 덮는 순서를 추정하지 않고 거부한다.
        for edge in (('margin', 'margin-left', 'margin-inline'), ('padding', 'padding-left', 'padding-inline')):
            if sum(name in style for name in edge) > 1:
                return True
        clips = style.get('overflow', 'visible') != 'visible'  # margin은 잘림 상자 밖이라 여유가 아니다.
        room = [_length(_left_edge(style, name)) for name in (('padding',) if clips else ('margin', 'padding'))]
        if sum(length[0] for length in room if length and length[1] == indent[1]) < -indent[0]:
            return True
    if 'face' in attrs and _symbol_font(attrs['face'] or ''):
        return True
    align = (attrs.get('align') or '').lower()
    if 'align' in attrs and (tag in ('table', 'img') or align not in ('left', 'center', 'justify')):
        return True
    return False


def _unsafe_body_tag(tag: str, attrs: dict, names: list[str]) -> bool:
    """본문 영역의 태그·속성·스타일이 허용 목록 밖이면 숨김 범위를 추정하지 않고 거부한다.

    속성이 중복되면 이 파서는 마지막 값을, 브라우저는 첫 값을 쓰므로 중복 자체를 거부한다.
    src·href 중복은 매체 파서가 주소를 확정하지 않는 검토 후보로 따로 처리한다.
    """
    others = [name for name in names if name not in ('src', 'href')]
    size = _IMG_SIZE_ATTR if tag == 'img' else _SIZE_ATTR  # 그림만 실제 크기(500~1920)를 받고, 다른 태그는 999까지다.
    return (tag not in _BODY_TAGS or len(set(others)) != len(others)
            or any(name in attrs and not size.fullmatch(attrs[name] or '') for name in ('width', 'height'))
            or any(name in attrs and not _SPACING_ATTR.fullmatch(attrs[name] or '')
                   for name in ('cellpadding', 'cellspacing', 'border'))
            or any(name not in _BODY_ATTRS and not name.startswith('data-') for name in names)
            or (tag == 'details' and 'open' not in attrs)
            # 같은 name의 details는 하나만 열린다. 실제 본문의 name은 form·input에만 있었다.
            or ('name' in attrs and tag not in ('a', 'form', 'input'))
            or ('onerror' in attrs and (tag != 'img' or attrs['onerror'] != _IMG_ONERROR))
            # 글자 방향을 바꾸면(`dir=rtl`, `bdo`) 화면 순서가 추출 순서와 반대가 된다. 실제 본문에는 `ltr`만 있었다.
            or ('dir' in attrs and (attrs['dir'] or '').lower() != 'ltr')
            # 편집 가능 표시는 화면 표시를 바꾸지 않는다. 실제 값 `true`만 받는다.
            or ('contenteditable' in attrs and attrs['contenteditable'] != 'true')
            or (tag == 'script' and (names != ['src'] or not _BODY_SCRIPT.fullmatch(attrs['src'] or '')))
            or (tag == 'input' and (attrs.get('type') or '').lower() != 'hidden')
            or not _style_allowed(attrs.get('style') or '')
            or _layout_unsafe(tag, attrs))


class _NoticeParser(PinnedHTMLParser):
    """`view_action`은 본문 영역 밖 `form#viewForm`의 게시판 주소다. 다른 게시판의 HTML을 같은 구조라는 이유로 받지 않는다.

    문서는 한 번에 넣는다. 태그·주석·원문 텍스트 요소의 경계는 Python 패치 버전과 무관하게 브라우저(HTML5) 규칙으로
    고정하고, 이 파서가 브라우저와 다르게 읽을 수 있는 표기는 문서 어디서든 거부한다.
    """

    def __init__(self, label='도서관 공지', view_action=_LIBRARY_VIEW, require_view=False, title_class=None,
                 context_path=''):
        super().__init__()
        self.label = label
        self.title_class = title_class
        self.context_path = context_path
        self.title_format_changed = False
        # 본문 영역 밖 최상위 <script>의 내용. 페이지 설정(contextPath)은 여기서만 읽는다.
        self.scripts = []
        self.script = None
        self.view_action = view_action
        self.require_view = require_view
        self.view_actions = []
        self.tags = []
        # (깊이, 상태) 목록. 상태는 글자 크기·줄 높이(줄 겹침), flex 안 여부(overflow 상자가 폭 0으로 줄어듦), 잘림 상자 안
        # 여부(넘친 글자가 잘림), 상속된 음수 들여쓰기 여부다. 상속되는 값을 요소마다 이어서 계산한다.
        self.layout = []
        self.clip_width = 0.0  # 잘림 상자 안에서 아직 끊기지 않은 끝 글자열의 예상 폭(px)
        self.found_board = False
        self.notice_ids = set()
        self.parts = {}
        self.section = None
        self.section_depth = 0
        self.hidden_depth = 0
        self.attachment_open = False
        self.review_flags = set()

    def markup_error(self):
        return ValueError(_MARKUP_ERROR.format(self.label))

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        names = [name for name, _ in attrs]
        view_form = tag == 'form' and ('id', 'viewForm') in attrs
        attrs = dict(attrs)
        classes = (attrs.get('class') or '').split()
        if not self.tags:
            if tag == 'script' and not self.hidden_depth:
                self.script = []
            if tag in _HIDDEN_TAGS:
                self.hidden_depth += 1
            if self.hidden_depth:
                return
            if view_form:
                if names.count('id') != 1 or names.count('action') != 1:
                    raise ValueError(self.label + ' 상세 폼의 HTML 속성이 중복되었습니다.')
                self.view_actions.append(attrs.get('action'))
            if tag == 'input' and attrs.get('name') == 'bIdx':
                self.notice_ids.add(attrs.get('value'))
            if tag == 'div' and 'bod_view' in classes:
                if self.found_board:
                    raise ValueError(self.label + ' 본문 영역이 중복되었습니다.')
                if _unsafe_body_tag(tag, attrs, names):
                    raise ValueError(_HIDDEN_ERROR.format(self.label))
                self.found_board = True
                self.tags.append(tag)
            return

        if not self.hidden_depth and _unsafe_body_tag(tag, attrs, names):
            raise ValueError(_HIDDEN_ERROR.format(self.label))
        if self.section == 'description' and not self.hidden_depth:
            optional = {
                'li': {'li'},
                'dt': {'dt', 'dd'},
                'dd': {'dt', 'dd'},
                'td': _CELLS,
                'th': _CELLS,
                'tr': _CELLS | {'tr'},
            }.get(tag, set())
            if tag in _TABLE_SECTIONS:
                optional = _CELLS | _TABLE_SECTIONS | {'tr'}
            if tag in _PARAGRAPH_BREAKS or optional:
                self.close_optional(optional | {'p'})
            # 브라우저는 사이에 열린 인라인을 건너뛰어 p·li를 닫거나 a 안의 a·제목 안의 제목을 닫는다. 이 파서의 스택은 그대로라
            # 글자 크기·줄 높이·들여쓰기 상속이 달라지므로 그런 꼴은 거부한다(저장 원본 0건).
            headings = {'h1', 'h2', 'h3', 'h4', 'h5', 'h6'}
            if ((tag in _PARAGRAPH_BREAKS | {'li', 'dd', 'dt'} and 'p' in self.tags[self.section_depth:])
                    or (tag == 'li' and self.tags[-1] not in ('ul', 'ol', 'menu'))
                    or (tag in ('dt', 'dd') and self.tags[-1] != 'dl')
                    or (tag == 'a' and 'a' in self.tags[self.section_depth:])
                    or (tag == 'form' and 'form' in self.tags)  # 브라우저는 안쪽 form 시작 태그를 무시한다.
                    or (tag in headings and self.tags[-1] in headings)):
                raise ValueError(_HIDDEN_ERROR.format(self.label))

        if not self.hidden_depth:
            if len(self.tags) == 1 and tag == 'dl' and 'view_file' in classes:
                self.attachment_open = True
            elif self.attachment_open and tag == 'a' and (attrs.get('href') or attrs.get('onclick')):
                self.review_flags.add('attachment')
        if self.section is None and not self.hidden_depth:
            section = None
            if len(self.tags) == 1 and tag == 'h4':
                if self.title_class:
                    # 게시판 대조 오류가 먼저 보이도록 파싱이 끝난 뒤에 알린다.
                    self.title_format_changed = True
                else:
                    section = 'title'
            elif self.title_class and len(self.tags) == 1 and tag == 'div' and self.title_class in classes:
                section = 'title'
            elif len(self.tags) == 1 and tag == 'div' and 'view_cont' in classes:
                section = 'description'
            elif self.tags == ['div', 'div', 'ul'] and tag == 'li' and 'view_date' in classes:
                section = 'published_date'
            if section:
                if section in self.parts:
                    raise ValueError(self.label + ' 필드가 중복되었습니다.')
                self.section = section
                self.section_depth = len(self.tags) + 1
                self.parts[section] = []

        if self.section == 'description' and tag in _BLOCK_TAGS and not self.hidden_depth:
            self.parts[self.section].append('\n')
        if self.section == 'description' and tag == 'img' and not self.hidden_depth:
            self.review_flags.add('inline_image')
        if not self.hidden_depth:
            style = _declarations(attrs.get('style') or '')
            if tag in _LINE_BOXES or tag == 'wbr' or style.get('display') in ('block', 'list-item'):
                self.clip_width = 0.0  # 블록 경계와 wbr(줄을 바꿀 수 있는 자리)에서 다시 센다.
            parent = self.tags[-1]
            if ((parent in _TABLE_CHILDREN and tag not in _TABLE_CHILDREN[parent]
                 # 줄바꿈만 하는 빈 요소는 표 앞으로 옮겨져도 글자 순서를 바꾸지 않는다(실제 도서관 공지 202365).
                 and tag not in ('br', 'wbr')
                 and not (tag == 'input' and (attrs.get('type') or '').lower() == 'hidden'))
                    or self.unsafe_layout(tag, attrs, style)):
                raise ValueError(_HIDDEN_ERROR.format(self.label))
            state = self.next_state(tag, attrs, style)
            parent_state = self.state()
            if parent_state['clip'] and tag in _INLINE_TAGS:
                # 같은 줄 인라인 요소의 좌우 여백은 끊기지 않은 글자열 폭에 더해진다(줄을 바꿀 자리에서만 다시 센다).
                self.clip_width += _horizontal_extent(style) or 0.0
                if self.clip_width > parent_state['avail'] - parent_state['first_indent']:
                    raise ValueError(_HIDDEN_ERROR.format(self.label))
        if tag not in _VOID_TAGS:
            self.tags.append(tag)
            if tag in _HIDDEN_TAGS:
                self.hidden_depth += 1
            elif not self.hidden_depth:
                self.layout.append((len(self.tags), state))

    def state(self) -> dict:
        return self.layout[-1][1] if self.layout else _ROOT_STATE

    def unsafe_layout(self, tag: str, attrs: dict, style: dict) -> bool:
        """부모에게서 이어받은 상태와 함께 보아야 하는 잘림·덮기를 거부한다."""
        parent = self.state()
        clips = style.get('overflow', 'visible') != 'visible'
        if clips and (parent['in_flex'] or style.get('display') in ('flex', 'inline-flex')):
            return True  # flex 항목은 폭 0까지 줄고, flex 상자는 줄을 바꾸지 않아 항목이 넘친다.
        if clips and parent['indent'] and 'text-indent' not in style:
            return True  # 상속된 음수 들여쓰기가 이 상자의 첫 줄을 왼쪽 밖으로 민다.
        if parent['opacity'] * float(style.get('opacity', '1')) < _OPACITY_MINIMUM:
            return True  # 반투명을 여러 겹 감싸면 곱해져 글자가 보이지 않는다.
        if parent['clip'] or clips:
            avail = self.avail(tag, style, parent)
            if avail is None or avail < _CLIP_MINIMUM:
                return True  # 잘림 상자 안팎의 쓸 수 있는 폭을 계산할 수 없거나 너무 좁다.
            inline = tag in _INLINE_TAGS or style.get('display') in ('inline', 'inline-block', 'inline-flex')
            if parent['clip'] and inline and (_horizontal_extent(style) or 0.0) > _CLIP_INLINE_EXTENT:
                return True  # 같은 줄 인라인 여백은 줄마다 쌓여 계산하지 않는다. 실제 배지(좌우 26px)만 받는다.
        if (parent['clip'] or clips) and (
                # 줄을 낱말 단위로만 바꾸면(keep-all, 조상에서 상속돼도) 긴 한글 낱말이 상자 밖으로 나간다.
                self.keep_all(style, parent)
                or tag in ('table', 'tbody', 'tr', 'td', 'th', 'col', 'colgroup')
                # 잘림 상자 안에서 display를 바꾸면 블록 태그가 줄을 끊지 않거나(긴 글자열 이어 세기를 피함) 표·flex처럼 줄을 안
                # 바꾸는 상자가 된다. 잘림 상자 자신은 표·flex 꼴만 막는다(inline-block은 안에서 줄을 바꾼다).
                or (parent['clip'] and style.get('display', 'block') != 'block')
                or style.get('display') in ('table', 'table-row', 'table-cell')):
            # 잘림 상자 안에서 줄을 바꾸지 않거나, 표(칸이 많으면 폭 속성 없이도 넓어짐)는 상자 밖으로 나간다. 실제 카드 안 표는 0건이다.
            return True
        return _lines_overlap(_metrics(tag, attrs, style, (parent['font'], parent['line'])))

    @staticmethod
    def keep_all(style: dict, parent: dict) -> bool:
        """keep-all은 어느 속성에 있어도 켠다. 끄는 것은 표준 word-break의 알려진 값뿐이다. inherit·unset·모르는 값은
        브라우저가 부모 값을 이어 쓰고, -ms-word-break는 Chrome이 읽지 않는다."""
        if 'keep-all' in (style.get('word-break'), style.get('-ms-word-break')):
            return True
        if style.get('word-break') in ('normal', 'break-all', 'break-word', 'auto-phrase'):
            return False
        return parent['keep_all']

    def next_state(self, tag: str, attrs: dict, style: dict) -> dict:
        parent = self.state()
        font, line = _metrics(tag, attrs, style, (parent['font'], parent['line']))
        indent = _length(style['text-indent']) if 'text-indent' in style else None
        return {'font': font, 'line': line, 'in_flex': parent['in_flex'] or style.get('display') in ('flex', 'inline-flex'),
                'clip': parent['clip'] or style.get('overflow', 'visible') != 'visible',
                'indent': parent['indent'] if indent is None else indent[0] < 0,
                'keep_all': self.keep_all(style, parent),
                'spacing': self.spacing(style, font, parent),
                'word_spacing': self.spacing(style, font, parent, 'word-spacing', 'word_spacing'),
                'avail': self.avail(tag, style, parent), 'in_cell': parent['in_cell'] or tag in ('td', 'th'),
                'opacity': parent['opacity'] * float(style.get('opacity', '1')),
                'first_indent': self.first_indent(style, font, parent),
                'line_box': tag in _LINE_BOXES or style.get('display') in ('block', 'list-item')}

    @staticmethod
    def first_indent(style: dict, font: float, parent: dict) -> float:
        """상속되는 양수 들여쓰기(px). 첫 줄의 쓸 수 있는 폭을 줄인다."""
        if 'text-indent' not in style:
            return parent['first_indent']
        length = _length(style['text-indent'])
        if length is None:
            return parent['first_indent']
        number, unit = length
        return max(0.0, {'px': number, 'pt': number * 4 / 3, 'em': number * font, 'rem': number * 16}.get(unit, 0.0))

    @staticmethod
    def avail(tag: str, style: dict, parent: dict) -> float | None:
        """이 요소 안에서 쓸 수 있는 폭(px). 폭이 내용에 따라 정해지거나 계산할 수 없으면 None."""
        if parent['avail'] is None or tag in ('td', 'th', 'table') or style.get('display') in (
                'table', 'table-cell', 'table-row'):
            return None
        extent = _horizontal_extent(style)
        if extent is None:
            return None
        width = parent['avail']
        limit = _length(style['max-width']) if style.get('max-width', 'none') != 'none' else None
        if limit is not None and limit[1] == 'px':
            width = min(width, limit[0])
        return width - extent - _UA_INDENT.get(tag, 0)

    @staticmethod
    def spacing(style: dict, font: float, parent: dict, name: str = 'letter-spacing', key: str = 'spacing') -> float:
        """상속되는 양수 자간·낱말 간격(px). 음수는 폭을 줄이므로 0으로 둔다."""
        value = style.get(name)
        if value is None or value == 'inherit':
            return parent[key]
        length = _length(value) if value != 'normal' else (0, 'px')
        if length is None:
            return parent[key]
        number, unit = length
        return max(0.0, {'px': number, 'pt': number * 4 / 3, 'em': number * font, 'rem': number * 16}.get(unit, 0.0))

    def handle_endtag(self, tag):
        if not self.tags:
            if self.hidden_depth and tag in _HIDDEN_TAGS:
                self.hidden_depth -= 1
            if tag == 'script' and self.script is not None and not self.hidden_depth:
                self.scripts.append(''.join(self.script))
                self.script = None
            return
        if tag in _VOID_TAGS:
            return
        if self.section == 'description' and not self.hidden_depth:
            optional = {'p'}
            if tag in ('ul', 'ol', 'menu'):
                optional.add('li')
            if tag == 'dl':
                optional.update(('dt', 'dd'))
            if tag in _TABLE_SECTIONS | {'tr', 'table'}:
                optional.update(_CELLS)
            if tag in _TABLE_SECTIONS | {'table'}:
                optional.add('tr')
            if tag == 'table':
                optional.update(_TABLE_SECTIONS)
            if self.tags[-1] != tag:
                if tag in _INLINE_TAGS:
                    # 브라우저는 사이에 p 같은 블록이 열려 있으면 이 종료 태그를 무시해 뒤 내용이 인라인 안에 남는다.
                    raise ValueError(_HIDDEN_ERROR.format(self.label))
                self.close_optional(optional - {tag})
        if self.tags[-1] != tag:
            raise ValueError(self.label + ' HTML 구조가 올바르지 않습니다.')
        if tag == 'dl' and len(self.tags) == 2:
            self.attachment_open = False
        if tag in _HIDDEN_TAGS:
            self.hidden_depth -= 1
        if self.section:
            if self.section == 'description' and tag in _BLOCK_TAGS and not self.hidden_depth:
                self.parts[self.section].append('\n')
            if tag in ('td', 'th') and not self.hidden_depth:
                self.parts[self.section].append(' ')
            if len(self.tags) == self.section_depth:
                self.section = None
        self.tags.pop()
        while self.layout and self.layout[-1][0] > len(self.tags):
            if self.layout.pop()[1]['line_box']:
                self.clip_width = 0.0  # 블록(계산된 display 포함)이 끝나면 다음 글자는 새 줄에서 시작한다.

    def unsafe_text(self, data: str) -> bool:
        """방향 글자(화면 순서가 뒤집힘), 표 구조 바로 아래 글자(표 앞으로 옮겨짐), 아주 작게 그려지는 글자, 잘림 상자 안에서
        줄을 바꿀 수 없는 긴 글자열을 거부한다."""
        if any(ch in _BIDI_MARKS or unicodedata.bidirectional(ch) in _BIDI_CLASSES
               or any(low <= ord(ch) <= high for low, high in _RTL_RANGES) for ch in data):
            return True
        state = self.state()
        if state['clip']:
            # 인라인 태그·주석으로 나뉜 조각도 이어 센다. 공백·블록 경계·br에서만 끊긴다. 폭은 글자 수×현재 글자 크기다.
            # 낱말 간격은 줄을 바꾸지 않는 공백(&nbsp;)에도 붙는다. 글자마다 더해 넓게 잡는다.
            glyph = state['font'] + state['spacing'] + state['word_spacing']
            widths = [len(piece) * glyph for piece in re.split(_CLIP_BREAKS, data)]
            widths[0] += self.clip_width
            self.clip_width = widths[-1]
            room = state['avail'] - state['first_indent']  # 들여쓴 첫 줄은 그만큼 좁다.
            if max(widths) > room:
                return True
            if (glyph > room
                    and not all(ch.isspace() or unicodedata.category(ch) == 'Cf' for ch in data)):
                return True  # 줄을 바꿀 수 있는 한글이라도 글자 하나가 상자보다 넓으면 잘린다.
        if all(ch.isspace() or unicodedata.category(ch) == 'Cf' for ch in data):
            return False  # 공백(전각 공백 포함)·서식 문자(ZWSP·BOM·SHY 등)만이면 그려지는 글자가 없다.
        return self.tags[-1] in _TABLE_CHILDREN or state['font'] < _TEXT_FONT_MINIMUM

    def close_optional(self, tags):
        while self.tags[-1] in tags:
            self.handle_endtag(self.tags[-1])

    def handle_data(self, data):
        super().handle_data(data)
        if self.cdata_elem == 'script' and self.tags and data.strip():
            # 본문 안 인라인 스크립트는 읽는 도중 실행되어 뒤따르는 본문을 숨길 수 있다.
            raise ValueError(_HIDDEN_ERROR.format(self.label))
        if self.script is not None and not self.tags and self.hidden_depth == 1:
            self.script.append(data)
        if self.tags and not self.hidden_depth and self.unsafe_text(data):
            raise ValueError(_HIDDEN_ERROR.format(self.label))
        if self.section and not self.hidden_depth:
            self.parts[self.section].append(data)


_MEDIA_LIMIT = 40
_IMAGE_PATH = re.compile(r'/common/imgView\.do\?attachId=[0-9a-f]{64}&fileSn=[0-9a-f]{32}&mode=origin')
_DOWNLOAD = re.compile(r"fn_egov_downFile\('([0-9a-f]{64})',[ \t]*'([0-9a-f]{32})'\);[ \t]*return false;")
_ATTACHMENT_FORMATS = {'pdf', 'hwp', 'hwpx', 'png', 'jpg', 'jpeg'}


class _MediaParser(_NoticeParser):
    def __init__(self, label='도서관 공지', **board):
        super().__init__(label, **board)
        self.media = []
        self.seen_links = set()
        self.anchor = None

    def add_media(self, kind, url, label, format_name=None):
        if url is not None:
            if (kind, url) in self.seen_links:
                return
            self.seen_links.add((kind, url))
        if len(self.media) == _MEDIA_LIMIT:
            raise ValueError(self.label + '의 이미지·첨부 후보가 40개를 초과했습니다.')
        self.media.append({'kind': kind, 'source_url': url, 'label': label, 'format': format_name})

    def handle_starttag(self, tag, attrs):
        names = [name for name, _ in attrs]
        if not self.hidden_depth:
            if (not self.tags and tag == 'input' and ('name', 'bIdx') in attrs
                    and (names.count('name') > 1 or names.count('value') > 1)):
                raise ValueError(self.label + ' 번호의 HTML 속성이 중복되었습니다.')
            classes = {'bod_view'} if not self.tags else {'view_cont', 'view_file', self.title_class} - {None}
            if (len(self.tags) <= 1 and tag in ('div', 'dl') and names.count('class') > 1
                    and any(name == 'class' and classes.intersection((value or '').split()) for name, value in attrs)):
                raise ValueError(self.label + ' 영역의 HTML 속성이 중복되었습니다.')
        # 본문 영역의 hidden 요소는 기반 파서가 거부하므로 여기서 따로 건너뛰지 않는다.
        super().handle_starttag(tag, attrs)
        if self.hidden_depth or not self.tags:
            return
        values = dict(attrs)

        if tag == 'img' and self.section == 'description':
            source = values.get('src') or ''
            url = OFFICIAL_ORIGIN + source if names.count('src') == 1 and _IMAGE_PATH.fullmatch(source) else None
            label = ' '.join((values.get('alt') or '').split()) or None
            self.add_media('image', url, label)
        if tag != 'a' or not self.attachment_open:
            return
        script = values.get('onclick') or ''
        if 'btn_preview' in (values.get('class') or '').split() and script.startswith('fn_egov_preview('):
            return
        if self.anchor is not None:
            raise ValueError(self.label + '의 첨부 링크가 중첩되었습니다.')
        if not (values.get('href') or script):
            return
        url = None
        if values.get('href') == '#' and names.count('href') == names.count('onclick') == 1:
            match = _DOWNLOAD.fullmatch(script)
            if match:
                url = (f'{OFFICIAL_ORIGIN}{self.context_path}/cmm/fms/FileDown.do'
                       f'?atchFileId={match[1]}&fileSn={match[2]}')
        self.anchor = (len(self.tags), url, [])

    def handle_data(self, data):
        super().handle_data(data)
        if self.anchor is not None and not self.hidden_depth:
            self.anchor[2].append(data)

    def handle_endtag(self, tag):
        depth = len(self.tags)
        super().handle_endtag(tag)
        if tag == 'a' and self.anchor is not None and self.anchor[0] == depth:
            _, url, parts = self.anchor
            self.anchor = None
            label = ' '.join(''.join(parts).split()) or None
            filename = label or ''
            before_size, bracket, _ = filename.rpartition('[')
            if bracket and filename.endswith(']'):
                filename = before_size.rstrip()
            _, dot, extension = filename.rpartition('.')
            extension = extension.lower()
            format_name = extension if dot and extension in _ATTACHMENT_FORMATS else None
            self.add_media('attachment', url, label, 'jpeg' if format_name == 'jpg' else format_name)


def _parse_notice(text: str, notice_id: str, parser: _NoticeParser) -> str:
    if not isinstance(text, str) or '\x00' in text:
        raise ValueError(parser.label + ' HTML 형식이 올바르지 않습니다.')
    if not isinstance(notice_id, str) or not re.fullmatch(r'[1-9][0-9]*', notice_id):
        raise ValueError(parser.label + ' 번호가 올바르지 않습니다.')
    parser.feed(text)
    parser.close()
    if parser.tags or not parser.found_board:
        raise ValueError(parser.label + ' 본문 영역을 확인할 수 없습니다.')
    if not parser.notice_ids:
        raise ValueError(parser.label + ' HTML에 게시물 번호가 없습니다.')
    if parser.notice_ids != {notice_id}:
        raise ValueError(parser.label + ' HTML의 번호가 요청과 일치하지 않습니다.')
    views = parser.view_actions
    if len(views) > 1 or (views and views[0] != parser.view_action) or (parser.require_view and not views):
        raise ValueError(parser.label + ' HTML의 게시판이 요청과 일치하지 않습니다.')
    if parser.title_format_changed:
        raise ValueError(parser.label + ' 제목 영역의 형식이 바뀌었습니다.')
    title = ' '.join(''.join(parser.parts.get('title', [])).split())
    if not title:
        raise ValueError(parser.label + ' 제목이 없습니다.')
    return title


# 페이지 설정은 `<script>var yh = {...};</script>` 하나로 선언되고 객체는 JSON 형식이다.
_PAGE_CONFIG = re.compile(r'\s*var\s+yh\s*=\s*(\{.*\})\s*;\s*', re.S)


def _unique_object(pairs):
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError('duplicate key')
    return dict(pairs)


def _declared_context_paths(scripts: list[str]) -> list[object]:
    """설정 스크립트 전체가 JSON 객체 대입일 때만 contextPath를 선언으로 본다. 주석·문자열·다른 스크립트는 무시한다."""
    values = []
    for script in scripts:
        match = _PAGE_CONFIG.fullmatch(script)
        if match is None:
            continue
        if len(match[1]) > 4096 or match[1].count('[') + match[1].count('{') > 64:
            # 실제 설정은 227자였다. 깊은 중첩은 Python 버전마다 재귀 한계가 달라 결과가 갈리므로 받지 않는다.
            raise ValueError('페이지 설정 스크립트가 너무 길거나 깊습니다.')
        try:
            config = json.loads(match[1], object_pairs_hook=_unique_object)
        except ValueError:
            continue
        if isinstance(config, dict) and 'contextPath' in config:
            values.append(config['contextPath'])
    return values


def _media(text: str, notice_id: str, parser: '_MediaParser') -> list[dict]:
    """첨부 주소는 페이지 스크립트의 contextPath로 만들어지므로 선언값이 게시판과 다르면 받지 않는다.

    루트가 아닌 사이트 경로를 쓰는 게시판은 그 선언이 정확히 한 번 있어야 주소를 만든다.
    """
    _parse_notice(text, notice_id, parser)
    declared = _declared_context_paths(parser.scripts)
    if (any(value != parser.context_path for value in declared)
            or (parser.context_path and len(declared) != 1)):
        raise ValueError(parser.label + ' 페이지의 사이트 경로가 게시판과 일치하지 않습니다.')
    return parser.media


def parse_library_media(text: str, *, notice_id: str) -> list[dict]:
    """공식 도서관 상세의 이미지와 첨부 후보를 확인한다."""
    return _media(text, notice_id, _MediaParser())


def _board_options(board: str) -> dict:
    info = board_info(board)
    return {'label': info.label, 'view_action': f'{info.prefix}/view.do?ptIdx={info.pt_idx}&mId={info.menu}',
            'require_view': True, 'title_class': info.title_class, 'context_path': info.context_path}


def parse_board_media(text: str, *, board: str, notice_id: str) -> list[dict]:
    """같은 게시판 구조를 쓰는 시청·안성배움e·읍면동·문화도시 안성·축제포털 공지 상세의 이미지와 첨부 후보를 확인한다."""
    parser = _MediaParser(**_board_options(board))
    board_detail_url(board, notice_id)  # HTML을 읽기 전에 18자리 번호 한도를 확인한다.
    return _media(text, notice_id, parser)


def parse_library_notice(text: str, *, notice_id: str) -> dict:
    """안성시 도서관 상세의 본문 텍스트와 게시일만 준비한다."""
    return _notice_record(_NoticeParser(), text, notice_id, 'library_notice', lambda: detail_url('living', notice_id))


# 게시판별 파서 버전. 그 게시판의 parse_board_notice 출력이나 허용 규칙이 바뀌면 해당 값만 올린다.
# 공유하는 _NoticeParser·_notice_record를 바꾸면 영향을 받는 모든 게시판의 값을 올린다.
# 이력(이전 공유 이름 board-notice-parser): v1 시작, v2 시청 viewForm 필수, 안성배움e 추가.
# v3: 본문 영역(div.bod_view 포함)은 허용 목록의 태그·속성·인라인 스타일만 받고, 문서 전체의 태그·주석·
#     원문 텍스트 경계를 브라우저 규칙으로 고정해 해석이 갈리는 표기를 거부한다.
# 읍면동·문화도시 안성·축제포털 게시판은 v3 규칙에서 v1로 시작한다. 읍면동 한 곳만 올릴 때는 아래 펼침 뒤에 그 키를 다시 적는다.
# 2026-11-29 본문 img의 onerror 한 값(_IMG_ONERROR) 허용은 거부하던 페이지만 새로 받으므로 올리지 않았다.
#     전에 받던 페이지는 출력이 그대로이고(실제 232쪽 확인), D03은 parsed 행만 다시 파싱해 대조하므로
#     parse_failed로 남은 원본은 버전과 무관하게 다시 수집해야 쓴다. 올리면 같은 출력의 기존 기록만 못 쓰게 된다.
BOARD_PARSER_VERSIONS = MappingProxyType({
    'city': 'city-notice-parser-v3',
    'edu': 'edu-notice-parser-v3',
    **{key: f'{key}-notice-parser-v1' for key in BOARDS if key.startswith('town-')},
    'ccas': 'ccas-notice-parser-v1',
    'festival': 'festival-notice-parser-v1',
})


def board_parser_version(board: str) -> str:
    board_info(board)
    if board not in BOARD_PARSER_VERSIONS:  # 시험이 BOARDS와 키가 같음을 보장하지만 등록 누락을 ValueError로 알린다.
        raise ValueError('게시판의 파서 버전이 등록되지 않았습니다.')
    return BOARD_PARSER_VERSIONS[board]


def parse_board_notice(text: str, *, board: str, notice_id: str) -> dict:
    """같은 게시판 구조를 쓰는 시청·안성배움e·읍면동·문화도시 안성·축제포털 공지 상세의 본문 텍스트와 게시일만 준비한다."""
    source = board_info(board).source
    url = board_detail_url(board, notice_id)
    return _notice_record(_NoticeParser(**_board_options(board)), text, notice_id, source, lambda: url)


def _notice_record(parser: _NoticeParser, text: str, notice_id: str, source: str, url) -> dict:
    title = _parse_notice(text, notice_id, parser)
    lines = [' '.join(line.split()) for line in ''.join(parser.parts.get('description', [])).splitlines()]
    body = '\n'.join(line for line in lines if line)
    if not body:
        detail = ' 이미지·첨부를 확인해 주세요.' if parser.review_flags else ''
        raise ValueError(parser.label + ' 본문 텍스트가 없습니다.' + detail)
    fields = {'description': body}
    published = ' '.join(''.join(parser.parts.get('published_date', [])).split())
    if match := re.fullmatch(r'등록일\s*:\s*(\d{4}-\d{2}-\d{2})', published):
        try:
            fields['published_date'] = date.fromisoformat(match[1]).isoformat()
        except ValueError:
            pass
    result = {
        'source': source,
        'external_id': notice_id,
        'title': title,
        'official_url': url(),
        'fields': fields,
    }
    if parser.review_flags:
        result['review_flags'] = sorted(parser.review_flags)
    return result
