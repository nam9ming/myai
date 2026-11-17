"""100개 시나리오의 무결성 검사·열람용 내보내기·실행 보고서. 외부 의존성 없음."""

import argparse
import copy
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSERTIONS = {
    'text', 'absent', 'ids', 'first_ids', 'attribute', 'storage', 'overflow',
    'focus', 'url', 'count', 'no_coordinates', 'external_safe', 'image_alt',
    'dialog_closed',
}
ACTIONS = ASSERTIONS | {
    'open', 'click', 'fill', 'select', 'check', 'reload', 'key', 'focus_element', 'new_tab',
}


def validate(data):
    cases = data['scenarios']
    assert len(cases) == 100, '총수는 100이어야 한다'
    assert [c['id'] for c in cases] == [f'S{i:03}' for i in range(1, 101)], 'ID 순서·고유성'
    assert len({c['persona_id'] for c in cases}) == 100, '가상 관점 ID 중복'
    assert len({c['goal'] for c in cases}) == 100, '목적 중복'
    cores = {c['id'] for c in cases if c['role'] == 'core_draft'}
    assert cores == {'S001', 'S011', 'S021'}, '핵심 초안 3개'
    signatures = set()
    for case in cases:
        assert case['author'] == 'AI', '사람 작성 원본이 없으므로 AI 표기 유지'
        assert case['core_id'] in cores, '원본 핵심 ID 누락'
        assert case['parent_id'] == (None if case['id'] in cores else case['core_id']), '부모 관계'
        assert case['persona'] and case['goal'] and case['expected'], '조건·기대 결과 누락'
        assert case['automation'] in {'automated', 'unsupported', 'blocked', 'manual'}, '실행 구분'
        assert case['human_review'] == 'pending', '사람 검토를 자동 완료하지 않음'
        if case['automation'] == 'automated':
            assert any(s['action'] in ASSERTIONS for s in case['steps']), '검증 단언 없는 자동 항목'
            signature = json.dumps([case['setup'], case['steps']], sort_keys=True, ensure_ascii=False)
            assert signature not in signatures, '실행 내용이 완전히 같은 항목'
            signatures.add(signature)
        else:
            assert case['reason'], '미실행 이유 누락'
        assert all(s['action'] in ACTIONS for s in case['steps']), '지원하지 않는 실행 명령'
    return Counter(c['automation'] for c in cases)


def describe(step):
    return json.dumps(step, ensure_ascii=False, separators=(',', ':'))


def export(data):
    fields = ['id', 'persona_id', 'persona', 'goal', 'author', 'role', 'core_id', 'parent_id',
              'condition', 'setup', 'steps', 'expected', 'automation', 'human_review', 'reason']
    with (ROOT / 'scenarios.csv').open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        for case in data['scenarios']:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v
                             for k, v in case.items() if k in fields})
    lines = ['# 여기:it — 가상 이용 관점 100개 시나리오', '',
             '100명의 실사용자 평가가 아니다. AI 핵심 초안 3개 + AI 확장 97개. 사람 작성·검토는 미완료다.', '',
             f"대상: {data['target_url']} / 합성 데이터 기준일: {data['reference_day']}", '',
             '조작의 open은 해당 주소의 새 문서 진입, ids는 결과 카드의 고유 ID 대조다. 설정은 매 항목 독립 초기화한다.', '']
    for case in data['scenarios']:
        lines.extend([f"## {case['id']} — {case['goal']}", '',
                      f"관점 {case['persona_id']}: {case['persona']}", '',
                      f"작성: AI / 핵심: {case['core_id']} / 구분: {case['condition']} / 실행: {case['automation']}", '',
                      '준비 조건: ' + describe(case['setup']), '', '조작·검증:', ''])
        lines.extend(f'{i}. `{describe(step)}`' for i, step in enumerate(case['steps'], 1))
        lines.extend(['', '기대 결과: ' + ' / '.join(describe(e) if isinstance(e, dict) else e
                                                 for e in case['expected']), ''])
        if case['reason']:
            lines.extend(['미실행 사유: ' + case['reason'], ''])
    (ROOT / 'scenarios.md').write_text('\n'.join(lines) + '\n')


