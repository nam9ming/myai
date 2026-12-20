import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, readlinkSync, existsSync, writeFileSync, symlinkSync, rmSync, readdirSync } from "node:fs";
import { basename } from "node:path";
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
  // macOS tar가 확장 속성용 ._ 파일을 넣지 않게 한다(CI의 GNU tar 묶음과 같은 모양).
  const result = spawnSync("tar", ["-czf", file, "-C", source, "."], { env: { ...process.env, COPYFILE_DISABLE: "1" } });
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
  for (const name of ["receive.sh", "run-backend.sh", "setup.sh", "authorize-key.sh", "install-daemons.sh"]) {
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
  assert.match(basename(readlinkSync(join(root, "current"))), new RegExp(`^${SHA}-\\d{14}-\\d+$`));
  const second = bundle(work, "second", { REVISION: `${SHA2}\n`, "backend.jar": "jar2" });
  result = receive(root, second, SHA2);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(readFileSync(join(root, "current", "backend.jar"), "utf8"), "jar2");
  assert.equal(readFileSync(join(root, "current", "web", "index.html"), "utf8"), "<p>1</p>");
});

test("웹 전용 키는 웹만 바꾸고 백엔드 커밋·JAR을 유지하며 재시작하지 않는다", () => {
  const work = mkdtempSync(join(tmpdir(), "noctide-"));
  const root = join(work, "root");
  const WEB = "c".repeat(40);
  assert.equal(receive(root, bundle(work, "base", { REVISION: `${SHA}\n`, "backend.jar": "jar1", "web/index.html": "<p>1</p>" }), SHA).status, 0);
  assert.equal(readFileSync(join(root, "current", "WEB_REVISION"), "utf8"), `${SHA}\n`);
  // 재시작을 부르면 실패하도록 해서, 웹 전용 배포가 재시작하지 않는 것을 확인한다.
  const webOnly = { DEPLOY_WEB_ONLY: "1", DEPLOY_RESTART: "exit 9" };
  const result = receive(root, bundle(work, "web", { REVISION: `${WEB}\n`, "web/index.html": "<p>2</p>" }), WEB, webOnly);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(readFileSync(join(root, "current", "web", "index.html"), "utf8"), "<p>2</p>");
  assert.equal(readFileSync(join(root, "current", "backend.jar"), "utf8"), "jar1");
  assert.equal(readFileSync(join(root, "current", "REVISION"), "utf8"), `${SHA}\n`);
  assert.equal(readFileSync(join(root, "current", "WEB_REVISION"), "utf8"), `${WEB}\n`);
  // 웹 전용 키로는 JAR을 올릴 수 없고, 웹이 빠진 묶음도 받지 않는다.
  assert.equal(receive(root, bundle(work, "jar", { REVISION: WEB, "backend.jar": "evil", "web/index.html": "x" }), WEB, webOnly).status, 2);
  assert.equal(receive(root, bundle(work, "empty", { REVISION: WEB }), WEB, webOnly).status, 2);
  assert.equal(readFileSync(join(root, "current", "backend.jar"), "utf8"), "jar1");
  // 이후 백엔드 배포는 웹과 그 커밋 기록을 이어받는다.
  assert.equal(receive(root, bundle(work, "jar2", { REVISION: `${SHA2}\n`, "backend.jar": "jar2" }), SHA2).status, 0);
  assert.equal(readFileSync(join(root, "current", "web", "index.html"), "utf8"), "<p>2</p>");
  assert.equal(readFileSync(join(root, "current", "WEB_REVISION"), "utf8"), `${WEB}\n`);
  assert.equal(readFileSync(join(root, "current", "REVISION"), "utf8"), `${SHA2}\n`);
  // 웹 전용 배포가 보관 개수보다 많이 쌓여도, 지금 도는 백엔드가 시작한 릴리스는 지우지 않는다.
  const running = readFileSync(join(root, ".backend-release"), "utf8").trim();
  for (let i = 0; i < 7; i++) {
    const sha = String(i).repeat(40);
    assert.equal(receive(root, bundle(work, `web${i}`, { REVISION: sha, "web/index.html": `<p>${i}</p>` }), sha,
      { ...webOnly, DEPLOY_KEEP: "2" }).status, 0);
  }
  assert.ok(existsSync(running), "백엔드 시작 릴리스가 남아야 한다");
  assert.equal(readFileSync(join(root, "current", "backend.jar"), "utf8"), "jar2");
});

