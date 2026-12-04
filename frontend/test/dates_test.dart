import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:yeogi_it/app/app_state.dart';
import 'package:yeogi_it/core/browser.dart';
import 'package:yeogi_it/data/dates.dart';

import 'support.dart';

DateTime d(int y, int m, int day) => DateTime.utc(y, m, day);

DateTime? last(
  List<String> schedule, {
  List<String> application = const [],
  DateTime? published,
}) => citizenLastDate(
  schedule: schedule,
  application: application,
  published: published,
);

void main() {
  // 운영 공개본의 실제 원문 표현을 그대로 쓴다.
  group('지난 소식 판단용 마지막 날짜', () {
    test('연도가 있는 날짜는 그대로 읽는다', () {
      expect(last(['2026-12-03', '14:00 ~ 17:00']), d(2026, 12, 3));
      expect(
        last(['10월 1일(목) 16:00부터', '2026. 10. 1.(목) 20:00 ~ 22:00']),
        d(2026, 10, 1),
      );
      expect(last(['2026년 11월 30일까지']), d(2026, 11, 30));
      expect(last(['26년 12월 3일(목)']), d(2026, 12, 3));
      expect(last(['26. 11. 26., 12. 3. (목) 오후 1시 30분']), d(2026, 12, 3));
    });

    test('범위의 끝이 월·일만 있으면 앞의 연도를 쓴다', () {
      expect(last(['’26. 11. 19.(목) ~ 11. 25.(수)']), d(2026, 11, 25));
    });

    test('월만 있으면 그 달 말일, 연도·월 범위는 끝 달 말일', () {
      expect(
        last(
          ['12월'],
          application: ['11/24.(화) 9시 ~ 신청인원 마감시', '11/23.(월) 9시~18시'],
          published: d(2026, 11, 20),
        ),
        d(2026, 12, 31),
      );
      expect(last(['26년 12월 ~ 27년 3월']), d(2027, 3, 31));
      expect(
        last(['7월~8월 / 2개월 수요일~일요일 12:00~20:00'], published: d(2026, 6, 1)),
        d(2026, 8, 31),
      );
    });

    test('연도 없는 월·일은 게시일로 연도를 정하고, 많이 앞서면 다음 해로 본다', () {
      expect(
        last(['11월21일(토), 15:00~18:00'], published: d(2026, 11, 10)),
        d(2026, 11, 21),
      );
      expect(last(['1월 5일(화)'], published: d(2026, 12, 20)), d(2027, 1, 5));
    });

    test('붙여 쓴 날짜와 끝 없는 기간(99991231)을 읽는다', () {
      expect(last(['20130101 99991231 월']), d(9999, 12, 31));
      expect(last(['20240329']), d(2024, 3, 29));
    });

    test('날짜가 없거나 없는 날이면 판단하지 않는다', () {
      expect(last(['접수 기간을 연장하오니']), isNull);
      expect(last([]), isNull);
      expect(last(['2026. 2. 30.']), isNull);
      // 시각(16:00)이나 전화번호는 날짜로 읽지 않는다.
      expect(last(['16:00~22:00', '031-678-2114']), isNull);
    });
  });

  // 아직 안 끝난 공지를 숨기면 시민이 놓친다. 끝을 확신할 수 없으면 판단하지 않는다(null).
  group('일찍 숨기지 않는다', () {
    test('일만 있는 범위·회차는 앞 날짜의 달로 읽는다', () {
      expect(last(['2026. 12. 1.~15일']), d(2026, 12, 15));
      expect(
        last(['12월 8일, 15일, 22일 (월)'], published: d(2026, 11, 20)),
        d(2026, 12, 22),
      );
      // 앞에 달이 없는 일은 정할 수 없다.
      expect(last(['15일까지']), isNull);
      // '1일 3회차'·'2일간'은 날짜가 아니다. 같은 항목의 앞 조각 날짜로 판단한다.
      expect(
        last([
          '2026. 11. 21.(토) / 11. 28.(토)',
          '1일 3회차 / 각 2시간',
          '10:00 ~ 12:00',
        ]),
        d(2026, 11, 28),
      );
      // 'N일간'은 앞 날짜부터 그 기간의 마지막 날이 끝이다.
      expect(last(['2026. 11. 7. ~ 2일간']), d(2026, 11, 8));
      expect(last(['11/7부터 2일간'], published: d(2026, 11, 1)), d(2026, 11, 8));
    });

    test('해를 넘기는 범위는 다음 해로 읽는다', () {
      // 같은 일정을 다시 적은 것은 해를 넘기지 않는다.
      expect(
        last(['2026. 10. 2.(금) ~ 10. 5.(월)', '10월 2일(금)부터 10월 5일(월)까지 4일간']),
        d(2026, 10, 5),
      );
      expect(
        last(['2026. 5. 14. ~ 6. 19.', '(5월) 14,15,21 / (6월) 7,8']),
        d(2026, 6, 30),
      );
      expect(last(['2026. 12. 28.~1. 5.']), d(2027, 1, 5));
      expect(last(['2026. 12. 28.~5일']), d(2027, 1, 5));
    });

    test('게시일로 정한 연도도 끝 날짜에서 해를 넘기고, 뒤 회차는 그 연도로 읽는다', () {
      expect(
        last(['12. 28.~1. 5., 1. 12.'], published: d(2026, 1, 1)),
        d(2027, 1, 12),
      );
    });

    test('조각 끝의 ~는 다음 조각의 첫 날짜를 끝으로 잇는다', () {
      expect(last(['2026. 12. 28.~', '5일까지']), d(2027, 1, 5));
    });

    test('주차 표현은 판단하지 않는다', () {
      expect(last(['2026년 12월 3주차']), isNull);
    });

    test('반복 일정에 끝 날짜가 없으면 판단하지 않는다', () {
      // '부터' 뒤 휴강 날짜는 끝 날짜가 아니다.
      expect(
        last(['11/23부터 매주 월요일(11/30 휴강)'], published: d(2026, 11, 1)),
        isNull,
      );
      expect(
        last(['12. 3. 매주(목) 오후 1시 30분'], published: d(2026, 11, 20)),
        isNull,
      );
      // 범위가 있으면 끝 날짜로 판단한다.
      expect(
        last(['2026. 11. 10. ~ 11.17.(매주 화, 총 2회) 오전 10시~12시']),
        d(2026, 11, 17),
      );
    });

    test('일정이 없고 신청 끝이 열려 있으면 판단하지 않는다', () {
      expect(
        last(
          [],
          application: ['11/24.(화) 9시 ~ 신청인원 마감시'],
          published: d(2026, 11, 20),
        ),
        isNull,
      );
      expect(last([], application: ['2026. 11. 2. ~ 선착순 마감 시까지']), isNull);
      // 일정 날짜가 있으면 그 일정이 끝난 뒤 숨긴다.
      expect(
        last(['2026. 11. 28.(토)'], application: ['선착순 마감 시까지']),
        d(2026, 11, 28),
      );
    });

    test('시작만 적힌 일정은 다음 날짜가 끝이 아니면 판단하지 않는다', () {
      // '부터' 뒤 날짜가 다른 일(선정 발표·사전 설명회)이면 끝을 알 수 없다.
      expect(
        last(['12/10부터 운영', '12/12 선정 발표'], published: d(2026, 11, 20)),
        isNull,
      );
      expect(
        last(['12월 10일부터(사전 설명회 12월 1일) 2주간'], published: d(2026, 11, 20)),
        isNull,
      );
      expect(last(['2026. 12. 1. 이후 개별 통보']), isNull);
      // 신청만 열린 채 끝나고 일정 날짜가 없으면 판단하지 않는다.
      expect(last([], application: ['2026. 11. 30.(월)부터']), isNull);
    });

    test('시각 범위의 ~는 뒤 날짜를 끝으로 만들지 않는다', () {
      expect(last(['2026. 11. 23.부터 매주 월요일 10:00~12:00 (11/30 휴강)']), isNull);
      expect(
        last(['2026. 12. 1.(화) 10:00 ~ 2026. 12. 5.(토) 18:00']),
        d(2026, 12, 5),
      );
    });

    test("날짜 뒤 마침표가 있어도 '까지'를 끝으로 읽는다", () {
      expect(last(['2026.12.28.부터 1.5.까지']), d(2027, 1, 5));
    });

    test('앞선 날짜보다 이른 연도 없는 회차는 해를 넘긴 것으로 본다', () {
      expect(
        last(['11월 28일, 12월 5일, 1월 9일'], published: d(2026, 11, 10)),
        d(2027, 1, 9),
      );
      // 게시일이 없으면 다음 해로 본다.
      expect(last(['2026. 11. 28., 12. 5., 1. 9.']), d(2027, 1, 9));
      // 게시일 기준으로 같은 해면 넘기지 않는다(사전 설명회가 본 일정보다 앞).
      expect(
        last(['12월 10일, 12월 1일 사전 설명회'], published: d(2026, 11, 20)),
        d(2026, 12, 10),
      );
    });

    test("'~' 뒤 숫자만 있는 끝은 앞 날짜가 월이면 달, 아니면 일로 읽는다", () {
      expect(last(['2026. 1. ~ 12.']), d(2026, 12, 31));
      expect(last(['2026. 6. ~ 7., 4주간, 2026. 8. ~ 12.']), d(2026, 12, 31));
      expect(last(['2026. 7. 17.(금) ~ 18.(토) 17:00-21:00']), d(2026, 7, 18));
      expect(
        last(['2026. 10. 23.(금) ~ 25.(일), 3일간, 10.24.~25.']),
        d(2026, 10, 25),
      );
      // 끝이 열린 일정은 판단하지 않는다.
      expect(last(['2026. 11. 17.(수) ~ 소진 시']), isNull);
      expect(last(['2026. 12. 14.(월) ~']), isNull);
    });

    test("'일' 뒤의 '부터'도 시작으로 읽는다", () {
      expect(
        last(['2026년 12월 10일부터 운영, 12월 12일 선정 발표'], published: d(2026, 11, 20)),
        isNull,
      );
      expect(last(['2025년 8월 1일부터']), isNull);
      expect(
        last([
          '2026년 12월 10일부터(사전 설명회 12월 1일) 2주간',
        ], published: d(2026, 11, 20)),
        isNull,
      );
    });

    test('앞 날짜보다 이른 연도 없는 회차는 앞에 지난 회차가 있어도 해를 넘긴다', () {
      expect(last(['2026. 1. 1., 11월 28일, 12월 5일, 1월 9일']), d(2027, 1, 9));
    });

    test("'이후' 이어지는 일정과 '익년' 같은 연도 수식어는 판단하지 않는다", () {
      expect(last(['2026.11.1.~8. 시범 운영, 이후 매주 일요일 정규 운영']), isNull);
      expect(
        last(['2026.12.28. 오전 10시 ~ 익년 1월 5일'], published: d(2026, 1, 1)),
        isNull,
      );
    });

    test('시각의 시는 날짜의 일로 읽지 않는다', () {
      expect(last(['2026.1.~12. 10:00~17:00']), d(2026, 12, 31));
      expect(last(['2026. 12. 3. 14:00 ~ 12. 5. 10:00']), d(2026, 12, 5));
      // 시각 끝의 숫자를 뒤 날짜와 묶지 않는다(운영 공지 원문).
      expect(
        last(['2026. 4. 3.(금) 14:00~20:30 / 4. 4.(토) 10:00~20:30']),
        d(2026, 4, 4),
      );
      expect(
        last(['2026.12.3. 14:00:00~20:30:00 / 12.5. 10:00:00']),
        d(2026, 12, 5),
      );
      // 콜론 뒤를 띄어 쓴 시각도 시각이다.
      expect(last(['2026.1.~12. 10: 00~17:00']), d(2026, 12, 31));
      expect(
        last(['2026-11-28 사전 설명회', '2026-12-15: 2차 본 행사']),
        d(2026, 12, 15),
      );
      // 날짜와 '까지' 사이의 시각을 건너 끝으로 읽는다.
      expect(
        last([
          '2026.12.28. 오전 10:00부터 1.5. 오후 6:00까지',
        ], published: d(2026, 1, 1)),
        d(2027, 1, 5),
      );
      expect(last(['2026. 12. 1.부터 12. 5. 오후 6시까지']), d(2026, 12, 5));
      // 날짜 뒤 구분용 콜론은 시각이 아니다.
      expect(last(['2026-11-28 사전 설명회', '2026-12-15: 본 행사']), d(2026, 12, 15));
    });

    test('기간은 달·해 경계를 넘긴다', () {
      expect(last(['2026. 11. 30. ~ 2일간']), d(2026, 12, 1));
      expect(last(['2026. 12. 31. ~ 2일간']), d(2027, 1, 1));
    });

    // 계약(contracts/citizen-attachment-evidence.md)의 '지난 소식 숨김' 시험. 기대값은 실제로 돌려 확인했다.
    test('남풍저수지: 시설 사용 기간은 지난 소식 계산에 넣지 않는다', () {
      const period = '2026. 11. 28. ~ 2026. 12. 12. (14일간)';
      expect(last(const [], application: [period]), d(2026, 12, 12));
      // other_periods 값이 진행 일정에 섞이면 2031년까지 남는다(분리하는 이유).
      expect(
        last(['사용개시일로부터 2031년 12월 31일까지'], application: [period]),
        d(2031, 12, 31),
      );
    });

    test('남풍저수지 계약 예시는 2026-12-12까지 보이고 12-13부터 숨는다', () async {
      final detail = fixture('citizen-attachment-namphung.json');
      // other_periods(2031-12-31까지)가 실린 목록 응답 그대로 앱의 숨김 판단을 돌린다.
      final list = listFromDetail(detail);
      expect(
        ((list['data'] as Map)['notices'] as List).single['other_periods'],
        isNotEmpty,
      );
      final fallback = FakeBrowser();
      final browser = FakeBrowser()
        ..responder = (url, method, body) async =>
            url.endsWith('/citizen/notices')
            ? HttpResult(200, jsonEncode(list))
            : fallback.request(url, method: method, body: body);
      final clock = appClock;
      addTearDown(() => appClock = clock);
      final state = AppState(prototype(), browser, mode: 'api');
      await state.reload();
      final notice = state.items.single;
      expect(notice.lastDate, d(2026, 12, 12));
      // 한국 시각 12월 12일 23:59까지 보이고, 13일 0시부터 숨는다.
      appClock = () => DateTime.utc(2026, 12, 12, 14, 59);
      expect(state.current, [notice]);
      appClock = () => DateTime.utc(2026, 12, 12, 15);
      expect(state.current, isEmpty);
    });

    test("'12월 12.8.(화)'(실제 12월 8일)는 늦게 읽혀도 일찍 숨기지 않는다", () {
      expect(
        last([
          '12월 12.8.(화),10:00~12:00',
        ], published: d(2026, 11, 30))!.isBefore(d(2026, 12, 8)),
        isFalse,
      );
    });
  });
}
