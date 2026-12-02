// 시민 공지 분류 그림. 장식용이라 신청 자격·진행 상태 판단에 쓰지 않는다.
// 그림은 tool/make_kind_posters.py가 만들며 세부 분류 ID·이름이 같아야 한다(시험이 대조).
//
// 고르는 순서(첫 분야 안에서):
// 1. 제목 앞 꺾쇠가 분류 표시([주거]·[일자리·농업] 등)면 그 세부 분류.
// 2. 제목 낱말: 가장 구체적인(긴) 낱말이 걸린 세부 분류, 동점이면 규칙 순서.
//    도서관·미술관·박물관·갤러리 같은 기관 낱말은 제목에 주제 낱말이 하나도 없을 때만 센다(기관 이름이 주제를 이기지 않게).
//    분류가 아닌 머리 표시(도서관 이름·접수마감 등)는 제목에서 떼어 보조 정보로 돌린다.
// 3. 제목에서 아무것도 안 걸릴 때만 대상·모집 글(과 머리 표시)로 같은 방식.
//    제외·불가·아닌·미해당을 말하는 구절(괄호 포함)은 주제가 아니라 뺀다('불가피'는 남김).
// 4. 그래도 없으면 분야 기본 그림.

class Illustration {
  final String asset, label;
  const Illustration(this.asset, this.label);
}

const illustrationCategories = {
  'education': '교육·배움',
  'culture': '행사·문화',
  'construction_traffic': '공사·교통',
  'support': '지원·혜택',
  'living': '생활정보',
};