test("기록 전 설치에서는 직전 릴리스를 백엔드 릴리스로 기록하고 보관 개수 정리는 계속한다", () => {
  const work = mkdtempSync(join(tmpdir(), "noctide-"));
  const root = join(work, "root");
  assert.equal(receive(root, bundle(work, "base", { REVISION: SHA, "backend.jar": "jar1", "web/index.html": "<p>0</p>" }), SHA).status, 0);
  // 이 기능 이전에 배포된 설치처럼 기록을 지운다.
  rmSync(join(root, ".backend-release"));
  const first = readlinkSync(join(root, "current"));
  for (let i = 0; i < 4; i++) {
    const sha = String(i + 1).repeat(40);
    assert.equal(receive(root, bundle(work, `w${i}`, { REVISION: sha, "web/index.html": `<p>${i}</p>` }), sha,
      { DEPLOY_WEB_ONLY: "1", DEPLOY_RESTART: "exit 9", DEPLOY_KEEP: "1" }).status, 0);
  }
  assert.ok(existsSync(first), "도는 백엔드가 시작한 릴리스는 남는다");
  assert.equal(readFileSync(join(root, ".backend-release"), "utf8").trim(), first);
  // 웹 릴리스는 보관 개수(현재·직전) + 백엔드 릴리스만 남고 나머지는 지운다.
  assert.ok(readdirSync(join(root, "releases")).filter((n) => /^[0-9a-f]{40}-/.test(n)).length <= 3);
});

test("첫 배포가 실패하면 current를 남기지 않고, 임시 폴더를 못 만들어도 잠금을 남기지 않는다", () => {
  const work = mkdtempSync(join(tmpdir(), "noctide-"));
  const root = join(work, "root");
  const first = bundle(work, "first", { REVISION: SHA, "backend.jar": "bad" });
  const stopped = join(work, "stopped");
  assert.equal(receive(root, first, SHA, { DEPLOY_HEALTH: "false", DEPLOY_HEALTH_SECONDS: "1",
    DEPLOY_STOP: `touch '${stopped}'` }).status, 4);
  assert.ok(!existsSync(join(root, "current")));
  assert.ok(existsSync(stopped), "실패한 첫 릴리스의 서비스 프로세스를 멈춘다");
  assert.ok(!existsSync(join(root, ".lock")));
  chmodSync(join(root, "releases"), 0o500);
  try {
    assert.notEqual(receive(root, first, SHA).status, 0);
    assert.ok(!existsSync(join(root, ".lock")));
  } finally {
    chmodSync(join(root, "releases"), 0o700);
  }
});

test("헬스체크·재시작이 실패하면 직전 릴리스로 되돌리고 같은 커밋 재배포도 직전을 지우지 않는다", () => {
  const work = mkdtempSync(join(tmpdir(), "noctide-"));
  const root = join(work, "root");
  assert.equal(receive(root, bundle(work, "ok", { REVISION: SHA, "backend.jar": "good" }), SHA).status, 0);
  const good = readlinkSync(join(root, "current"));
  const failures = [
    ["bad-health", SHA2, { DEPLOY_HEALTH: "false", DEPLOY_HEALTH_SECONDS: "1" }],
    ["bad-restart", SHA2, { DEPLOY_RESTART: "false" }],
    ["same-sha", SHA, { DEPLOY_HEALTH: "false", DEPLOY_HEALTH_SECONDS: "1" }],
    // 전환 뒤 헬스체크 중에 종료 신호를 받으면(SSH 끊김·작업 시간 초과) 종료 처리에서 되돌린다.
    ["terminated", SHA2, { DEPLOY_HEALTH: "kill -TERM $PPID; sleep 5" }, 143],
  ];
  for (const [name, sha, env, status = 4] of failures) {
    const result = receive(root, bundle(work, name, { REVISION: sha, "backend.jar": "bad" }), sha, env);
    assert.equal(result.status, status, `${name}: ${result.stderr}`);
    assert.equal(readlinkSync(join(root, "current")), good, name);
    assert.equal(readFileSync(join(good, "backend.jar"), "utf8"), "good", name);
    assert.ok(!existsSync(join(root, ".lock")), name);
  }
});

