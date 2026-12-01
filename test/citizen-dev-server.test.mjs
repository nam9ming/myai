import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";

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
