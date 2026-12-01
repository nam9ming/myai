import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, readlinkSync, existsSync, writeFileSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const dir = "deploy/noctide";
const SHA = "a".repeat(40);
const SHA2 = "b".repeat(40);

function bundle(work, name, files, { link } = {}) {
  const source = join(work, `${name}-src`);
  mkdirSync(source, { recursive: true });
  for (const [path, body] of Object.entries(files)) {
    mkdirSync(join(source, path, ".."), { recursive: true });
    writeFileSync(join(source, path), body);
  }
  if (link) symlinkSync("/etc/hosts", join(source, link));
  const file = join(work, `${name}.tgz`);
  const result = spawnSync("tar", ["-czf", file, "-C", source, "."]);
  assert.equal(result.status, 0, String(result.stderr));
  return file;
}

function receive(root, file, sha, env = {}) {
  return spawnSync("bash", [`${dir}/receive.sh`], {
    input: readFileSync(file),
    encoding: "utf8",
    env: { ...process.env, DEPLOY_ROOT: root, DEPLOY_RESTART: "true", DEPLOY_HEALTH: "true",
      DEPLOY_HEALTH_SECONDS: "2", SSH_ORIGINAL_COMMAND: sha, ...env },
  });
}

test("배포 스크립트는 셸 문법이 맞다", () => {
  for (const name of ["receive.sh", "run-backend.sh", "setup.sh"]) {
    const result = spawnSync("bash", ["-n", `${dir}/${name}`], { encoding: "utf8" });
    assert.equal(result.status, 0, `${name}: ${result.stderr}`);
  }
});

test("묶음을 새 릴리스로 펼치고 빠진 웹은 직전 릴리스에서 가져온다", () => {
  const work = mkdtempSync(join(tmpdir(), "noctide-"));
  const root = join(work, "root");
  const first = bundle(work, "first", { REVISION: `${SHA}\n`, "backend.jar": "jar1", "web/index.html": "<p>1</p>" });
  let result = receive(root, first, SHA);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(readlinkSync(join(root, "current")), join(root, "releases", SHA));
  const second = bundle(work, "second", { REVISION: `${SHA2}\n`, "backend.jar": "jar2" });
  result = receive(root, second, SHA2);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(readFileSync(join(root, "current", "backend.jar"), "utf8"), "jar2");
  assert.equal(readFileSync(join(root, "current", "web", "index.html"), "utf8"), "<p>1</p>");
});

test("헬스체크가 실패하면 직전 릴리스로 되돌린다", () => {
  const work = mkdtempSync(join(tmpdir(), "noctide-"));
  const root = join(work, "root");
  assert.equal(receive(root, bundle(work, "ok", { REVISION: SHA, "backend.jar": "good" }), SHA).status, 0);
  const result = receive(root, bundle(work, "bad", { REVISION: SHA2, "backend.jar": "bad" }), SHA2,
    { DEPLOY_HEALTH: "false", DEPLOY_HEALTH_SECONDS: "1" });
  assert.equal(result.status, 4);
  assert.equal(readlinkSync(join(root, "current")), join(root, "releases", SHA));
  assert.ok(!existsSync(join(root, ".lock")));
});

test("잘못된 커밋 값·REVISION 불일치·허용 밖 경로·링크·진행 중 배포를 거부한다", () => {
  const work = mkdtempSync(join(tmpdir(), "noctide-"));
  const root = join(work, "root");
  const good = bundle(work, "good", { REVISION: SHA, "backend.jar": "jar" });
  assert.equal(receive(root, good, "A".repeat(40)).status, 2);
  assert.equal(receive(root, good, "a; rm -rf /").status, 2);
  assert.equal(receive(root, good, SHA2).status, 2);
  assert.equal(receive(root, bundle(work, "extra", { REVISION: SHA, "backend.jar": "jar", "other.txt": "x" }), SHA).status, 2);
  assert.equal(receive(root, bundle(work, "link", { REVISION: SHA, "backend.jar": "jar" }, { link: "web" }), SHA).status, 2);
  assert.equal(receive(root, bundle(work, "nojar", { REVISION: SHA }), SHA).status, 2);
  mkdirSync(join(root, ".lock"), { recursive: true });
  assert.equal(receive(root, good, SHA).status, 3);
  assert.ok(!existsSync(join(root, "current")));
});

test("Caddy는 시민 공개 조회만 루프백 백엔드로 넘기고 백엔드는 루프백에만 연다", () => {
  const caddy = readFileSync(`${dir}/Caddyfile.noctide`, "utf8");
  assert.match(caddy, /abort @not_cloudflare/);
  assert.match(caddy, /path \/api\/v1\/citizen\/notices \/api\/v1\/citizen\/notices\/\*\n\s*method GET HEAD/);
  assert.equal((caddy.match(/reverse_proxy/g) || []).length, 1);
  assert.match(caddy, /reverse_proxy 127\.0\.0\.1:8080/);
  assert.match(caddy, /handle \/api\/\* \{\s*respond 404/);
  assert.match(readFileSync(`${dir}/run-backend.sh`, "utf8"), /--server\.address=127\.0\.0\.1 --server\.port=8080/);
});

test("배포 작업은 develop 푸시에서 check 뒤에만 돌고 주소·키를 저장소에 두지 않는다", () => {
  const ci = readFileSync(".github/workflows/ci.yml", "utf8");
  const job = ci.slice(ci.indexOf("\n  deploy:"));
  assert.match(job, /needs: check/);
  assert.match(job, /if: github\.event_name == 'push' && github\.ref == 'refs\/heads\/develop'/);
  assert.match(job, /environment: noctide/);
  assert.match(job, /StrictHostKeyChecking=yes/);
  const text = ci + readFileSync(`${dir}/README.md`, "utf8") + readFileSync(`${dir}/setup.sh`, "utf8");
  const addresses = (text.match(/\b\d{1,3}(?:\.\d{1,3}){3}\b(?!\/)/g) || []).filter((ip) => ip !== "127.0.0.1");
  assert.deepEqual(addresses, []);
  assert.match(ci, /cancel-in-progress: \$\{\{ github\.event_name == 'pull_request' \}\}/);
});