// 분야 → (세부 ID, 이름, 키워드).
const illustrationKinds = <String, List<(String, String, List<String>)>>{
  'education': [
    (
      'edu-kids',
      '어린이·가족',
      ['유아', '어린이', '아동', '초등', '가족', '키즈', '방과 후', '방과후', '엄마', '아빠', '부모'],
    ),
    (
      'edu-digital',
      'AI·디지털',
      [
        'AI',
        '디지털',
        '스마트폰',
        '코딩',
        '컴퓨터',
        'SNS',
        '유튜브',
        '영상',
        '미디어',
        '크리에이터',
        '숏츠',
        '키오스크',
        '반도체',
        '메타버스',
      ],
    ),
    (
      'edu-cooking',
      '요리·베이킹',
      [
        '달콤',
        '요리',
        '베이킹',
        '쿠킹',
        '케이크',
        '쿠키',
        '빵',
        '간식',
        '바리스타',
        '커피',
        '디저트',
        '김치',
        '떡',
        '소스',
      ],
    ),
    (
      'edu-craft',
      '공예·미술',
      [
        '공예',
        '미술',
        '민화',
        '소묘',
        '드로잉',
        '그림',
        '도예',
        '캘리',
        '뜨개',
        '뜨기',
        '목공',
        '가죽',
        '비누',
        '캔들',
        '플라워',
        '꽃',
        '굿즈',
        '만들기',
        '정원',
        '스노우볼',
        '엽서',
      ],
    ),
    (
      'edu-life',
      '평생학습',
      [
        '노후 준비',
        '건강',
        '평생교육',
        '어르신',
        '시니어',
        '장애인',
        '언어',
        '영어',
        '사주',
        '명리',
        '자율신경',
        '노후',
      ],
    ),
    (
      'edu-career',
      '자격증·진로',
      [
        '자격증',
        '자격',
        '1급',
        '2급',
        '진로',
        '입시',
        '취업',
        '양성과정',
        '양성교육',
        '관리사',
        '실무',
        '전문',
        '직업',
        '항공사',
        '통역사',
        '아카데미',
      ],
    ),
    (
      'edu-nature',
      '환경·농촌',
      ['농업', '농촌', '수질', '환경', '기후', '탄소', '숲', '식물', '생태', '토종', '씨앗', '재활용'],
    ),
    (
      'edu-talk',
      '강연·인문',
      ['강연', '강의', '특강', '인문', '토크', '작가', '독서', '책', '북', '문학', '역사'],
    ),
    (
      'edu-music',
      '음악·운동',
      [
        '앙상블',
        '플루트',
        '음악',
        '기타',
        '우쿨렐레',
        '노래',
        '합창',
        '댄스',
        '요가',
        '필라테스',
        '체조',
        '운동',
      ],
    ),
  ],
  'culture': [
    (
      'cul-festival',
      '축제',
      ['한마당', '페스타', '축제', '페스티벌', '바우덕이', '남사당', '먹거리', '불꽃', '등불'],
    ),
    (
      'cul-sports',
      '체육·대회',
      [
        '대회',
        '축구',
        '야구',
        '골프',
        '배드민턴',
        '테니스',
        '탁구',
        '마라톤',
        '걷기',
        '체육',
        '스포츠',
        '리그',
        '족구',
        '게이트볼',
        '씨름',
      ],
    ),
    (
      'cul-stage',
      '공연·음악',
      [
        '공연',
        '연주',
        '음악',
        '합창',
        '콘서트',
        '뮤지컬',
        '연극',
        '국악',
        '오케스트라',
        '버스킹',
        '발표회',
        '음악회',
        '무용',
      ],
    ),
    (
      'cul-exhibit',
      '전시',
      ['전시회', '전시', '원화', '갤러리', '사진전', '작품', '미술관', '박물관'],
    ),
    ('cul-film', '영화', ['영화', '상영', '시네마']),
    ('cul-books', '도서관·책', ['도서관', '책', '독서', '북', '희망도서', '작가']),
    (
      'cul-hands',
      '체험·만들기',
      [
        '공예체험',
        '문화장인',
        '키링',
        '그리는',
        '엽서',
        '크리스마스',
        '떡집',
        '체험',
        '만들기',
        '공방',
        '클래스',
        '원데이',
      ],
    ),
    (
      'cul-ceremony',
      '기념식·행사',
      ['보고대회', '기념식', '기념행사', '준공식', '보고회', '회의', '창립', '포럼', '전야제', '사전행사'],
    ),
    (
      'cul-town',
      '마을·장터',
      [
        '야시장',
        '시장',
        '판매',
        '구매',
        '이벤트',
        '문화장',
        '네트워킹',
        '주민',
        '마을',
        '자치',
        '바자',
        '장터',
        '마켓',
        '나눔',
      ],
    ),
  ],
  'construction_traffic': [
    ('ct-transit', '버스·셔틀', ['버스', '셔틀', '정류장', '택시', '대중교통']),
    ('ct-parking', '주정차', ['주정차', '주차', '단속', '견인']),
    ('ct-traffic', '교통 통제', ['통제', '차단', '우회', '사고', '1310-', '교통', '신호']),
    (
      'ct-road',
      '도로·보도 공사',
      [
        '공사',
        '확포장',
        '포장',
        '개설',
        '보도',
        '정비',
        '하수',
        '상수도',
        '교량',
        '도로',
        '배수',
        '도색',
        '차선',
        '보수',
        '교면',
        '복구',
        '교차로',
        '개선사업',
        '디자인사업',
        '보호구간',
      ],
    ),
  ],
  'support': [
    ('sup-youth', '청년', ['청년', '대학생']),
    ('sup-housing', '주거', ['주거', '주택', '월세', '전세', '임대', '집수리', '바우처']),
    ('sup-giving', '기부·나눔', ['나눔', '자선', '기부', '고향사랑', '답례품', '참드림']),
    ('sup-work', '일자리·창업', ['일자리', '창업', '취업', '채용', '농업인', '소상공인', '구직']),
    (
      'sup-care',
      '복지·생활비',
      [
        '요금',
        '캐시백',
        '가스',
        '장례',
        '수당',
        '생계',
        '가격',
        '빚',
        '지원금',
        '복지',
        '장애',
        '어르신',
        '노인',
        '취약',
        '저소득',
        '돌봄',
        '출산',
        '육아',
        '보훈',
        '의료',
        '건강',
        '응급',
        '무상교통',
        '위로금',
      ],
    ),
    ('sup-green', '환경·차량', ['경유차', '폐차', '전기차', '에너지', '태양광', '친환경']),
  ],
  'living': [
    ('liv-library', '도서관 운영', ['도서관', '휴관', '단축', '운영 안내', '회원']),
    ('liv-clean', '쓰레기·환경', ['쓰레기', '분리배출', '수거', '폐기물', '재활용', '환경', '청소']),
    ('liv-voice', '주민 의견', ['의견', '청취', '공청회', '설명회', '허가', '열람', '공람']),
    ('liv-recruit', '모집·채용', ['모집', '채용', '위원', '기간제', '계약직']),
  ],
};

