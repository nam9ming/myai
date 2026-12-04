import 'package:flutter_test/flutter_test.dart';
import 'package:yeogi_it/data/dates.dart';

DateTime d(int y, int m, int day) => DateTime.utc(y, m, day);

void main() {
  // 운영 공개본의 실제 원문 표현을 그대로 쓴다.
  group('지난 소식 판단용 마지막 날짜', () {
    test('연도가 있는 날짜는 그대로 읽는다', () {
      expect(citizenLastDate(['2026-12-03', '14:00 ~ 17:00']), d(2026, 12, 3));
      expect(
        citizenLastDate(['10월 1일(목) 16:00부터', '2026. 10. 1.(목) 20:00 ~ 22:00']),
        d(2026, 10, 1),
      );
      expect(citizenLastDate(['2026년 11월 30일까지']), d(2026, 11, 30));
      expect(citizenLastDate(['26년 12월 3일(목)']), d(2026, 12, 3));
    });

    test('범위의 끝이 월·일만 있으면 앞의 연도를 쓴다', () {
      expect(
        citizenLastDate(['’26. 11. 19.(목) ~ 11. 25.(수)']),
        d(2026, 11, 25),
      );
    });

    test('월만 있으면 그 달 말일, 연도·월 범위는 끝 달 말일', () {
      final published = d(2026, 11, 20);
      expect(
        citizenLastDate([
          '11/24.(화) 9시 ~ 신청인원 마감시',
          '11/23.(월) 9시~18시',
          '12월',
        ], published: published),
        d(2026, 12, 31),
      );
      expect(citizenLastDate(['26년 12월 ~ 27년 3월']), d(2027, 3, 31));
      expect(
        citizenLastDate([
          '7월~8월 / 2개월 수요일~일요일 12:00~20:00',
        ], published: d(2026, 6, 1)),
        d(2026, 8, 31),
      );
      // '12월 12.8.(화)'(실제 12월 8일)는 12월 12일로 읽힌다. 실제보다 늦게 읽혀 일찍 숨기지는 않는다.
      expect(
        citizenLastDate([
          '12월 12.8.(화),10:00~12:00',
        ], published: d(2026, 11, 30))!.isBefore(d(2026, 12, 8)),
        isFalse,
      );
    });

    test('연도 없는 월·일은 게시일로 연도를 정하고, 많이 앞서면 다음 해로 본다', () {
      expect(
        citizenLastDate(['11월21일(토), 15:00~18:00'], published: d(2026, 11, 10)),
        d(2026, 11, 21),
      );
      expect(
        citizenLastDate(['10월 2일 오후 3시부터 9시까지'], published: d(2026, 9, 20)),
        d(2026, 10, 2),
      );
      expect(
        citizenLastDate(['1월 5일(화)'], published: d(2026, 12, 20)),
        d(2027, 1, 5),
      );
      // 게시일이 없으면 연도를 정할 수 없어 판단하지 않는다.
      expect(citizenLastDate(['10월 2일']), isNull);
    });

    test('붙여 쓴 날짜와 끝 없는 기간(99991231)을 읽는다', () {
      expect(citizenLastDate(['20130101 99991231 월']), d(9999, 12, 31));
      expect(citizenLastDate(['20240329']), d(2024, 3, 29));
    });

    test('날짜가 없거나 없는 날이면 판단하지 않는다', () {
      expect(citizenLastDate(['접수 기간을 연장하오니']), isNull);
      expect(citizenLastDate([]), isNull);
      expect(citizenLastDate(['2026. 2. 30.']), isNull);
      // 시각(16:00)이나 전화번호는 날짜로 읽지 않는다.
      expect(citizenLastDate(['16:00~22:00', '031-678-2114']), isNull);
    });
  });
}
