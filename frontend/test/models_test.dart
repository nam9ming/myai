import 'package:flutter_test/flutter_test.dart';
import 'package:yeogi_it/data/models.dart';
import 'package:yeogi_it/app/router.dart';

import 'support.dart';

void main() {
  test('마감까지 남은 일수와 당일, 접수 종료를 구분한다', () {
    const notice = Notice(
      id: 'deadline',
      title: '마감일 검증',
      category: 'education',
      applyStart: '2026-11-01',
      deadline: '2026-11-20',
    );
    for (final days in [1, 2, 3, 4, 7]) {
      expect(notice.status(DateTime.utc(2026, 11, 20 - days)), '$days일 남음');
    }
    expect(notice.status(DateTime.utc(2026, 11, 20)), '오늘 마감');
    expect(notice.status(DateTime.utc(2026, 11, 21)), '접수 종료');
  });

  final data = prototype();
  List<Notice> query(NoticeQuery f) =>
      filterNotices(data.items, f, const Preferences(), data.anchor);
  test('원본 ID 16건과 예시 기준일을 보존한다', () {
    expect(dateOnly('2026-02-30'), isNull);
    expect(data.items.length, 16);
    expect(data.items.map((n) => n.id).toSet().length, 16);
    expect(data.anchor, DateTime.utc(2026, 11, 16));
    expect(data.provinces.length, 17);
  });
  test('필터 AND와 검색 기대 건수', () {
    expect(
      query(const NoticeQuery(category: 'education', free: true, open: true)),
      hasLength(2),
    );
    expect(query(const NoticeQuery(q: '도예')), hasLength(1));
    expect(query(const NoticeQuery(q: 'zz-no-such-notice-987')), isEmpty);
  });
  test('비용 미상은 무료가 아니며 취소·접수 종료는 모집 중에서 제외한다', () {
    expect(
      query(const NoticeQuery(free: true)).every((n) => n.cost == 0),
      isTrue,
    );
    expect(
      query(const NoticeQuery(open: true))
          .any((n) => ['evt-cancel', 'sup-closed'].contains(n.id)),
      isFalse,
    );
    const missingStart = Notice(
      id: 'x',
      category: 'education',
      title: '기간 미상',
      cost: null,
      deadline: '2026-11-20',
    );
    expect(missingStart.isOpen(data.anchor), isFalse);
    expect(missingStart.status(data.anchor), '신청 기간 확인 필요');
    // 날짜로 읽을 수 없는 마감은 모집 중이 아니다.
    const badDeadline = Notice(
      id: 'y',
      category: 'education',
      title: '마감 형식 오류',
      applyStart: '2026-11-01',
      deadline: '11월 말',
    );
    expect(badDeadline.isOpen(data.anchor), isFalse);
    expect(badDeadline.status(data.anchor), '확인 필요');
  });
  test('동네는 해당 동네와 시 전체만 포함한다', () {
    final result = query(const NoticeQuery(district: '공도읍'));
    expect(
      result.every((n) => n.district == '공도읍' || n.district == citywide),
      isTrue,
    );
    expect(result.any((n) => n.district == citywide), isTrue);
  });
  test('이번 주는 장기 행사와 월·연 경계의 진행 구간 교집합이다', () {
    const spanning = Notice(
      id: 'span',
      category: 'event',
      title: '장기 행사',
      start: '2026-12-20',
      end: '2027-01-05',
    );
    const after = Notice(
      id: 'after',
      category: 'event',
      title: '다음 주',
      start: '2027-01-04',
      end: '2027-01-05',
    );
    final result = filterNotices(
      [spanning, after],
      const NoticeQuery(period: 'week'),
      const Preferences(),
      DateTime.utc(2027, 1, 1),
    );
    expect(result.map((n) => n.id), ['span']);
  });
  test('마감순은 미상과 취소를 뒤로 둔다', () {
    final result = filterNotices(
      const [
        Notice(id: 'unknown', category: 'event', title: '미상'),
        Notice(
          id: 'cancel',
          category: 'event',
          title: '취소',
          deadline: '2026-11-17',
          cancelled: true,
        ),
        Notice(
          id: 'known',
          category: 'event',
          title: '유효',
          deadline: '2026-11-20',
        ),
      ],
      const NoticeQuery(sort: 'deadline'),
      const Preferences(),
      data.anchor,
    );
    expect(result.map((n) => n.id), ['known', 'unknown', 'cancel']);
  });
  test('칩 해제와 초기화는 다른 조건을 보존한다', () {
    const query = NoticeQuery(
      category: 'education',
      q: '도예',
      free: true,
      open: true,
      district: '공도읍',
    );
    expect(query.copyWith(free: false).open, isTrue);
    expect(query.resetConditions().params, {'cat': 'education', 'q': '도예'});
  });
  test('잘못된 쿼리와 온보딩 단계는 정규화한다', () {
    final route = AppRoute.parse(
      Uri.parse('/list?cat=invalid&sort=invalid&free=true&period=invalid'),
    );
    expect(route.params, isEmpty);
    expect(AppRoute.parse(Uri.parse('/start?step=99')).params['step'], '7');
    expect(AppRoute.parse(Uri.parse('/start?step=oops')).params['step'], '0');
    expect(
      AppRoute.parse(Uri.parse('https://example.test/#/detail?id=edu-pottery'))
          .params['id'],
      'edu-pottery',
    );
  });

  // 시민 공지의 신청 마감은 신청 기간 원문에서 읽는다(lib/data/dates.dart의 citizenDeadline).
  group('시민 공지의 신청 상태', () {
    // recruitment·lifecycle은 모집·진행 항목의 확인된(known) 값이다.
    Notice citizen(
      dynamic application, {
      dynamic schedule,
      dynamic recruitment,
      dynamic lifecycle,
      String published = '2026-11-20',
    }) => Notice.fromCitizen(
      {
        'event_id': 'e-$application',
        'title': '시민 공지',
        'categories': ['education'],
        'source_version_ids': ['v'],
        'application_period': {'knowledge': 'known', 'value': application},
        if (schedule != null)
          'occurrences': {'knowledge': 'known', 'value': schedule},
        if (recruitment != null)
          'recruitment': {'knowledge': 'known', 'value': recruitment},
        if (lifecycle != null)
          'lifecycle': {'knowledge': 'known', 'value': lifecycle},
      },
      sources: [
        {'document_version_id': 'v', 'published_date': published},
      ],
      snapshot: 's',
      synthetic: true,
    );
    // 한국 시각의 지금. 앱(AppState.day)과 같이 연·월·일·시·분을 UTC 필드에 담는다.
    DateTime kst(int y, int m, int d, [int h = 0, int min = 0]) =>
        DateTime.utc(y, m, d, h, min);
    List<String> closing(
      List<Notice> items,
      DateTime at, {
      bool open = false,
    }) => filterNotices(
      items,
      NoticeQuery(period: 'deadline', open: open, sort: 'deadline'),
      const Preferences(),
      at,
    ).map((n) => n.deadline!).toList();

    test('마감과 시작일을 채우고 원문은 그대로 둔다', () {
      final n = citizen('2026. 11. 20.(금) ~ 12. 6.(일)');
      expect((n.applyStart, n.deadline), ('2026-11-20', '2026-12-06'));
      expect(n.applicationText, '2026. 11. 20.(금) ~ 12. 6.(일)');
      expect(n.status(kst(2026, 12, 5)), '1일 남음');
      expect(n.isOpen(kst(2026, 12, 5)), isTrue);
      // 끝을 알 수 없는 신청은 마감을 만들지 않는다(배지는 '안내', 마감 집계에서 빠진다).
      final open = citizen('2026년 11월 17일(화) 오전 10시 ~ 모집 마감 시');
      expect((open.applyStart, open.deadline), (null, null));
      expect(open.applicationText, '2026년 11월 17일(화) 오전 10시 ~ 모집 마감 시');
      expect(open.status(kst(2026, 12, 5)), '안내');
      expect(open.isOpen(kst(2026, 12, 5)), isFalse);
      expect(closing([open], kst(2026, 12, 5)), isEmpty);
    });

    test('마감 시각이 명시되면 당일 그 시각부터 접수 종료다', () {
      final n = citizen('2026-11-20 10:00 ~ 2026-12-06 18:00');
      expect(n.deadline, '2026-12-06T18:00');
      final before = kst(2026, 12, 6, 17, 59), after = kst(2026, 12, 6, 18);
      expect(n.status(before), '오늘 마감');
      expect(n.isOpen(before), isTrue);
      expect(closing([n], before, open: true), hasLength(1));
      expect(n.status(after), '접수 종료');
      expect(n.isOpen(after), isFalse);
      expect(closing([n], after), isEmpty);
      // 날짜만 주면(시제품·기존 호출) 마감일 하루를 그대로 본다.
      expect(n.status(kst(2026, 12, 6)), '오늘 마감');
    });

    test('마감 시각이 없으면 마감일 한국 자정까지 받는다', () {
      final n = citizen('2026. 11. 20.(금) ~ 12. 6.(일)');
      expect(n.status(kst(2026, 12, 6, 23, 59)), '오늘 마감');
      expect(n.isOpen(kst(2026, 12, 6, 23, 59)), isTrue);
      expect(closing([n], kst(2026, 12, 6, 23, 59)), hasLength(1));
      expect(n.status(kst(2026, 12, 7)), '접수 종료');
      expect(n.isOpen(kst(2026, 12, 7)), isFalse);
      expect(closing([n], kst(2026, 12, 7)), isEmpty);
    });

    test('시민 공지의 마감순은 신청할 수 있는 공지를 가까운 순으로 앞에, 끝났거나 미확인은 뒤에 둔다', () {
      final soon = citizen('2026. 11. 20.(금) ~ 12. 8.(화)'),
          later = citizen('2026. 11. 20.(금) ~ 12. 20.(일)'),
          closed = citizen('2026. 11. 1.(일) ~ 12. 1.(화)'),
          unknown = citizen('2026-11-01 ~ 선착순 마감');
      final sorted = filterNotices(
        [unknown, closed, later, soon],
        const NoticeQuery(sort: 'deadline'),
        const Preferences(),
        kst(2026, 12, 5),
      );
      // 날짜순으로만 놓으면 이미 끝난 12-01이 맨 앞에 온다.
      expect(sorted.map((n) => n.deadline), [
        '2026-12-08',
        '2026-12-20',
        '2026-12-01',
        null,
      ]);
    });

    test("'7일 내 마감'은 오늘부터 D+7까지고 시각과 무관하게 날짜로 센다", () {
      final d6 = citizen('2026. 11. 20.(금) ~ 12. 11.(금)'),
          d7 = citizen('2026. 11. 20.(금) ~ 12. 12.(토)'),
          d8 = citizen('2026. 11. 20.(금) ~ 12. 13.(일)');
      for (final at in [kst(2026, 12, 5), kst(2026, 12, 5, 23, 59)]) {
        expect(closing([d8, d7, d6], at), ['2026-12-11', '2026-12-12']);
        expect(
          (d6.status(at), d7.status(at), d8.status(at)),
          ('6일 남음', '7일 남음', '접수 중'),
        );
      }
    });

    // 홈 일정표와 그 목록이 쓰는 마감 조회(due). '7일 내 마감'(period)과 달리 D+6까지고 모집 중 여부를 따지지 않는다.
    test('마감 조회는 오늘부터 D+6까지를 날짜로 세고 하루만 볼 수도 있다', () {
      List<String> due(List<Notice> items, String value, DateTime at) =>
          filterNotices(
            items,
            NoticeQuery(due: value),
            const Preferences(),
            at,
          ).map((n) => n.deadline!).toList();
      final d0 = citizen('2026-11-20 10:00 ~ 2026-12-05 18:00'),
          d6 = citizen('2026. 11. 20.(금) ~ 12. 11.(금)'),
          d7 = citizen('2026. 11. 20.(금) ~ 12. 12.(토)'),
          yesterday = citizen('2026. 11. 20.(금) ~ 12. 4.(금)'),
          unknownStart = citizen('2026. 12. 9.(수)까지'),
          open = citizen('2026년 11월 17일(화) 오전 10시 ~ 모집 마감 시');
      final all = [d7, d6, open, unknownStart, yesterday, d0];
      // 한국 자정 직전까지 같은 7일이다. 시작일 미상도 마감일이 확인됐으면 센다.
      for (final at in [kst(2026, 12, 5), kst(2026, 12, 5, 23, 59)])
        expect(due(all, '7d', at).toSet(), {
          '2026-12-05T18:00',
          '2026-12-09',
          '2026-12-11',
        });
      // 자정이 지나면 하루씩 넘어간다: 어제(12-05) 마감은 빠지고 D+6(12-12)이 들어온다.
      expect(due(all, '7d', kst(2026, 12, 6)), [
        '2026-12-09',
        '2026-12-11',
        '2026-12-12',
      ]);
      // 오늘 마감 시각이 지나도 그날 칸에 남고(배지가 '접수 종료'), 아직 신청할 수 있는 공지 뒤로 간다.
      expect(
        due(all, '7d', kst(2026, 12, 5, 17, 59)).first,
        '2026-12-05T18:00',
      );
      expect(due(all, '7d', kst(2026, 12, 5, 18)), [
        '2026-12-09',
        '2026-12-11',
        '2026-12-05T18:00',
      ]);
      expect(due(all, '2026-12-05', kst(2026, 12, 5, 18)), [
        '2026-12-05T18:00',
      ]);
      expect(due(all, '2026-12-11', kst(2026, 12, 5)), ['2026-12-11']);
      expect(due(all, '2026-12-10', kst(2026, 12, 5)), isEmpty);
      // 요일별 건수의 합은 7일 조회의 건수와 같다.
      final at = kst(2026, 12, 5, 9);
      expect(
        [
          for (var i = 0; i < 7; i++)
            due(
              all,
              kst(2026, 12, 5 + i).toIso8601String().substring(0, 10),
              at,
            ).length,
        ].reduce((a, b) => a + b),
        due(all, '7d', at).length,
      );
    });

    test('마감 조회 주소 값은 7d와 날짜만 받고 조건 초기화로 풀린다', () {
      NoticeQuery parse(String? due) =>
          NoticeQuery.fromParams({'due': ?due, 'district': '공도읍'});
      expect(parse('7d').params, {'district': '공도읍', 'due': '7d'});
      expect(parse('2026-12-06').due, '2026-12-06');
      for (final bad in [null, '', '1', 'week', '2026-13-40', '2026-12-06T10'])
        expect(parse(bad).due, '', reason: '$bad');
      expect(parse('7d').resetConditions().due, '');
    });

    test('연말과 해 넘김에서도 남은 날을 센다', () {
      final n = citizen('2026. 12. 28.(월) ~ 2027. 1. 5.(화)');
      expect(n.status(kst(2026, 12, 31, 23, 59)), '5일 남음');
      expect(n.status(kst(2027, 1, 1)), '4일 남음');
      expect(n.status(kst(2027, 1, 5, 12)), '오늘 마감');
      expect(n.status(kst(2027, 1, 6)), '접수 종료');
      expect(closing([n], kst(2026, 12, 29)), ['2027-01-05']);
      // 연도 없는 끝은 게시일 기준으로 해를 넘긴다.
      final inferred = citizen(
        '12. 28.(월) ~ 1. 5.(화)',
        published: '2026-12-20',
      );
      expect(
        (inferred.applyStart, inferred.deadline),
        ('2026-12-28', '2027-01-05'),
      );
    });

    test("시작일을 모르면 마감 집계에는 넣되 '접수 중'으로 보이지 않는다", () {
      final n = citizen('2026. 12. 9.(수)까지');
      expect((n.applyStart, n.deadline), (null, '2026-12-09'));
      final at = kst(2026, 12, 5, 10);
      expect(n.status(at), '신청 기간 확인 필요');
      expect(n.isOpen(at), isFalse);
      expect(closing([n], at), ['2026-12-09']);
      expect(closing([n], at, open: true), isEmpty);
      expect(n.status(kst(2026, 12, 10)), '접수 종료');
    });

    test('신청 시작 전은 접수 예정이고 모집 중이 아니다', () {
      final n = citizen('2026. 12. 8.(화) ~ 12. 14.(월) 09:00~17:00');
      expect((n.applyStart, n.deadline), ('2026-12-08', '2026-12-14T17:00'));
      expect(n.status(kst(2026, 12, 7, 23, 59)), '접수 예정');
      expect(n.isOpen(kst(2026, 12, 7, 23, 59)), isFalse);
      expect(n.status(kst(2026, 12, 8)), '6일 남음');
      expect(n.isOpen(kst(2026, 12, 8)), isTrue);
    });

    test('신청 시작 시각이 명시되면 그 시각 전은 접수 예정이다', () {
      // 운영 원문: 12월 1일 09시부터 접수하는 공고가 같은 날 08시에 '접수 중'으로 보였다.
      final n = citizen('2026. 12. 1.(화) 09:00 ~ 2026. 12. 10.(목) 18:00까지');
      expect(
        (n.applyStart, n.deadline),
        ('2026-12-01T09:00', '2026-12-10T18:00'),
      );
      for (final before in [kst(2026, 11, 30, 23), kst(2026, 12, 1, 8, 59)]) {
        expect(n.status(before), '접수 예정');
        expect(n.isOpen(before), isFalse);
        expect(closing([n], before, open: true), isEmpty);
      }
      expect(n.status(kst(2026, 12, 1, 9)), '접수 중');
      expect(n.isOpen(kst(2026, 12, 1, 9)), isTrue);
      expect(n.status(kst(2026, 12, 10, 17, 59)), '오늘 마감');
      expect(n.status(kst(2026, 12, 10, 18)), '접수 종료');
    });

    test('따로 적힌 접수 시간이 있으면 마감일 당일은 지금 받는다고 단정하지 않는다', () {
      // 운영 원문: 공립작은도서관 민간위탁 재공고. 12월 3일 19시에도 '오늘 마감'·모집 중으로 보였다.
      final n = citizen([
        '2026. 12. 1.(화) ~ 2026. 12. 3.(목)',
        '평일 09:00-18:00, 점심시간 12:00-13:00 제외',
      ]);
      expect((n.applyStart, n.deadline), ('2026-12-01', '2026-12-03'));
      expect(n.dueTimeUnsure, isTrue);
      expect(n.status(kst(2026, 12, 2, 19)), '1일 남음');
      expect(n.isOpen(kst(2026, 12, 2, 19)), isTrue);
      // 마감일에는 날짜는 보이되 접수 가능 여부는 확인이 필요하다고 알린다.
      for (final at in [kst(2026, 12, 3, 10), kst(2026, 12, 3, 19)]) {
        expect(n.status(at), '오늘 마감(시각 확인 필요)');
        expect(n.isOpen(at), isFalse);
        expect(closing([n], at, open: true), isEmpty);
        // 마감 집계에는 그날 그대로 들어간다.
        expect(closing([n], at), ['2026-12-03']);
      }
      expect(n.status(kst(2026, 12, 4)), '접수 종료');
      // 끝 날짜 바로 뒤에 접수 시간대가 붙으면 그 끝이 마감 시각이다.
      final timed = citizen('2026. 12. 1.(화) ~ 12. 3.(목) 09:00부터 18:00까지');
      expect(
        (timed.deadline, timed.dueTimeUnsure),
        ('2026-12-03T18:00', false),
      );
      expect(timed.status(kst(2026, 12, 3, 17, 59)), '오늘 마감');
      expect(timed.status(kst(2026, 12, 3, 19)), '접수 종료');
      // 새벽인지 오후인지 모르는 시각도 마감일 아침부터 '접수 종료'로 보이지 않는다.
      final vague = citizen('2026. 12. 1.(화) ~ 12. 3.(목) 9시~6시');
      expect((vague.deadline, vague.dueTimeUnsure), ('2026-12-03', true));
      expect(vague.status(kst(2026, 12, 3, 9)), '오늘 마감(시각 확인 필요)');
      expect(closing([vague], kst(2026, 12, 3, 17)), ['2026-12-03']);
    });

    test('마감을 읽지 못해도 원문이 밝힌 접수 상태를 출처와 함께 보이고 마감순에서 마감 미확인보다 앞에 둔다', () {
      // 운영 원문: 내 삶의 터닝포인트, 사주명리학. 신청 기간 밖의 날짜가 섞여 마감을 읽지 못하고, 진행 항목은 '대기자접수중'이다.
      final at = kst(2026, 12, 5, 12);
      final wait = citizen([
        '2026-11-24 09:00 ~ 2026-12-02 17:00',
        '2026. 11. 23.(월)',
      ], lifecycle: '대기자접수중');
      // ID(e-원문)가 앞서는 마감 미확인 공지. 같은 묶음이면 ID순으로 이것이 먼저 온다.
      final unknown = citizen('(가) 수시 접수');
      expect(unknown.id.compareTo(wait.id), isNegative);
      expect((wait.deadline, wait.applyState), (null, '대기자접수중'));
      expect(wait.status(at), '원문 상태: 대기자접수중');
      expect(wait.isOpen(at), isFalse);
      expect(unknown.status(at), '안내');
      expect(
        filterNotices(
          [unknown, wait],
          const NoticeQuery(sort: 'deadline'),
          const Preferences(),
          at,
        ),
        [wait, unknown],
      );
    });

    test('원문이 밝힌 접수 마감·대기자 접수는 날짜로 읽은 상태보다 앞선다', () {
      // 운영 원문: 영어독서수준진단프로그램. 정원이 차 '접수마감'인데 신청 기간이 12월 31일까지라 '접수 중'으로 보였다.
      const period = '2026-07-01 09:00 ~ 2026-12-31 23:59';
      final at = kst(2026, 12, 26, 10);
      List<Notice> due(List<Notice> items) => filterNotices(
        items,
        const NoticeQuery(due: '7d'),
        const Preferences(),
        at,
      );
      for (final n in [
        citizen(period, recruitment: ['62명', '접수마감']),
        citizen(
          period,
          recruitment: '3명',
          lifecycle: ['접수마감', '아래의 내용에 해당할 경우 신청이 취소되오니 반드시 참고 바랍니다.'],
        ),
        citizen(period, recruitment: ['참여자 모집', '모집마감']),
      ]) {
        expect(n.applyState, endsWith('마감'));
        // 날짜로 읽은 마감을 쓰지 않는다: 배지는 출처를 밝힌 원문 낱말, 모집 중·마감 집계에서 빠진다.
        expect((n.applyStart, n.deadline), (null, null));
        expect(n.status(at), '원문 상태: ${n.applyState}');
        expect(n.isOpen(at), isFalse);
        expect(due([n]), isEmpty);
        expect(closing([n], at), isEmpty);
        // 신청 기간 원문은 그대로 보이고, 지난 소식 판정(lastDate)은 바뀌지 않는다.
        expect(n.applicationText, period);
        expect(n.lastDate, DateTime.utc(2026, 12, 31));
      }
      // 대기자 접수는 마감일은 그대로 세되 일반 접수 중으로 보이지 않는다.
      final wait = citizen(
        '2026-11-24 09:00 ~ 2026-12-07 23:50',
        recruitment: ['6명', '(0/2)', '대기자접수중'],
      );
      expect(wait.deadline, '2026-12-07T23:50');
      expect(wait.status(kst(2026, 12, 5, 13)), '원문 상태: 대기자접수중');
      expect(wait.isOpen(kst(2026, 12, 5, 13)), isFalse);
      expect(closing([wait], kst(2026, 12, 5, 13)), ['2026-12-07T23:50']);
      expect(closing([wait], kst(2026, 12, 5, 13), open: true), isEmpty);
      expect(wait.status(kst(2026, 12, 7, 23, 50)), '접수 종료');
      // 접수 방식·조건을 적은 글과 '접수중'은 상태를 바꾸지 않는다.
      for (final text in [
        '선착순 마감',
        '선착순 마감됩니다',
        '모집인원 60% 미충족 시 폐강',
        '접수는 과정별 수용인원에 따라 수강료 납부 순으로 마감',
        '접수중',
      ]) {
        final n = citizen(period, recruitment: [text], lifecycle: text);
        expect(n.applyState, isNull, reason: text);
        expect(n.status(at), '5일 남음', reason: text);
        expect(n.isOpen(at), isTrue, reason: text);
        expect(due([n]), hasLength(1), reason: text);
      }
    });

    test('신청이 끝났어도 행사가 남았으면 지난 소식이 아니다', () {
      final n = citizen(
        '2026. 11. 10.(화) ~ 11. 30.(월)',
        schedule: '2026. 12. 10.(목) ~ 12. 23.(수)',
      );
      final at = kst(2026, 12, 5, 9);
      // 지난 소식 판정(lastDate)은 진행 일정까지 본 가장 늦은 날이고 마감과 따로다.
      expect(n.lastDate, DateTime.utc(2026, 12, 23));
      expect(n.lastDate!.isBefore(at), isFalse);
      expect(n.deadline, '2026-11-30');
      expect(n.status(at), '접수 종료');
      expect(n.isOpen(at), isFalse);
      expect(closing([n], at), isEmpty);
    });

    test('마감순은 마감이 이른 순이고 마감을 못 읽은 공지는 뒤에 둔다', () {
      final result = filterNotices(
        [
          citizen('2026. 9. 22.(화) ~ 선착순 마감'),
          citizen('2026. 11. 20.(금) ~ 12. 11.(금)'),
          citizen('2026-11-20 10:00 ~ 2026-12-06 18:00'),
        ],
        const NoticeQuery(sort: 'deadline'),
        const Preferences(),
        kst(2026, 12, 5),
      );
      expect(result.map((n) => n.deadline), [
        '2026-12-06T18:00',
        '2026-12-11',
        null,
      ]);
    });
  });
}