test("배포 키는 제한 항목으로만 등록하고 같은 키의 제한 없는 항목이 있으면 멈춘다", () => {
  const home = mkdtempSync(join(tmpdir(), "noctide-home-"));
  const pub = join(home, "deploy.pub");
  writeFileSync(pub, "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST myai-ci-deploy\n");
  const run = (...args) => spawnSync("bash", [`${dir}/authorize-key.sh`, ...args], { encoding: "utf8", env: { ...process.env, HOME: home } });
  const file = join(home, ".ssh", "authorized_keys");
  assert.equal(run("/srv/deploy", pub).status, 0);
  assert.equal(run("/srv/deploy", pub).status, 0);
  assert.equal(readFileSync(file, "utf8"),
    'restrict,command="DEPLOY_ROOT=/srv/deploy /srv/deploy/bin/receive.sh" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST myai-ci-deploy\n');
  writeFileSync(file, "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST someone\n");
  assert.equal(run("/srv/deploy", pub).status, 3);
  assert.equal(readFileSync(file, "utf8"), "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITEST someone\n");
  writeFileSync(join(home, "rsa.pub"), "ssh-rsa AAAAB3Nza someone\n");
  assert.equal(run("--check", join(home, "rsa.pub")).status, 2);
  // 웹 전용 키는 강제 명령에 DEPLOY_WEB_ONLY=1을 넣어 등록한다.
  writeFileSync(file, "");
  writeFileSync(join(home, "web.pub"), "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIWEB myai-web-deploy\n");
  assert.equal(run("--web-only", "/srv/deploy", join(home, "web.pub")).status, 0);
  assert.equal(readFileSync(file, "utf8"),
    'restrict,command="DEPLOY_ROOT=/srv/deploy DEPLOY_WEB_ONLY=1 /srv/deploy/bin/receive.sh" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIWEB myai-web-deploy\n');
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
  // 풀린 뒤 크기가 한도를 넘으면 압축 크기가 작아도 거부한다.
  const big = bundle(work, "big", { REVISION: SHA, "backend.jar": "0".repeat(4096) });
  assert.equal(receive(root, big, SHA, { DEPLOY_MAX_UNPACKED: "1024" }).status, 2);
  mkdirSync(join(root, ".lock"), { recursive: true });
  assert.equal(receive(root, good, SHA).status, 3);
  assert.ok(!existsSync(join(root, "current")));
});

test("current 링크는 임시 링크의 rename으로 바꾸고 launchd에 설치 경로를 넘긴다", () => {
  const receiveText = readFileSync(`${dir}/receive.sh`, "utf8");
  assert.doesNotMatch(receiveText, /ln -sfn "\$(release|previous)" "\$ROOT\/current"/);
  assert.match(receiveText, /rename\(\$ARGV\[0\], \$ARGV\[1\]\)/);
  // 기본 헬스체크는 재시작 전과 다른 launchd PID가 8080을 열었을 때만 성공으로 본다.
  assert.match(receiveText, /\$pid != "\$\{old_pid:-\}"/);
  assert.match(receiveText, /lsof -nP -t -iTCP@127\.0\.0\.1:8080 -sTCP:LISTEN/);
  assert.match(readFileSync(`${dir}/dev.noctide.myai-backend.plist`, "utf8"), /<key>DEPLOY_ROOT<\/key>\s*<string>__ROOT__<\/string>/);
});

