import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer } from "node:net";

const script = "backend/scripts/citizen-dev-server.sh";

test("프런트엔드 개발용 시민 API 스크립트는 셸 문법이 맞다", () => {
  const result = spawnSync("bash", ["-n", script], { encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
});

test("스크립트가 쓰는 합성 등록·승인·공개 예제가 기대한 명령이다", () => {
  const text = readFileSync(script, "utf8");
  for (const name of ["citizen-reviewed-import.json", "citizen-approve.json", "citizen-publish.json"]) {
    assert.ok(text.includes(`backend/examples/${name}`), name);
  }
  const approve = JSON.parse(readFileSync("backend/examples/citizen-approve.json", "utf8"));
  assert.equal(approve.action, "approve");
  // 스크립트는 공개 예제의 action·reason·revision_ids만 바꾼다. 나머지 폐쇄 키는 예제 그대로다.
  const publish = JSON.parse(readFileSync("backend/examples/citizen-publish.json", "utf8"));
  assert.deepEqual(Object.keys(publish).sort(),
    ["action", "data_kind", "expected_head_version", "reason", "revision_ids", "schema_version"]);
  assert.equal(publish.schema_version, "citizen-publication-command-v1");
  assert.equal(publish.data_kind, "synthetic");
  assert.equal(publish.expected_head_version, null);
});

test("스크립트는 일회용 컨테이너만 쓰고 개발 DB를 건드리지 않는다", () => {
  const text = readFileSync(script, "utf8");
  assert.match(text, /docker run --rm -d -p 127\.0\.0\.1::3306/);
  assert.match(text, /MYSQL_DATABASE=myai_citizen_dev/);
  assert.doesNotMatch(text, /docker compose|MYSQL_DATABASE=myai_dev\b|\/myai_dev\?|-v [^ ]*:\/var\/lib\/mysql/);
});

test("스크립트는 매번 JAR을 빌드하고 준비되지 않은 서버를 실패로 끝낸다", () => {
  const text = readFileSync(script, "utf8");
  assert.match(text, /^\.\/backend\/gradlew -q -p backend bootJar$/m);
  assert.doesNotMatch(text, /\[ -f "\$JAR" \] \|\|/);
  // 준비 확인이 끝까지 실패하면 준비 문구 전에 실패 종료한다(정리는 trap).
  const failure = text.indexOf('if [ -z "$ready" ]; then');
  assert.ok(failure > 0 && failure < text.indexOf("시민 API 준비"));
  assert.match(text.slice(failure, text.indexOf("fi", failure)), /exit 1/);
});

test("다른 프로그램이 포트를 쓰고 있으면 Docker·Java 전에 실패한다", async () => {
  const blocker = createServer();
  await new Promise((resolve) => blocker.listen(0, "127.0.0.1", resolve));
  try {
    const result = spawnSync("bash", [script], { encoding: "utf8", timeout: 30_000,
      env: { ...process.env, PORT: String(blocker.address().port) } });
    assert.equal(result.status, 1, result.stderr);
    assert.match(result.stderr, /이미 다른 프로그램이 쓰고 있습니다/);
  } finally {
    blocker.close();
  }
});

test("종료 신호를 받으면 정리 후 바로 끝낸다", () => {
  const text = readFileSync(script, "utf8");
  assert.match(text, /^trap cleanup EXIT$/m);
  assert.match(text, /^trap 'exit 130' INT$/m);
  assert.match(text, /^trap 'exit 143' TERM$/m);
  assert.doesNotMatch(text, /trap cleanup [A-Z ]*(INT|TERM)/);
});

test("준비 확인은 요청마다 시간 제한을 두고 경과 시간으로 끝낸다", () => {
  const text = readFileSync(script, "utf8");
  assert.match(text, /curl -sf --connect-timeout 1 --max-time 2 "http:\/\/127\.0\.0\.1:\$PORT\/health"/);
  assert.match(text, /deadline=\$\(\(SECONDS \+ 90\)\)/);
  assert.match(text, /while \[ "\$SECONDS" -lt "\$deadline" \]; do/);
});

test("정리할 때 서버 종료를 기다린 뒤 DB를 멈춘다", () => {
  const text = readFileSync(script, "utf8");
  const cleanup = text.slice(text.indexOf("cleanup() {"), text.indexOf("\n}\n", text.indexOf("cleanup() {")));
  const waitIndex = cleanup.indexOf('kill -0 "$server"');
  assert.ok(waitIndex > 0 && waitIndex < cleanup.indexOf("docker stop"));
  assert.match(cleanup, /kill -9 "\$server"/);
});