def report(data, result_path):
    run = json.loads(result_path.read_text())
    results = run['results']
    assert len(results) == 100 and {r['id'] for r in results} == {c['id'] for c in data['scenarios']}
    counts = Counter(r['status'] for r in results)
    assert sum(counts.values()) == 100
    count_run = sum(r['executed'] for r in results)
    names = {'passed': '통과', 'failed': '실패', 'not_run': '미실행', 'pending': '대기'}
    cases = {c['id']: c for c in data['scenarios']}
    lines = ['# 여기:it 100개 시나리오 실행 보고서', '',
             f"대상: {run['target_url']}", '',
             f"시작: {run['started_at']} / 종료: {run.get('finished_at', '실행 중')}", '',
             f"검증 코드 커밋: `{run['runner_commit']}`. 대상 서비스의 배포 커밋은 미제공이며 `run.json`의 자산 SHA-256으로 구분한다.", '',
             f"작성 100개 / AI 핵심 초안 3개 / AI 확장 97개 / 사람 작성 확인 0개 / 사람 검토 완료 0개.", '',
             f"실행 {count_run}개 / 통과 {counts['passed']}개 / 실패 {counts['failed']}개 / 미실행 {counts['not_run']}개 / 대기 {counts['pending']}개. 합계 100개.", '',
             '실행 성공은 합성 시제품의 명시된 단언 충족을 뜻한다. 실제 기관 정보의 정확성, 사람 100명의 만족도, 실제 신청·GPS·운영 배포 완료를 뜻하지 않는다.', '',
             '위치 허용은 Chromium의 가상 좌표·권한으로, 시간 초과·API 미지원·저장 차단은 브라우저 경계의 명시적 스텁으로 검사했다. 원격 앱 코드나 응답을 수정하지 않았다.', '',
             '## 실패·미실행과 후속 조치', '']
    for result in results:
        if result['status'] != 'passed':
            lines.extend([f"- **{result['id']} {names[result['status']]}**: {cases[result['id']]['goal']} — {result.get('reason', '')}"])
    lines.extend(['', '실패 항목의 담당자는 미배정이다. 화면 동작은 상헌, 데이터·API는 윤기, 재현·상태·재검증은 명묵에게 전달할 후보이며 실제 전달하지 않았다. 사람 팀장이 배정해야 한다. 수정 상태는 미수정, 수정 후 재검증은 미실행이다. 테스트 코드 수정 후 재실행은 제품 수정 후 재검증과 구분한다.', '',
                  '미지원은 결함으로 단정하지 않는다. 당일 마감은 테스트 데이터·시간 정책 확보 후, 스크린리더는 실제 세션 확보 후 검증한다.', '',
                  '업무지시서 완료 기준 중 사람 핵심 1~3개 작성·팀장 검토·기대 결과 사람 검토·문제 담당자 지정·수정 후 재검증은 미충족이다.', '',
                  '## 항목별 결과', '', '| ID | 결과 | 실제 관찰·미실행 사유 | 근거 |', '| --- | --- | --- | --- |'])
    with (result_path.parent / 'results.csv').open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['id', 'goal', 'status', 'executed', 'started_at', 'finished_at', 'actual', 'reason', 'evidence'])
        for result in results:
            actual = json.dumps(result.get('observations', []), ensure_ascii=False)
            evidence = result.get('screenshot', '')
            writer.writerow([result['id'], cases[result['id']]['goal'], names[result['status']], result['executed'],
                             result.get('started_at', ''), result.get('finished_at', ''), actual, result.get('reason', ''), evidence])
            summary = result.get('reason') or f"{len(result.get('observations', []))}개 단언 충족; 실제 관찰값은 run.json·results.csv 참조"
            summary = summary.replace('|', '\\|').replace('\n', ' ')
            link = f'[{result["id"]}]({evidence})' if evidence else 'run.json'
            lines.append(f"| {result['id']} | {names[result['status']]} | {summary} | {link} |")
    (result_path.parent / 'report.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps(dict(executed=count_run, **counts), ensure_ascii=False))


def self_test(data):
    validate(data)
    for mutate in [lambda d: d['scenarios'].pop(),
                   lambda d: d['scenarios'][1].update(id='S001'),
                   lambda d: d['scenarios'][1].update(parent_id='absent'),
                   lambda d: d['scenarios'][1].update(steps=[]),
                   lambda d: d['scenarios'][1].update(author='human')]:
        invalid = copy.deepcopy(data)
        mutate(invalid)
        try:
            validate(invalid)
        except AssertionError:
            continue
        raise AssertionError('잘못된 데이터를 거부하지 못했다')
    print('PASS validator: 100개 유효 세트, 5개 잘못된 세트 거부')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--export', action='store_true')
    parser.add_argument('--results', type=Path)
    args = parser.parse_args()
    dataset = json.loads((ROOT / 'scenarios.json').read_text())
    print(dict(validate(dataset)))
    if args.self_test:
        self_test(dataset)
    if args.export:
        export(dataset)
    if args.results:
        report(dataset, args.results.resolve())