test("MySQL·백엔드는 배포 계정 권한의 시스템 서비스로 로그인 없이 뜨고 설치는 sudo에서만 된다", () => {
  for (const label of ["dev.noctide.myai-mysql", "dev.noctide.myai-backend"]) {
    const plist = readFileSync(`${dir}/${label}.plist`, "utf8");
    assert.match(plist, /<key>UserName<\/key>\s*<string>__USER__<\/string>/, label);
    assert.match(plist, /<key>KeepAlive<\/key>\s*<true\/>/, label);
  }
  const setup = readFileSync(`${dir}/setup.sh`, "utf8");
  assert.match(setup, /bind-address=127\.0\.0\.1\nport=3307/);
  // 초기화가 끝까지 됐다는 표시가 없으면 다시 실행해도 그대로 쓰지 않는다.
  assert.match(setup, /-d \$ROOT\/mysql\/data && ! -f \$bootstrapped/);
  assert.match(setup, /touch "\$bootstrapped"/);
  // 비밀번호 없는 초기 root는 TCP 없이 소켓으로만 다룬다.
  assert.match(setup, /--defaults-file="\$ROOT\/shared\/my\.cnf" --skip-networking &/);
  assert.doesNotMatch(setup, /docker|colima|launchctl bootstrap/);
  const receiveText = readFileSync(`${dir}/receive.sh`, "utf8");
  assert.match(receiveText, /launchctl print "system\/\$SERVICE"/);
  assert.doesNotMatch(receiveText, /gui\//);
  const install = readFileSync(`${dir}/install-daemons.sh`, "utf8");
  assert.match(install, /plutil -extract UserName raw/);
  assert.match(install, /stat -f %Su "\$root"/);
  assert.match(install, /! -f \$root\/current\/backend\.jar/);
  const result = spawnSync("bash", [`${dir}/install-daemons.sh`], { encoding: "utf8" });
  assert.equal(result.status, 2, "sudo 없이 실행하면 설치하지 않는다");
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

test("공개 백엔드에는 DB 접속값만 넘기고 MySQL 초기화 비밀번호는 넘기지 않는다", () => {
  const work = mkdtempSync(join(tmpdir(), "noctide-"));
  const seen = join(work, "env-names");
  const java = join(work, "java");
  // 값은 적지 않고 내보낸 변수 이름만 적는다.
  writeFileSync(java, `#!/bin/bash\ncompgen -e > "${seen}"\n`);
  chmodSync(java, 0o700);
  mkdirSync(join(work, "shared"));
  writeFileSync(join(work, "shared", "env"), [
    "DB_URL='jdbc:mysql://127.0.0.1:3307/myai'", "DB_USERNAME='myai'", "DB_PASSWORD='app'",
    "MYSQL_PASSWORD='app'", "MYSQL_ROOT_PASSWORD='root'", `JAVA='${java}'`, ""].join("\n"));
  // 개발자 셸의 비밀값이 섞이지 않게 환경을 고정한다.
  const result = spawnSync("bash", [`${dir}/run-backend.sh`], { encoding: "utf8", env: { PATH: "/usr/bin:/bin", DEPLOY_ROOT: work } });
  assert.equal(result.status, 0, readFileSync(join(work, "logs", "backend.log"), "utf8"));
  const names = readFileSync(seen, "utf8").split("\n");
  for (const name of ["DB_URL", "DB_USERNAME", "DB_PASSWORD"]) assert.ok(names.includes(name), name);
  for (const name of ["MYSQL_PASSWORD", "MYSQL_ROOT_PASSWORD"]) assert.ok(!names.includes(name), name);
});

test("Caddy는 오류 안내를 포함한 모든 응답에 보안 헤더를 붙인다", () => {
  const caddy = readFileSync(`${dir}/Caddyfile.noctide`, "utf8");
  // 사이트 블록 바로 아래(route·handle_errors 밖)에 두어야 정적 파일·API·오류 안내에 모두 붙는다.
  const block = caddy.match(/\n\theader \{\n((?:\t\t[^\n]*\n)+)\t\}\n/);
  assert.ok(block, "사이트 수준 header 블록이 있어야 한다");
  assert.ok(caddy.indexOf(block[0]) < caddy.indexOf("route {"));
  const headers = Object.fromEntries(block[1].trim().split("\n").map((line) => {
    const [, name, value] = line.trim().match(/^(\S+) "([^"]*)"( defer)?$/) || [];
    return [name, value];
  }));
  assert.deepEqual(headers, {
    "Strict-Transport-Security": "max-age=31536000",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), payment=(), usb=(), geolocation=(self)",
  });
});

test("주소가 바뀌지 않는 진입 파일과 앱 자산은 받을 때마다 원본에 다시 확인하게 낸다", () => {
  const caddy = readFileSync(`${dir}/Caddyfile.noctide`, "utf8");
  // 앱 자산(/assets/*: 분류 그림·글꼴)은 내용이 바뀌어도 주소가 같다. 이 머리가 없으면 Cloudflare가 옛 파일을 계속 내어 준다.
  const recheck = caddy.match(/@entry path ([^\n]+)\n\s*header @entry Cache-Control "no-cache"/);
  assert.ok(recheck, "다시 확인할 경로와 no-cache 머리가 함께 있어야 한다");
  assert.deepEqual(recheck[1].split(" "), ["/", "/index.html", "/flutter_bootstrap.js", "/flutter_service_worker.js", "/version.json", "/assets/*"]);
});

test("백엔드를 다시 띄우는 동안만 업데이트 중 표시를 두고, 끝나면(성공·실패 모두) 지운다", () => {
  const work = mkdtempSync(join(tmpdir(), "noctide-"));
  const root = join(work, "root");
  const flag = join(root, ".maintenance");
  const seen = join(work, "seen-during-web-deploy");
  const first = bundle(work, "first", { REVISION: `${SHA}\n`, "backend.jar": "jar1", "web/index.html": "<p>1</p>" });
  // 재시작 명령은 표시 파일이 있을 때만 성공한다.
  let result = receive(root, first, SHA, { DEPLOY_RESTART: `test -f "${flag}"` });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(existsSync(flag), false);
  // 웹 전용 배포는 백엔드를 재시작하지 않으므로 표시를 만들지 않는다.
  const web = bundle(work, "web", { REVISION: `${SHA2}\n`, "web/index.html": "<p>2</p>" });
  result = receive(root, web, SHA2, { DEPLOY_WEB_ONLY: "1", DEPLOY_RESTART: "exit 9",
    DEPLOY_HEALTH: `if test -e "${flag}"; then touch "${seen}"; fi; true` });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(existsSync(seen), false);
  // 강제 종료된 배포가 남긴 표시는 다음 배포(웹 전용 포함)가 시작할 때 지운다.
  writeFileSync(flag, "");
  result = receive(root, web, SHA2, { DEPLOY_WEB_ONLY: "1", DEPLOY_RESTART: "exit 9" });
  assert.equal(result.status, 0, result.stderr);
  assert.equal(existsSync(flag), false);
  // 표시를 만들거나 지우지 못해도(같은 이름의 폴더) 배포는 끝나고 잠금은 풀린다.
  mkdirSync(flag);
  result = receive(root, first, SHA);
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stderr, /경고: 업데이트 중 표시/);
  assert.equal(existsSync(join(root, ".lock")), false);
  rmSync(flag, { recursive: true });
  // 새 릴리스가 뜨지 않아 되돌려도 표시는 지운다.
  const bad = bundle(work, "bad", { REVISION: `${SHA2}\n`, "backend.jar": "jar2" });
  result = receive(root, bad, SHA2, { DEPLOY_HEALTH: "false", DEPLOY_HEALTH_SECONDS: "1" });
  assert.equal(result.status, 4, result.stderr);
  assert.equal(existsSync(flag), false);
});

