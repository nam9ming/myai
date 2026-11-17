// 합성 시제품을 읽고 브라우저별 독립 상태로 검사한다. 앱 배포·외부 신청은 하지 않는다.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');

const root = process.env.MYAI_SCENARIO_REPO || path.resolve(__dirname, '../..');
const {chromium} = require(process.env.MYAI_PLAYWRIGHT_MODULE || path.join(root, '.runtime/browser-tools/node_modules/playwright'));
const dataset = JSON.parse(fs.readFileSync(path.join(__dirname, 'scenarios.json')));
const reference = JSON.parse(fs.readFileSync(path.join(__dirname, 'reference.json')));
const output = path.resolve(process.argv[2] || '');
assert.ok(process.argv[2], '사용법: node run.cjs <새 비공개 결과 디렉터리> [S001,S002,...]');
assert.ok(output.startsWith(path.join(root, 'evaluation/private/')), '결과는 evaluation/private 아래에 저장');
fs.mkdirSync(output, {recursive: false});
fs.mkdirSync(path.join(output, 'screenshots'));
const selection = process.argv[3] ? new Set(process.argv[3].split(',')) : null;
if (selection) assert.ok([...selection].every(id => dataset.scenarios.some(c => c.id === id)), '알 수 없는 선택 ID');
const now = () => new Date().toISOString();
const sha256 = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const run = {
  target_url: dataset.target_url, started_at: now(),
  runner_commit: process.env.MYAI_SCENARIO_COMMIT || execFileSync('git', ['rev-parse', 'HEAD'], {cwd: root, encoding: 'utf8'}).trim(),
  runner_sha256: sha256(fs.readFileSync(__filename)),
  scenarios_sha256: sha256(fs.readFileSync(path.join(__dirname, 'scenarios.json'))),
  reference_sha256: sha256(fs.readFileSync(path.join(__dirname, 'reference.json'))),
  job_id: process.env.SLURM_JOB_ID || null,
  source_hashes: {}, results: dataset.scenarios.map(c => ({
    id: c.id, status: 'pending', executed: false, observations: [],
    verification_mode: c.automation,
  })),
};
function save() {
  fs.writeFileSync(path.join(output, 'run.json.tmp'), JSON.stringify(run, null, 2) + '\n');
  fs.renameSync(path.join(output, 'run.json.tmp'), path.join(output, 'run.json'));
}
async function sourceHashes(request, snapshot) {
  const hashes = {};
  for (const name of Object.keys(reference.sources)) {
    const response = await request.get(dataset.target_url + name, {timeout: 30000});
    assert.equal(response.status(), 200, `대상 자산 읽기 실패: ${name}`);
    const bytes = await response.body();
    hashes[name] = sha256(bytes);
    if (snapshot) fs.writeFileSync(path.join(output, name), bytes);
  }
  return hashes;
}

