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

CitizenDeadline? due(List<String> application, {DateTime? published}) =>
    citizenDeadline(application: application, published: published);

/// 기대값: 마감(시각을 주면 명시된 마감 시각)과 시작(from을 주면 명시된 시작 시각).
/// unsure면 원문에 접수 시각이 있지만 마감 시각으로 확정하지 못한 것이다.
CitizenDeadline until(
  DateTime end, {
  DateTime? start,
  int? hour,
  int minute = 0,
  Duration from = Duration.zero,
  bool unsure = false,
}) => (
  end: hour == null ? end : end.add(Duration(hours: hour, minutes: minute)),
  timed: hour != null,
  start: start?.add(from),
  timeUnsure: unsure,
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

  // 신청 마감은 근거가 분명한 종료일만 읽는다. 불확실하면 null(집계 제외, 화면에는 원문).
  group('신청 마감', () {
    test('범위의 끝과 명시된 시작일을 읽는다', () {
      final range = until(d(2026, 12, 6), start: d(2026, 11, 20));
      expect(due(['2026. 11. 20.(금) ~ 12. 6.(일)']), range);
      expect(due(['2026년 11월 20일(금) ~ 12월 6일(일)']), range);
      expect(
        due(['2026-02-01 ~ 2026-12-31']),
        until(d(2026, 12, 31), start: d(2026, 2, 1)),
      );
      expect(
        due(['’26. 11. 19.(목) ~ 11. 25.(수)']),
        until(d(2026, 11, 25), start: d(2026, 11, 19)),
      );
      expect(
        due(['26. 10. 12. ~ 2026. 12. 15.까지']),
        until(d(2026, 12, 15), start: d(2026, 10, 12)),
      );
      // '~' 없이 '부터 … 까지'로 적은 범위.
      expect(
        due(['10월 2일부터 10월 5일까지'], published: d(2026, 9, 20)),
        until(d(2026, 10, 5), start: d(2026, 10, 2)),
      );
    });

    test('끝만 표시된 날짜는 시작일 없이 읽는다', () {
      expect(due(['2026. 9. 4.(금)까지']), until(d(2026, 9, 4)));
      expect(
        due([
          '~2026. 11. 27.(금) 18:00까지',
          '접수 마감일 신청분까지 인정',
          '접수 마감일 우체국 접수 마감일 협회 송달 완료 건까지 인정',
        ]),
        until(d(2026, 11, 27), hour: 18),
      );
    });

    test('마감 시각은 끝 날짜 바로 뒤에 적힌 것만 쓴다', () {
      expect(
        due(['2026-11-20 10:00 ~ 2026-12-06 23:50']),
        until(
          d(2026, 12, 6),
          start: d(2026, 11, 20),
          from: const Duration(hours: 10),
          hour: 23,
          minute: 50,
        ),
      );
      expect(
        due(['2026. 10. 1.(목) 13시 ~ 10. 16.(금) 18시']),
        until(
          d(2026, 10, 16),
          start: d(2026, 10, 1),
          from: const Duration(hours: 13),
          hour: 18,
        ),
      );
      // 접수 시간대가 붙으면 그 끝이 마감일의 마감 시각이다.
      expect(
        due(['2026. 12. 8.(화) ~ 12. 14.(월) 09:00~17:00']),
        until(d(2026, 12, 14), start: d(2026, 12, 8), hour: 17),
      );
      expect(
        due(['2026 .8. 3.(월) ~ 8. 5.(수) 09:00 ~18:00', '점심시간12:00~13:00 제외']),
        until(d(2026, 8, 5), start: d(2026, 8, 3), hour: 18),
      );
      expect(
        due(['2026.11.10. ~ 12. 02. 18:00까지']),
        until(d(2026, 12, 2), start: d(2026, 11, 10), hour: 18),
      );
      expect(
        due(['2026. 11. 30.(월) ~ 12. 4.(금) 오후 6시 30분까지']),
        until(d(2026, 12, 4), start: d(2026, 11, 30), hour: 18, minute: 30),
      );
      // 다른 항목에 따로 적힌 접수 시간은 마감 시각으로 쓰지 않는다. 대신 마감 시각을 확정하지 못했다고 알린다
      // (마감일 저녁에도 자정까지 받는 것처럼 보이지 않게).
      expect(
        due([
          '2026. 12. 1.(화) ~ 2026. 12. 3.(목)',
          '평일 09:00-18:00, 점심시간 12:00-13:00 제외',
        ]),
        until(d(2026, 12, 3), start: d(2026, 12, 1), unsure: true),
      );
      // '까지' 뒤에 다른 시각이 더 적혀 있어도 '까지'가 붙은 시각이 마감 시각이다.
      expect(
        due(['2026. 11. 9.(월) ~ 11. 16.(월) 18:00까지 (마감일 18:00 도착분 유효)']),
        until(d(2026, 11, 16), start: d(2026, 11, 9), hour: 18),
      );
      // 접수 시간대를 '부터 … 까지'로 적어도 그 끝이 마감 시각이다.
      expect(
        due(['2026. 12. 1.(화) ~ 12. 4.(금) 09:00부터 18:00까지']),
        until(d(2026, 12, 4), start: d(2026, 12, 1), hour: 18),
      );
      // 어느 시각이 마감인지 분명하지 않으면 시각 없이 날짜만 쓰고(일찍 접수 종료로 보이지 않게)
      // 마감 시각을 확정하지 못했다고 알린다.
      for (final hours in ['09:00~12:00, 13:00~18:00', '9시부터']) {
        expect(
          due(['2026. 12. 1.(화) ~ 12. 4.(금) $hours']),
          until(d(2026, 12, 4), start: d(2026, 12, 1), unsure: true),
          reason: hours,
        );
      }
      // 24:00은 그날 끝이라 날짜만 쓴다(마감 시각은 확정된 것이다).
      expect(
        due(['2026. 6. 26.(금) ~ 8. 23.(일) 24:00']),
        until(d(2026, 8, 23), start: d(2026, 6, 26)),
      );
      // 0시 마감은 그날 시작인지 끝인지 알 수 없다.
      expect(due(['2026-08-20 00:00 ~ 2026-12-04 00:00']), isNull);
    });

    test('같은 기간을 다시 적은 항목은 하나로 읽는다', () {
      expect(
        due([
          '2026-11-18 00:00 ~ 2026-12-02 23:50',
          '2026. 11. 18.(수) ~ 12. 2.(수)',
        ]),
        until(d(2026, 12, 2), start: d(2026, 11, 18), hour: 23, minute: 50),
      );
      // 한쪽에만 시각이 있으면 시각까지 적힌 시작·마감을 남긴다.
      for (final texts in [
        ['2026. 11. 20.(금) ~ 12. 6.(일)', '2026-11-20 10:00 ~ 2026-12-06 23:50'],
        ['2026-11-20 10:00 ~ 2026-12-06 23:50', '2026. 11. 20.(금) ~ 12. 6.(일)'],
      ]) {
        expect(
          due(texts),
          until(
            d(2026, 12, 6),
            start: d(2026, 11, 20),
            from: const Duration(hours: 10),
            hour: 23,
            minute: 50,
          ),
        );
      }
    });

    test('시작 시각은 시작 날짜 바로 뒤에 적힌 것만 읽는다', () {
      const nine = Duration(hours: 9);
      // 운영 원문: 경계선 지능인 평생교육 프로그램 공고.
      expect(
        due(['2026. 12. 1.(화) 09:00 ~ 2026. 12. 10.(목) 18:00까지']),
        until(d(2026, 12, 10), start: d(2026, 12, 1), from: nine, hour: 18),
      );
      expect(
        due(['2026. 11. 9.(월) 오전 9시부터 ~ 11. 20.(금)']),
        until(d(2026, 11, 20), start: d(2026, 11, 9), from: nine),
      );
      expect(
        due(['2026. 12. 1.(화) 오후 2시 30분부터 12. 5.(토) 18시까지']),
        until(
          d(2026, 12, 5),
          start: d(2026, 12, 1),
          from: const Duration(hours: 14, minutes: 30),
          hour: 18,
        ),
      );
      // 끝 날짜 뒤의 접수 시간대는 시작 시각으로 쓰지 않는다(시작일 0시부터로 둔다).
      expect(
        due(['2026. 12. 8.(화) ~ 12. 14.(월) 09:00~17:00'])!.start,
        d(2026, 12, 8),
      );
      // 오전·오후 없는 1~8시 시작은 읽지 않는다(시작일만 쓴다).
      expect(
        due(['2026. 12. 1.(화) 2시부터 ~ 12. 5.(토) 18:00까지'])!.start,
        d(2026, 12, 1),
      );
    });

    test("'N시간'과 오전·오후 없는 1~8시는 마감 시각으로 읽지 않는다", () {
      // 새벽 마감으로 읽으면 마지막 날 아침부터 '접수 종료'가 되어 신청을 놓친다.
      final day = d(2026, 12, 10), first = d(2026, 12, 1);
      // 'N시간'은 시각이 아니다.
      for (final tail in ['2시간 전까지 취소 가능', '3시간 과정']) {
        expect(
          due(['2026. 12. 1.(화) ~ 12. 10.(목) $tail']),
          until(day, start: first),
          reason: tail,
        );
      }
      // 새벽인지 오후인지 모르는 시각은 날짜만 쓰고 마감 시각을 확정하지 못했다고 알린다.
      for (final tail in ['9시~6시', '4시 마감', '5:30까지', '오후 1시 30분 ~ 5시']) {
        expect(
          due(['2026. 12. 1.(화) ~ 12. 10.(목) $tail']),
          until(day, start: first, unsure: true),
          reason: tail,
        );
      }
      expect(due(['2026. 12. 10.(목) 5시까지']), until(day, unsure: true));
      expect(
        due(['2026. 12. 1.(화) 오전 9시 ~ 12. 10.(목) 6시']),
        until(day, start: first, from: const Duration(hours: 9), unsure: true),
      );
      // 오전·오후가 있거나 9시 이후, 0을 채운 24시간 표기는 그대로 읽는다.
      for (final (tail, hour) in [
        ('18시까지', 18),
        ('오후 6시까지', 18),
        ('09:00 ~ 18:00', 18),
        ('9시~18시', 18),
        ('오전 6시까지', 6),
        ('06:00까지', 6),
        ('10시까지', 10),
      ]) {
        expect(
          due(['2026. 12. 1.(화) ~ 12. 10.(목) $tail']),
          until(day, start: first, hour: hour),
          reason: tail,
        );
      }
    });

    test('신청 기간이 아닌 날짜가 섞이면 읽지 않는다', () {
      final at = d(2026, 11, 27);
      // 결과 발표일을 신청 마감으로 읽지 않는다(신청 종료일은 원문에 없다).
      expect(
        citizenDeadlineOrReason(
          application: ['2026년 12월 1일부터 접수, 결과 발표는 12월 11일까지'],
          published: at,
        ),
        '신청이 아닌 날짜(발표·통보)',
      );
      expect(due(['결과 발표는 2026. 12. 11.(금)까지']), isNull);
      expect(due(['합격자 통보 2026. 12. 1. ~ 12. 5.']), isNull);
      // '부터 … 까지' 사이에 다른 글이 있으면 뒤 날짜가 무엇의 날짜인지 모른다.
      expect(
        citizenDeadlineOrReason(
          application: ['12월 1일부터 접수, 개강 12월 11일까지'],
          published: at,
        ),
        '시작과 끝 사이에 다른 글',
      );
      expect(due(['2026. 12. 1.(화)부터 접수', '수강료 납부 12. 11.(금)까지']), isNull);
      // 사이에 요일·시각만 있으면 같은 접수 구간이다.
      expect(
        due(['12월 1일(화) 9시부터 12월 5일(토) 18시까지'], published: at),
        until(
          d(2026, 12, 5),
          start: d(2026, 12, 1),
          from: const Duration(hours: 9),
          hour: 18,
        ),
      );
      expect(
        due(['2026. 12. 1.(화)부터', '12. 5.(토)까지']),
        until(d(2026, 12, 5), start: d(2026, 12, 1)),
      );
    });

    test("'시 반'은 30분으로 읽고, 시각 뒤에 읽지 못한 표현이 있으면 마감 시각을 확정하지 않는다", () {
      expect(
        due(['2026년 12월 1일 ~ 12월 8일 오후 5시 반까지']),
        until(d(2026, 12, 8), start: d(2026, 12, 1), hour: 17, minute: 30),
      );
      expect(
        due(['2026. 12. 8.(화) 17시 반까지']),
        until(d(2026, 12, 8), hour: 17, minute: 30),
      );
      // 시작 시각의 '반'도 30분이다.
      expect(
        due(['2026. 12. 1.(화) 오전 9시 반부터 12. 8.(화) 오후 5시까지']),
        until(
          d(2026, 12, 8),
          start: d(2026, 12, 1),
          from: const Duration(hours: 9, minutes: 30),
          hour: 17,
        ),
      );
      for (final text in [
        '2026. 12. 8.(화) 오후 5시 반경까지',
        '2026. 12. 8.(화) 17시 30까지',
        '2026. 12. 8.(화) 오후 6시경까지',
      ]) {
        expect(due([text]), until(d(2026, 12, 8), unsure: true), reason: text);
      }
      // '반드시'는 시각이 아니다.
      expect(
        due(['2026. 12. 8.(화) 18:00까지 반드시 제출']),
        until(d(2026, 12, 8), hour: 18),
      );
    });

    test('열린 끝은 읽지 않는다', () {
      for (final text in [
        '2026년 11월 17일(화) 오전 10시 ~ 모집 마감 시',
        '2026. 11. 18.(수)부터 충원 시까지',
        '2026. 9. 22.(화) ~ 선착순 마감',
        '10. 26.(월) 9시~ 신청인원 마감시',
        '현재 ~ 충원시까지',
        '교육기간 중 상시',
      ]) {
        expect(due([text], published: d(2026, 10, 20)), isNull, reason: text);
      }
      // 끝이 적힌 범위가 함께 있어도 열린 끝이 섞이면 읽지 않는다.
      expect(due(['반기별 신청접수(예산 소진시 까지)', '2023-04-10 ~ 2023-05-08']), isNull);
      expect(
        citizenDeadlineOrReason(application: ['선착순 마감 시까지']),
        startsWith('열린 끝'),
      );
    });

    test('시작만 있거나 끝 표시가 없으면 읽지 않는다', () {
      for (final text in [
        '2026. 11. 9.(월) 오전 9시부터',
        '2026-10-28 14:00 ~',
        '2026. 11. 30.(월)부터 ~',
        '11월 26일(목) 12:00부터',
        '10.28.(수) 14시',
        '교육 당일',
        '12:30',
      ]) {
        expect(due([text], published: d(2026, 11, 27)), isNull, reason: text);
      }
      // 한계: 요일을 괄호 없이 쓴 '까지'는 끝 표시로 읽지 못한다(운영 3건, 모두 제외).
      expect(
        due(['10.28.(수) 14시', '11.11. 수요일 까지'], published: d(2026, 10, 23)),
        isNull,
      );
    });

    test('서로 다른 회차나 다른 날짜가 섞이면 읽지 않는다', () {
      expect(
        due(['2026. 11. 2.(월) ~ 11. 6.(금)', '2026. 11. 16.(월) ~ 11. 20.(금)']),
        isNull,
      );
      expect(
        due([
          '11.20일(09:00부터) ~ 22일(18:00까지)',
          '11.25일(09:00부터) ~ 27일(18:00까지)',
          '11.30일(09:00부터) ~',
        ], published: d(2026, 11, 15)),
        isNull,
      );
      // 범위 밖에 끝 표시 없는 날짜가 따로 있으면 무엇의 날짜인지 모른다.
      expect(
        due(['2026-11-24 09:00 ~ 2026-12-02 17:00', '2026. 11. 23.(월)']),
        isNull,
      );
    });

    test('연도·날을 확정할 수 없으면 읽지 않는다', () {
      // 연도 없는 월·일은 원문 게시일이 있을 때만 연도를 정한다.
      expect(due(['11/4~ 11/18 까지']), isNull);
      expect(
        due(['11/4~ 11/18 까지'], published: d(2026, 11, 4)),
        until(d(2026, 11, 18), start: d(2026, 11, 4)),
      );
      // 일 없이 월만 있는 기간.
      expect(due(['26년 12월 ~ 27년 3월']), isNull);
      expect(
        due([
          '1분기(1월 ~ 3월)',
          '2023-01-01 ~ 2023-03-31',
        ], published: d(2023, 7, 22)),
        isNull,
      );
      expect(due(['2026. 11. 30.(월) ~ 2026. 12.. 1.(화)[2일간]']), isNull);
      // 주차·연도 수식어, 날짜에 기대는 기간.
      expect(due(['12월 2주차 금요일까지'], published: d(2026, 11, 20)), isNull);
      expect(due(['2026. 12. 1. ~ 익년 1. 15.까지']), isNull);
      expect(due(['공람기간 시작일 부터 공람기간이 끝난 후 7일 이내(2027년 01월 20일까지)']), isNull);
      // 'N일간'으로 계산한 끝은 명시된 종료일이 아니다.
      expect(due(['2026. 12. 1.(화)부터 5일간']), isNull);
    });

    test('날짜와 요일이 어긋나면 읽지 않는다', () {
      // 2026-09-01은 화요일이다.
      expect(due(['2026. 9. 1.(수) ~ 9. 30.(수)']), isNull);
      // 게시일로 정한 2026-06-27은 토요일이다(연도를 잘못 정했을 수 있다).
      expect(due(['6월 27일(월)까지'], published: d(2026, 7, 2)), isNull);
      expect(
        due(['6월 27일(토)까지'], published: d(2026, 7, 2)),
        until(d(2026, 6, 27)),
      );
    });

    test('연도 없는 월·일은 게시일 가까운 해로만 읽는다', () {
      // 지난 소식 판정처럼 60일 넘게 앞선 날짜를 다음 해로 넘기면 마감이 1년 늦어진다.
      expect(
        citizenDeadlineOrReason(
          application: ['2026년 상반기 신청: 6월 1일~6월 30일까지'],
          published: d(2026, 12, 1),
        ),
        '연도를 정할 수 없거나 앞 날짜 없는 일',
      );
      expect(due(['6월 1일~6월 30일까지'], published: d(2026, 12, 1)), isNull);
      expect(due(['1월 5일까지'], published: d(2026, 11, 20)), isNull);
      // 1월 초 공지의 '12월 28일'은 지난해 말일 수 있다(그해로 읽으면 끝이 다다음 해가 된다).
      expect(due(['12월 28일~1월 5일까지'], published: d(2027, 1, 2)), isNull);
      // 원문이 연도를 따로 밝혔으면 그 연도로 읽는다(게시일 가까운 해일 때).
      expect(
        due(['2027년 상반기 신청: 1월 5일~1월 31일까지'], published: d(2026, 12, 20)),
        until(d(2027, 1, 31), start: d(2027, 1, 5)),
      );
      expect(
        due(['2026년 상반기 신청: 6월 1일~6월 30일까지']),
        until(d(2026, 6, 30), start: d(2026, 6, 1)),
      );
      // 밝힌 연도로 읽은 날짜가 게시일에서 멀 때, 그 연도가 지난해 실적·소득 기준처럼 읽은 연도보다 이르면 게시일의 연도다.
      // 더 늦은 연도('2027년 사업 신청')는 접수 기간의 연도일 수 있어 앞당겨 읽지 않는다(바로 아래 시험).
      expect(
        due(['11/4~ 11/18 까지', '2025년 소득 기준'], published: d(2026, 11, 4)),
        until(d(2026, 11, 18), start: d(2026, 11, 4)),
      );
      // 두 해가 적혀 있으면 어느 해인지 모른다.
      expect(due(['2026년·2027년 공통: 6월 1일~6월 30일까지']), isNull);
      // 게시일 앞뒤 가까운 날짜는 게시일의 연도다(시작일은 게시일보다 조금 앞설 수 있다).
      expect(
        due(['11월 20일~12월 10일까지'], published: d(2026, 12, 1)),
        until(d(2026, 12, 10), start: d(2026, 11, 20)),
      );
    });

    test('접수 기간에 붙은 연도는 게시 연도로 바꾸지 않고, 걸리는 곳이 불분명하면 판정을 미룬다', () {
      final at = d(2026, 11, 25);
      // 원문이 접수 기간 자체의 연도를 밝혔으면 그 연도다(게시일에서 멀어도 앞당기지 않는다).
      for (final text in [
        '접수 기간(2027년): 12월 1일~12월 10일까지',
        '신청기간 (2027년) 12. 1.~12. 10.까지',
        '모집 기간: 2027년, 12월 1일~12월 10일까지',
      ]) {
        expect(
          due([text], published: at),
          until(d(2027, 12, 10), start: d(2027, 12, 1)),
          reason: text,
        );
        expect(last([], application: [text], published: at), d(2027, 12, 10));
      }
      // 연도가 사업명에 걸리는지 접수 기간에 걸리는지 모르면 마감도 숨김 판정도 하지 않는다.
      for (final text in [
        '2027년 사업 신청: 12월 1일~12월 10일까지',
        '2027년 신청 기간: 12월 1일~12월 10일까지',
      ]) {
        expect(due([text], published: at), isNull, reason: text);
        expect(
          citizenDeadlineOrReason(application: [text], published: at),
          '연도를 정할 수 없거나 앞 날짜 없는 일',
        );
        expect(last([], application: [text], published: at), isNull);
      }
      // 연도가 따로 적힌 조각에 있어도 같은 항목이면 같다.
      expect(due(['2027년 사업', '12월 1일~12월 10일까지'], published: at), isNull);
      // 날짜에 연도가 적혀 있으면 따로 적힌 연도와 상관없이 그 날짜다.
      expect(
        due(['2027년 사업 신청: 2026. 12. 1.~12. 10.까지'], published: at),
        until(d(2026, 12, 10), start: d(2026, 12, 1)),
      );
      // 따로 적힌 연도가 읽은 연도보다 이르면(지난해 소득 기준) 접수 기간을 앞당길 일이 없다.
      expect(
        last(
          [],
          application: ['11/4~ 11/18 까지', '2025년 소득 기준'],
          published: d(2026, 11, 4),
        ),
        d(2026, 11, 18),
      );
      // 진행 일정도 같다: 사업 연도인지 일정 연도인지 모르면 숨기지 않는다.
      expect(last(['2027년 정기 공연: 12월 5일'], published: at), isNull);
      expect(
        last(['2027년 상반기 강좌: 3월 2일~6월 30일'], published: at),
        d(2027, 6, 30),
      );
    });

    test('콜론 뒤 연도는 바로 뒤에 구분자가 있을 때만 접수 기간의 연도로 본다', () {
      final at = d(2026, 11, 25);
      // '2025년'은 소득 기준의 연도다. 기간은 게시일 가까운 해로 읽는다(읽은 해보다 이른 연도는 기간을 앞당기지 않는다).
      const income = '신청 기간: 2025년 소득 기준 충족자 대상, 12월 1일~12월 10일까지';
      expect(
        due([income], published: at),
        until(d(2026, 12, 10), start: d(2026, 12, 1)),
      );
      expect(last([], application: [income], published: at), d(2026, 12, 10));
      // 연도 바로 뒤에 구분자(쉼표·쌍점·빗금·닫는 괄호, 조각의 끝)가 있으면 기간의 연도다.
      for (final texts in [
        ['모집 기간: 2027년, 12월 1일~12월 10일까지'],
        ['접수 기간: 2027년 / 12월 1일~12월 10일까지'],
        ['신청 기간: 2027년', '12월 1일~12월 10일까지'],
      ]) {
        expect(
          due(texts, published: at),
          until(d(2027, 12, 10), start: d(2027, 12, 1)),
          reason: '$texts',
        );
        expect(last([], application: texts, published: at), d(2027, 12, 10));
      }
    });

    test("'반' 뒤 문장 끝 마침표는 시각의 끝이고, '전후'는 마감 시각을 확정하지 않는다", () {
      expect(
        due(['2026년 12월 1일 ~ 12월 8일 오후 5시 반.']),
        until(d(2026, 12, 8), start: d(2026, 12, 1), hour: 17, minute: 30),
      );
      expect(
        due(['2026년 12월 1일 ~ 12월 8일 오후 5시 반 전후']),
        until(d(2026, 12, 8), start: d(2026, 12, 1), unsure: true),
      );
      expect(
        due(['2026. 12. 8.(화) 18:00 전후까지']),
        until(d(2026, 12, 8), unsure: true),
      );
    });

    test('해를 넘기는 기간은 다음 해로 읽고, 거의 한 해가 되면 읽지 않는다', () {
      expect(
        due(['12. 28.(월) ~ 1. 5.(화)'], published: d(2026, 12, 20)),
        until(d(2027, 1, 5), start: d(2026, 12, 28)),
      );
      expect(
        due(['2026. 12. 21.(월) ~ 2027. 1. 8.(금) 18:00까지']),
        until(d(2027, 1, 8), start: d(2026, 12, 21), hour: 18),
      );
      expect(
        due(['2026. 12. 31.(목) 18:00까지']),
        until(d(2026, 12, 31), hour: 18),
      );
      // 연도 없는 끝이 시작보다 일러 다음 해가 됐는데 300일 넘게 벌어지면 원문 오타일 수 있다.
      expect(due(['11. 2. ~ 10. 25.'], published: d(2026, 11, 1)), isNull);
      // 같은 해 안의 긴 기간과 연도를 적은 긴 기간은 그대로 읽는다.
      expect(
        due(['2026. 1. 5. ~ 12. 31.']),
        until(d(2026, 12, 31), start: d(2026, 1, 5)),
      );
      expect(due(['2026. 12. 10. ~ 2026. 12. 1.']), isNull);
    });
  });
}