test("Caddy는 백엔드·웹을 처리하지 못할 때만 업데이트 중(표시가 있을 때)·일시 장애를 알린다", () => {
  const caddy = readFileSync(`${dir}/Caddyfile.noctide`, "utf8");
  const errors = caddy.slice(caddy.indexOf("handle_errors {"));
  assert.ok(caddy.indexOf("handle_errors {") > caddy.indexOf("route {"), "오류 안내는 정상 경로 뒤에 둔다");
  assert.match(errors, /@updating file \{\s*root __ROOT__\s*try_files \/\.maintenance\s*\}/);
  assert.match(errors, /respond @updating `\{"error":\{"code":"MAINTENANCE",[^`]*"retryable":true\}\}` 503/);
  assert.match(errors, /respond `\{"error":\{"code":"SERVICE_UNAVAILABLE",[^`]*"retryable":true\}\}` 503/);
  assert.match(errors, /header Retry-After "10"/);
  assert.match(errors, /root \* __ROOT__\/shared\s*rewrite \* \/maintenance\.html[\s\S]*file_server \{\s*status 503\s*\}/);
  // 안내는 연결 실패(502~504)인 API와 404·5xx인 화면에만 쓰고, 그 밖의 오류는 그대로 둔다.
  assert.match(errors, /@api \{\s*path \/api\/\*\s*expression `\{err\.status_code\} >= 502 && \{err\.status_code\} <= 504`\s*\}/);
  assert.match(errors, /@web \{\s*not path \/api\/\*\s*expression `\{err\.status_code\} == 404 \|\| \{err\.status_code\} >= 500`\s*\}/);
  assert.match(errors, /handle @web \{/);
  assert.match(errors, /\n\t\thandle \{\s*respond "\{err\.status_code\} \{err\.status_text\}" \{err\.status_code\}\s*\}/);
  // 오류 안내가 백엔드로 새 경로를 열지 않는다.
  assert.equal((caddy.match(/reverse_proxy/g) || []).length, 1);
  for (const body of errors.match(/`\{"[^`]*`/g)) JSON.parse(body.slice(1, -1));
});

test("업데이트 중 화면은 외부 파일 없이 열리고 사이트가 열리면 스스로 새로 고친다", () => {
  const page = readFileSync(`${dir}/maintenance.html`, "utf8");
  assert.doesNotMatch(page, /<(script|link|img)[^>]+(src|href)=/);
  assert.match(page, /fetch\(location\.href, \{ method: 'HEAD', cache: 'no-store', signal: abort\.signal \}\)/);
  assert.match(page, /location\.reload\(\)/);
  assert.match(page, /new AbortController\(\)[\s\S]*abort\.abort\(\), 8000\)[\s\S]*signal: abort\.signal/);
  assert.match(page, /prefers-reduced-motion:reduce/);
  const setup = readFileSync(`${dir}/setup.sh`, "utf8");
  assert.match(setup, /install -m 600 "\$HERE\/maintenance\.html" "\$ROOT\/shared\/maintenance\.html"/);
});

test("CI는 python·backend를 동시에 돌리고 check가 둘 다 성공했을 때만 통과한다", () => {
  const ci = readFileSync(".github/workflows/ci.yml", "utf8");
  for (const job of ["python", "backend", "check"]) assert.match(ci, new RegExp(`\\n  ${job}:\\n    name: ${job}\\n`), job);
  const check = ci.slice(ci.indexOf("\n  check:"), ci.indexOf("\n  deploy:"));
  assert.match(check, /needs: \[python, backend\]/);
  assert.match(check, /if: always\(\)/);
  assert.match(check, /test "\$PYTHON_RESULT" = success\n\s*test "\$BACKEND_RESULT" = success/);
  // 배포가 받는 JAR은 backend 작업이 보관한다.
  const backend = ci.slice(ci.indexOf("\n  backend:"), ci.indexOf("\n  check:"));
  assert.match(backend, /name: backend-\$\{\{ github\.sha \}\}/);
});

test("배포 작업은 develop 푸시에서 check 뒤에만 돌고 주소·키를 저장소에 두지 않는다", () => {
  const ci = readFileSync(".github/workflows/ci.yml", "utf8");
  const job = ci.slice(ci.indexOf("\n  deploy:"));
  assert.match(job, /needs: check/);
  assert.match(job, /if: github\.event_name == 'push' && github\.ref == 'refs\/heads\/develop'/);
  assert.match(job, /environment: noctide/);
  assert.match(job, /StrictHostKeyChecking=yes/);
  // 옛 커밋이 늦게 끝나도 최신 배포를 덮지 않게, 보내는 단계는 develop 최신 커밋일 때만 돈다.
  assert.match(job, /git ls-remote origin refs\/heads\/develop/);
  for (const step of ["download-artifact", "배포 묶음 만들기", "맥미니로 보내기"]) {
    const at = job.indexOf(step);
    assert.ok(at > 0 && job.slice(at, at + 200).includes("SKIP_DEPLOY != '1'"), step);
  }
  const text = ci + readFileSync(`${dir}/README.md`, "utf8") + readFileSync(`${dir}/setup.sh`, "utf8");
  const addresses = (text.match(/\b\d{1,3}(?:\.\d{1,3}){3}\b(?!\/)/g) || []).filter((ip) => ip !== "127.0.0.1");
  assert.deepEqual(addresses, []);
  assert.match(ci, /cancel-in-progress: \$\{\{ github\.event_name == 'pull_request' \}\}/);
  // 웹은 WEB_DEPLOY_OWNER가 develop일 때만 만들고(기본은 프런트 api 브랜치가 담당), 화면 모드는 api다.
  assert.match(job, /FRONTEND_DATA_MODE: api/);
  assert.match(job, /env\.WEB_DEPLOY_OWNER == 'develop' && hashFiles\('frontend\/pubspec\.yaml'\)/);
  assert.match(job, /secrets\.KAKAO_MAP_JS_KEY/);
  // 다른 배포의 잠금(종료 3)이면 최신 커밋을 다시 보고 재시도한다.
  assert.match(job, /\[ "\$status" -ne 3 \] && exit "\$status"/);
});

test("배포 작업은 tailnet 자격이 있을 때만 러너를 tag:ci로 붙이고 호스트 키는 DEPLOY_HOST 이름으로 대조한다", () => {
  const ci = readFileSync(".github/workflows/ci.yml", "utf8");
  // OIDC 토큰 권한은 배포 작업에만 준다.
  assert.equal(ci.match(/id-token: write/g).length, 1);
  const job = ci.slice(ci.indexOf("\n  deploy:"));
  assert.match(job, /permissions:\n\s+contents: read\n\s+id-token: write/);
  // 액션은 커밋 SHA로 고정하고, 자격이나 tailnet 주소가 없으면 연결 단계를 건너뛰어 공인 주소로 보낸다.
  const step = job.slice(job.indexOf("- name: Tailscale 연결"), job.indexOf("- name: 맥미니로 보내기"));
  assert.match(step, /if: env\.SKIP_DEPLOY != '1' && env\.TS_OAUTH_CLIENT_ID != '' && env\.DEPLOY_TS_HOST != ''\n/);
  assert.match(job, /\n    env:\n[^-]*?\n      DEPLOY_TS_HOST: \$\{\{ secrets\.DEPLOY_TS_HOST \}\}\n/);
  assert.match(step, /uses: tailscale\/github-action@[0-9a-f]{40} /);
  assert.match(step, /tags: tag:ci\n/);
  assert.match(step, /args: --accept-dns=false/);
  assert.match(job, /if \[ -n "\$TS_OAUTH_CLIENT_ID" \] && \[ -n "\$DEPLOY_TS_HOST" \]; then host="\$DEPLOY_TS_HOST"; fi/);
  assert.match(job, /-o HostKeyAlias="\$DEPLOY_HOST" "\$DEPLOY_USER@\$host"/);
});
