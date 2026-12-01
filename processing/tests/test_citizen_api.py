"""시민 추출 API(citizen-prompt-v2): 인용문 위치 계산, 실행 기록, 봉인 후 재검증을 합성 입력으로 시험한다."""

import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from processing.evaluation import reviews
from processing.extraction import citizen
from processing.extraction.archive import freeze_run, import_run, verify_run, verify_sealed_run
from processing.extraction.validation import ExtractionError
from processing.tests.test_extraction_api import KEY, response
from processing.tests.test_extraction_prompt_metadata import metadata

ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / 'contracts/examples/citizen-ai-input.json'
EXPECTED = json.loads((ROOT / 'contracts/examples/citizen-ai-extraction.json').read_text(encoding='utf-8'))
DOCUMENT = json.loads(INPUT.read_text(encoding='utf-8'))
RUN = '41000000-0000-4000-8000-000000000001'
SMALL = dict(document_version_id=DOCUMENT['document_version_id'], blocks=[dict(block_id='b1', text='무료 행사 무료')])


def quote_only(value=EXPECTED):
    """합성 기대 출력에서 위치·hash를 지워 모델 응답 모양으로 만든다. 여러 번 나오는 인용문은 순번을 붙인다."""
    value = copy.deepcopy(value)
    blocks = {block['block_id']: block['text'] for block in DOCUMENT['blocks']}
    for evidence in value['evidence']:
        text = blocks[evidence['block_id']]
        starts = [i for i in range(len(text)) if text.startswith(evidence['quote'], i)]
        if len(starts) > 1:
            evidence['occurrence'] = starts.index(evidence['start_char']) + 1
        for key in ('start_char', 'end_char', 'text_sha256'):
            del evidence[key]
    return value


def raw(value):
    return json.dumps(value, ensure_ascii=False).encode('utf-8')


def located(evidence):
    return json.loads(citizen.locate(raw(dict(evidence=[evidence])), SMALL))['evidence'][0]


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 2, tzinfo=timezone.utc)


class LocateTest(unittest.TestCase):
    def test_restores_exact_v1_evidence_and_passes_citizen_parser(self):
        output = citizen.locate(raw(quote_only()), DOCUMENT)
        self.assertEqual(json.loads(output), EXPECTED)
        citizen.parse_output(output, DOCUMENT)
        self.assertEqual(citizen.locate(raw(quote_only()), DOCUMENT), output)

    def test_repeated_quote_needs_valid_occurrence(self):
        base = dict(evidence_id='e1', block_id='b1', quote='무료')
        self.assertEqual((located(dict(base, occurrence=2))['start_char'], located(dict(base, occurrence=2))['end_char']), (6, 8))
        self.assertEqual(located(dict(base, quote='행사'))['text_sha256'],
                         hashlib.sha256('무료 행사 무료'.encode('utf-8')).hexdigest())
        cases = [(base, 'EVIDENCE_QUOTE_AMBIGUOUS', '$.evidence[0].quote'),
                 (dict(base, quote='유료'), 'EVIDENCE_QUOTE_NOT_FOUND', '$.evidence[0].quote')]
        cases += [(dict(base, occurrence=bad), 'EVIDENCE_OCCURRENCE_INVALID', '$.evidence[0].occurrence') for bad in (0, 3, True, '1', None)]
        cases.append((dict(base, quote='행사', occurrence=None), 'EVIDENCE_OCCURRENCE_INVALID', '$.evidence[0].occurrence'))
        for evidence, code, path in cases:
            with self.subTest(evidence=evidence), self.assertRaises(ExtractionError) as caught:
                located(evidence)
            self.assertEqual((caught.exception.code, caught.exception.path, caught.exception.retryable), (code, path, True))

    def test_rejects_unknown_block_and_model_written_offsets(self):
        with self.assertRaises(ExtractionError) as caught:
            located(dict(evidence_id='e1', block_id='b9', quote='행사'))
        self.assertEqual((caught.exception.path, caught.exception.kind), ('$.evidence[0].block_id', 'review'))
        with self.assertRaises(ExtractionError) as caught:
            located(dict(evidence_id='e1', block_id='b1', quote='행사', start_char=3))
        self.assertEqual(caught.exception.path, '$.evidence[0]')

    def test_v2_prompt_asks_only_for_quotes_and_v1_bytes_stay(self):
        prompt = json.loads(citizen.render_prompt(DOCUMENT, citizen.API_PROMPT_VERSION))
        evidence = prompt['schema']['properties']['evidence']['items']
        self.assertEqual((prompt['prompt_version'], prompt['instructions']), (citizen.API_PROMPT_VERSION, citizen.API_INSTRUCTIONS))
        self.assertEqual(set(evidence['properties']), {'evidence_id', 'block_id', 'quote', 'occurrence'})
        self.assertEqual(evidence['required'], ['evidence_id', 'block_id', 'quote'])
        self.assertEqual({value for block in prompt['block_metadata'].values() for value in block}, {'length'})
        self.assertEqual(citizen.render_prompt(DOCUMENT), citizen.render_prompt(DOCUMENT, citizen.PROMPT_VERSION))
        self.assertIn('text_sha256', json.loads(citizen.render_prompt(DOCUMENT))['block_metadata']['b1'])
        with self.assertRaises(ExtractionError) as caught:
            citizen.render_prompt(DOCUMENT, 'citizen-prompt-v9')
        self.assertEqual(caught.exception.code, 'PROMPT_VERSION_UNSUPPORTED')


class CitizenApiRunTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.work = Path(temporary.name).resolve()
        self.root = self.work / 'runs'
        self.input = self.work / 'input.json'
        self.input.write_bytes(INPUT.read_bytes())
        environment = patch.dict(os.environ, {'OPENAI_API_KEY': KEY}, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(self.cleanup, temporary)

    def cleanup(self, temporary):
        for current, _, _ in os.walk(self.work):
            Path(current).chmod(0o700)
        temporary.cleanup()

    def run_api(self, outputs):
        from processing.extraction.api import run_api
        replies = [(200, response(output=raw(value).decode('utf-8') if type(value) is dict else value), None, True)
                   for value in outputs]
        with patch('processing.extraction.api._exchange', side_effect=replies) as network, \
                patch('processing.extraction.api.time.sleep'), patch('processing.extraction.archive.datetime', Clock), \
                patch('processing.extraction.api._now', return_value='2026-12-02T00:00:00Z'):
            receipt = run_api(self.input, 'fixture-nfc-v1', self.root, RUN, schema_version=citizen.SCHEMA_VERSION)
        return receipt, [json.loads(call.args[0]) for call in network.call_args_list]

    def test_success_stores_located_output_raw_response_and_survives_seal(self):
        receipt, requests = self.run_api([quote_only()])
        self.assertEqual((receipt['status'], receipt['execution_mode']), ('validated', 'api'))
        folder = self.root / RUN
        self.assertEqual(json.loads((folder / 'attempt-1.output').read_bytes()), EXPECTED)
        self.assertNotIn(b'start_char', json.loads((folder / 'attempt-1.response').read_bytes())['output'][0]['content'][0]['text'].encode())
        meta = json.loads((folder / 'metadata.json').read_bytes())
        self.assertEqual((meta['schema_version'], meta['prompt_version'], meta['model_label']),
                         (citizen.SCHEMA_VERSION, citizen.API_PROMPT_VERSION, citizen.DEFAULT_MODEL))
        self.assertEqual((requests[0]['model'], requests[0]['instructions']), (citizen.DEFAULT_MODEL, citizen.API_INSTRUCTIONS))
        self.assertEqual(verify_run(RUN, self.root), receipt)
        packet = freeze_run(RUN, self.root)
        self.assertEqual(verify_sealed_run(RUN, (self.root / packet['snapshot_ref']).parent)['receipt'], receipt)

    def test_quote_failure_keeps_model_text_and_retries_with_error_path(self):
        wrong = quote_only(); wrong['evidence'][0]['quote'] = '원문에 없는 인용'
        receipt, requests = self.run_api([wrong, quote_only()])
        self.assertEqual([attempt['status'] for attempt in receipt['attempts']], ['failed', 'validated'])
        self.assertEqual((receipt['attempts'][0]['error_code'], receipt['attempts'][0]['error_path']),
                         ('EVIDENCE_QUOTE_NOT_FOUND', '$.evidence[0].quote'))
        self.assertEqual((self.root / RUN / 'attempt-1.output').read_bytes(), raw(wrong))
        self.assertTrue(requests[1]['instructions'].endswith('$.evidence[0].quote'))
        self.assertEqual(verify_run(RUN, self.root), receipt)

    def test_review_accepts_api_parent(self):
        self.run_api([quote_only()])
        packet = freeze_run(RUN, self.root)
        folder = self.root / packet['snapshot_ref']
        after = copy.deepcopy(EXPECTED); after['items'][0]['title']['value'] = '시민 배움 안내'
        value = dict(schema_version='human-review-v1', review_id='41000000-0000-4000-8000-000000000002',
            source=dict(run_id=RUN, snapshot_ref=packet['snapshot_ref'],
                        receipt_sha256=hashlib.sha256((folder / 'receipt.json').read_bytes()).hexdigest()),
            review=dict(reviewed_by='synthetic-review-declaration', started_at='2026-12-02T01:00:00Z',
                        finished_at='2026-12-02T01:10:00Z', basis='source_only', note='합성 선언, 실제 사람 아님'),
            output=after, changes=[dict(field_path='output', before=EXPECTED, after=copy.deepcopy(after),
                reason='합성 제목 축약', evidence_ids=['e1'], reviewer='synthetic-review-declaration',
                time='2026-12-02T01:10:00Z')])
        summary = reviews.check_review(raw(value), self.root, checked_at='2026-12-02T02:00:00Z')
        self.assertEqual(summary['status'], 'declared_reviewed')

    def test_large_document_and_unknown_schema_fail_before_any_record(self):
        from processing.extraction.api import request_bytes, run_api
        # 첫 요청은 한도 안이어도 오류 경로가 붙는 재시도 요청이 넘칠 수 있으면 거부한다.
        base = len(request_bytes(DOCUMENT, citizen.DEFAULT_MODEL, None, citizen.API_PROMPT_VERSION))
        with patch('processing.extraction.chunks.REQUEST_LIMIT_BYTES', base + 100), \
                patch('processing.extraction.api._exchange', side_effect=AssertionError('network')):
            with self.assertRaises(ExtractionError) as caught:
                run_api(self.input, 'fixture-nfc-v1', self.root, RUN, schema_version=citizen.SCHEMA_VERSION)
        self.assertEqual(caught.exception.code, 'CITIZEN_REQUEST_TOO_LARGE')
        with patch('processing.extraction.chunks.REQUEST_LIMIT_BYTES', 10), \
                patch('processing.extraction.api._exchange', side_effect=AssertionError('network')):
            with self.assertRaises(ExtractionError) as caught:
                run_api(self.input, 'fixture-nfc-v1', self.root, RUN, schema_version=citizen.SCHEMA_VERSION)
        self.assertEqual((caught.exception.code, caught.exception.kind), ('CITIZEN_REQUEST_TOO_LARGE', 'input'))
        self.assertFalse(self.root.exists())
        result = subprocess.run([sys.executable, '-B', '-m', 'processing.extraction', 'run', '--input', str(self.input),
                                 '--preprocessing-version', 'fixture-nfc-v1', '--root', str(self.root),
                                 '--schema-version', 'extract-citizen-v9'],
                                cwd=ROOT, env={'PATH': os.defpath}, capture_output=True, timeout=30)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (2, b'', b'EXTRACTION_SCHEMA_UNSUPPORTED\n'))
        self.assertFalse(self.root.exists())

    def test_api_metadata_pairs_schema_family_with_prompt_version(self):
        output = self.work / 'output.json'; output.write_bytes(raw(EXPECTED))
        prompt = self.work / 'prompt.bin'; prompt.write_bytes(b'synthetic prompt')
        for schema, label in (('extract-schema-v1', citizen.API_PROMPT_VERSION), (citizen.SCHEMA_VERSION, 'prompt-v2')):
            body = metadata()
            body.update(document_version_id=DOCUMENT['document_version_id'], execution_mode='api', provider='openai',
                        model_label='synthetic-model', schema_version=schema, prompt_version=label)
            body['unavailable_reasons'].pop('model_label')
            path = self.work / 'metadata.json'; path.write_text(json.dumps(body), encoding='utf-8')
            with self.subTest(schema=schema), self.assertRaises(ExtractionError) as caught:
                import_run(self.input, path, [(prompt, output)], self.root)
            self.assertEqual((caught.exception.kind, caught.exception.path), ('input', '$.prompt_version'))
        self.assertFalse(self.root.exists())


if __name__ == '__main__':
    unittest.main()