// 제목 앞 꺾쇠 안 분류 표시 → 분야별 세부 분류. 여기 없는 표시는 분류로 보지 않는다.
const illustrationTags = <String, Map<String, String>>{
  '일자리·농업': {'support': 'sup-work', 'education': 'edu-career'},
  '복지·건강': {'support': 'sup-care'},
  '주거': {'support': 'sup-housing'},
  '강연': {'education': 'edu-talk'},
};

final _tag = RegExp(r'^\s*[\[【]([^\]】]{1,12})[\]】]');
const _venueWords = {'도서관', '미술관', '박물관', '갤러리'};
final _clause = RegExp(r'[,·/;\n]');
final _exclusion = RegExp(r'제외|미해당|불가(?!피)|아닌');

/// 공지의 분류 그림. 분야를 모르면 null이다. 색 조합은 event_id 마지막 16진수의 홀짝으로 고정한다.
/// [extra]는 대상·모집 글이다(제목에서 아무것도 안 걸릴 때만 쓴다).
Illustration? citizenIllustration(
  Iterable<String> categories,
  String title,
  String eventId, {
  String extra = '',
}) {
  final category = categories
      .where(illustrationCategories.containsKey)
      .firstOrNull;
  if (category == null) return null;
  final kinds = illustrationKinds[category]!;
  String? id;
  var text = title;
  final tag = _tag.firstMatch(title);
  if (tag != null) {
    final label = tag.group(1)!.trim();
    id = illustrationTags[label]?[category];
    // 분류가 아닌 머리 표시는 내용이 아니므로 제목에서 떼어 보조 정보로 돌린다.
    text = title.substring(tag.end);
    extra = '$label $extra';
  }

  // 가장 긴 낱말이 걸린 세부 분류. 동점이면 앞선 규칙을 둔다.
  String? pick(String source, {bool skipVenue = false}) {
    final lower = source.toLowerCase();
    String? chosen;
    var top = 0;
    for (final kind in kinds) {
      for (final word in kind.$3) {
        if (skipVenue && _venueWords.contains(word)) continue;
        if (word.length > top && lower.contains(word.toLowerCase())) {
          top = word.length;
          chosen = kind.$1;
        }
      }
    }
    return chosen;
  }

  // 조건 구절 중 제외·불가를 말하는 부분은 주제가 아니다(예: '취업자 제외').
  final topics = extra
      .split(_clause)
      .where((p) => !_exclusion.hasMatch(p))
      .join(' ');
  id ??= pick(text, skipVenue: true) ?? pick(text) ?? pick(topics);
  final kind = kinds.where((k) => k.$1 == id).firstOrNull;
  final last = eventId.isEmpty
      ? null
      : int.tryParse(eventId[eventId.length - 1], radix: 16);
  return Illustration(
    'kinds/${kind?.$1 ?? category}-${(last ?? 0) % 2 + 1}.svg',
    kind?.$2 ?? illustrationCategories[category]!,
  );
}
