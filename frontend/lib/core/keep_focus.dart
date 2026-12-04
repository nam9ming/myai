import 'package:material_ui/material_ui.dart';

/// 누르면 결과를 기다리는 동안 사라지는 버튼(다시 시도 등)의 초점을 지킨다.
/// [area]는 바뀌는 구역을 감싼 `Focus(skipTraversal: true)` 아래의 context다.
/// 기다리는 동안 초점을 그 구역에 두어 페이지 맨 위로 떨어지지 않게 하고,
/// 결과가 그려지면 구역 안 첫 초점 대상(다시 시도·받은 결과)으로 옮긴다.
Future<void> keepFocus(BuildContext area, Future<void> work) async {
  final section = Focus.of(area)..requestFocus();
  try {
    await work;
  } catch (_) {
    // 실패 안내는 구역이 직접 그린다. 여기서는 초점만 옮긴다.
  }
  // 결과는 다음 프레임에 그려진다. FutureBuilder는 이미 끝난 future도 구독한 다음 프레임에 그리므로 두 번 기다린다.
  await WidgetsBinding.instance.endOfFrame;
  await WidgetsBinding.instance.endOfFrame;
  // 그 사이 사용자가 초점을 옮겼거나 구역이 사라졌으면 그대로 둔다.
  if (section.hasPrimaryFocus)
    section.traversalDescendants.firstOrNull?.requestFocus();
}