async function executeCase(browser, scenario, result) {
  const setup = scenario.setup;
  const context = await browser.newContext({
    viewport: setup.viewport || {width: 1366, height: 900},
    locale: 'ko-KR', timezoneId: 'Asia/Seoul',
    ...(setup.geolocation === 'granted' ? {
      permissions: ['geolocation'], geolocation: {latitude: 37.008, longitude: 127.279},
    } : {}),
  });
  let page = await context.newPage();
  const pageErrors = [];
  const dialogs = [];
  const attach = p => {
    p.on('pageerror', e => pageErrors.push(e.message));
    p.on('dialog', async d => {dialogs.push(d.message()); await d.dismiss();});
    p.setDefaultTimeout(7000);
  };
  attach(page);
  result.started_at = now();
  result.setup = setup;
  try {
    // 원격 홈페이지에서 동일 origin의 저장소만 초기화한다. 모든 항목은 새 context를 쓴다.
    const response = await page.goto(dataset.target_url, {waitUntil: 'domcontentloaded', timeout: 35000});
    if (response?.status() !== 200) throw new Error(`INFRA: 홈페이지 HTTP ${response?.status()}`);
    await page.locator('#page-title').waitFor();
    await page.evaluate(setup => {
      localStorage.clear(); sessionStorage.clear();
      localStorage.setItem('yeogi-settings-v1', setup.raw_settings ?? JSON.stringify({
        onboarded: true, province: '경기도', city: '안성시', district: '안성시 전체',
        age: '', gender: '', interests: [], locationEnabled: false, ...setup.settings,
      }));
      localStorage.setItem('yeogi-saved-v1', JSON.stringify(setup.saved ?? []));
    }, setup);
    if (setup.storage_blocked) await context.addInitScript(() => {
      for (const method of ['getItem', 'setItem']) Object.defineProperty(Storage.prototype, method, {
        value: function (...args) {
          if (this === window.localStorage) throw new DOMException('테스트 저장소 차단', 'SecurityError');
          return null;
        }, configurable: true,
      });
    });
    if (setup.geolocation === 'timeout_stub') await context.addInitScript(() => {
      Object.defineProperty(navigator, 'geolocation', {value: {
        getCurrentPosition: (_success, failure) => setTimeout(() => failure({code: 3, message: '가상 위치 시간 초과'}), 50),
      }, configurable: true});
    });
    if (setup.geolocation === 'missing_stub') await context.addInitScript(() => {
      Object.defineProperty(navigator, 'geolocation', {value: undefined, configurable: true});
    });
    // headless Chromium의 미승인 geolocation 요청은 거부된다. 실제 권한 창 UX는 검증하지 않는다.
    result.executed = true;
    let stepNumber = 0;
    for (const step of scenario.steps) {
      stepNumber++;
      result.last_step = stepNumber;
      result.last_action = step;
      const locator = step.selector ? page.locator(step.selector) : null;
      let actual;
      switch (step.action) {
        case 'open': {
          const url = new URL(dataset.target_url);
          url.searchParams.set('scenario_check', `${scenario.id}-${stepNumber}`);
          url.hash = step.route.replace(/^#/, '');
          const response = await page.goto(url.href, {waitUntil: 'domcontentloaded', timeout: 35000});
          if (response?.status() !== 200) throw new Error(`INFRA: 시나리오 진입 HTTP ${response?.status()}`);
          await page.locator('#page-title').waitFor();
          break;
        }
        case 'click': await locator.click(); break;
        case 'fill': await locator.fill(step.value); break;
        case 'select': await locator.selectOption(step.value); break;
        case 'check': await locator.check(); break;
        case 'key': await page.keyboard.press(step.value); break;
        case 'focus_element': await locator.focus(); break;
        case 'reload':
          await page.reload({waitUntil: 'domcontentloaded'});
          await page.locator('#page-title').waitFor();
          break;
        case 'new_tab':
          page = await context.newPage(); attach(page);
          await page.goto(dataset.target_url + step.route, {waitUntil: 'domcontentloaded'});
          await page.locator('#page-title').waitFor();
          break;
        case 'text':
          await locator.filter({hasText: step.contains}).waitFor({state: 'visible'});
          actual = await locator.innerText();
          assert.ok(actual.includes(step.contains), `문자열 누락: ${step.contains}`);
          break;
        case 'absent': actual = await locator.count(); assert.equal(actual, 0); break;
        case 'ids':
        case 'first_ids': {
          actual = await page.locator('.results-grid article [data-action="save"]').evaluateAll(nodes => nodes.map(n => n.dataset.id));
          let found = actual;
          if (step.action === 'first_ids') found = found.slice(0, step.values.length);
          assert.deepEqual(step.ordered || step.action === 'first_ids' ? found : [...found].sort(),
            step.ordered || step.action === 'first_ids' ? step.values : [...step.values].sort());
          break;
        }
        case 'count': actual = await locator.count(); assert.equal(actual, step.value); break;
        case 'attribute': actual = await locator.getAttribute(step.name); assert.equal(actual, step.value); break;
        case 'storage':
          actual = await page.evaluate(key => JSON.parse(localStorage.getItem(key)), step.key);
          if ('equals' in step) assert.deepEqual(actual, step.equals);
          else for (const [key, value] of Object.entries(step.contains)) assert.deepEqual(actual?.[key], value);
          break;
        case 'url': actual = page.url(); assert.ok(actual.includes(step.contains)); break;
        case 'dialog_closed': actual = await locator.evaluate(d => d.open); assert.equal(actual, false); break;
        case 'overflow':
          actual = await page.evaluate(() => ({scroll: document.documentElement.scrollWidth, viewport: innerWidth}));
          assert.ok(actual.scroll <= actual.viewport + 1, `가로 넘침 ${actual.scroll} > ${actual.viewport}`);
          break;
        case 'focus':
          await page.waitForFunction(selector => document.activeElement === document.querySelector(selector), step.selector);
          actual = await locator.evaluate(node => node === document.activeElement);
          assert.equal(actual, true);
          break;
        case 'no_coordinates': {
          actual = await page.evaluate(() => Object.fromEntries(Object.keys(localStorage).map(k => [k, localStorage.getItem(k)])));
          const serialized = JSON.stringify(actual);
          assert.ok(!/latitude|longitude|37\.008|127\.279/.test(serialized), '가상 위치 좌표가 저장됨');
          break;
        }
        case 'external_safe':
          actual = await locator.evaluate(a => ({href: a.href, target: a.target, rel: a.rel}));
          assert.equal(actual.target, '_blank');
          assert.ok(actual.rel.split(/\s+/).includes('noopener'));
          assert.ok(actual.rel.split(/\s+/).includes('noreferrer'));
          assert.equal(actual.href, 'https://www.anseong.go.kr/');
          break;
        case 'image_alt':
          actual = await locator.evaluateAll(images => images.map(i => ({alt: i.alt, article: i.closest('article')?.querySelector('h3')?.textContent})));
          assert.ok(actual.length > 0);
          assert.ok(actual.every(i => i.article && i.alt.includes(i.article)));
          break;
        default: throw new Error(`HARNESS: 알 수 없는 명령 ${step.action}`);
      }
      if (actual !== undefined) result.observations.push({step: stepNumber, action: step.action, actual});
    }
    assert.deepEqual(pageErrors, [], '브라우저 미처리 오류');
    assert.deepEqual(dialogs, [], '예상하지 않은 JS 대화상자');
    assert.ok(result.observations.length > 0, 'HARNESS: 단언 결과 없음');
    result.status = 'passed';
  } catch (error) {
    result.status = /INFRA:|HARNESS:|net::|browser.*closed|Target.*closed/i.test(error.message) || !result.executed ? 'not_run' : 'failed';
    result.reason = error.message.slice(0, 1800);
    result.observations.push({step: result.last_step, error: result.reason});
  } finally {
    result.page_errors = pageErrors;
    result.dialogs = dialogs;
    result.url = page.url();
    try {
      result.screenshot = `screenshots/${scenario.id}.png`;
      await page.screenshot({path: path.join(output, result.screenshot), fullPage: true, timeout: 10000});
    } catch (error) {result.screenshot_error = error.message.slice(0, 300); delete result.screenshot;}
    result.finished_at = now();
    await context.close();
  }
}

(async () => {
  save();
  const browser = await chromium.launch({headless: true});
  run.chromium_version = browser.version();
  const probe = await browser.newContext();
  try {
    run.source_hashes = await sourceHashes(probe.request, true);
    for (const [name, spec] of Object.entries(reference.sources)) {
      assert.equal(run.source_hashes[name], spec.sha256, `INFRA: 참조 자산 변경: ${name}; 정답 검토 후 reference 갱신 필요`);
    }
    for (let i = 0; i < dataset.scenarios.length; i++) {
      const scenario = dataset.scenarios[i], result = run.results[i];
      if (scenario.automation !== 'automated' || (selection && !selection.has(scenario.id))) {
        result.status = 'not_run';
        result.reason = scenario.reason || '실행 방식 확인을 위한 부분 실행에서 제외';
      } else {
        await executeCase(browser, scenario, result);
      }
      console.log(`${result.id} ${result.status}${result.reason ? ' ' + result.reason.split('\n')[0] : ''}`);
      save();
    }
    run.end_source_hashes = await sourceHashes(probe.request, false);
    assert.deepEqual(run.end_source_hashes, run.source_hashes, 'INFRA: 실행 중 대상 자산이 변경되어 재검증 필요');
  } catch (error) {
    run.infrastructure_error = error.message.slice(0, 1800);
    for (const result of run.results) {
      if (result.status === 'pending' || result.status === 'passed') {
        if (result.status === 'passed') result.observed_status = 'passed';
        result.status = 'not_run'; result.reason = run.infrastructure_error;
      }
    }
  } finally {
    run.finished_at = now(); save();
    await probe.close(); await browser.close();
  }
  const counts = run.results.reduce((out, r) => ({...out, [r.status]: (out[r.status] || 0) + 1}), {});
  console.log(JSON.stringify(counts));
  if (run.infrastructure_error || counts.failed) process.exitCode = 1;
})().catch(error => {
  run.infrastructure_error = error.message.slice(0, 1800);
  for (const result of run.results) if (result.status === 'pending') {
    result.status = 'not_run'; result.reason = run.infrastructure_error;
  }
  run.finished_at = now(); save(); console.error(run.infrastructure_error); process.exitCode = 1;
});
