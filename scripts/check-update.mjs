import { execFileSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
import { fileURLToPath } from 'url';

const REPO_OWNER = 'MightyNight';
const REPO_NAME = 'NanoPi-Bypass-Router-Kit';
const DEFAULT_MODE = 'notify'; // 'notify' | 'silent' | 'off'
const CACHE_TTL_MS = 24 * 60 * 60 * 1000;
const TIMEOUT_MS = 4000;

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const args = process.argv.slice(2);
const hasFlag = (flag) => args.includes(flag);
function getArg(flag, fallback = '') {
  const idx = args.indexOf(flag);
  return idx !== -1 && args[idx + 1] ? args[idx + 1] : fallback;
}

const applyFlag = hasFlag('--apply');
const force = hasFlag('--force') || applyFlag;
const jsonOutput = hasFlag('--json');
const verbose = hasFlag('--verbose');
const rawMode = (applyFlag ? 'silent' : getArg('--mode', process.env.UPDATE_CHECK_MODE || DEFAULT_MODE)).toLowerCase();
const mode = ['notify', 'silent', 'off'].includes(rawMode) ? rawMode : DEFAULT_MODE;
const targetDir = path.resolve(getArg('--dir', path.resolve(__dirname, '..')));
const currentOverride = getArg('--current', '');

const disabledEnv = String(process.env.DISABLE_UPDATE_CHECK || '').toLowerCase();
if (mode === 'off' || disabledEnv === '1' || disabledEnv === 'true') {
  if (jsonOutput) {
    console.log(JSON.stringify({ status: 'disabled', hasUpdate: false, updated: false, mode }));
  }
  process.exit(0);
}

function normalizeVersion(v) {
  return String(v || '').trim().replace(/^v/i, '');
}

function parseSemver(v) {
  const clean = normalizeVersion(v);
  const m = clean.match(/^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?/);
  if (!m) return null;
  return { major: Number(m[1]), minor: Number(m[2]), patch: Number(m[3]), pre: m[4] || '' };
}

function compareSemver(a, b) {
  const pa = parseSemver(a);
  const pb = parseSemver(b);
  if (!pa || !pb) return 0;
  for (const key of ['major', 'minor', 'patch']) {
    if (pa[key] !== pb[key]) return pa[key] > pb[key] ? 1 : -1;
  }
  if (!pa.pre && !pb.pre) return 0;
  if (!pa.pre && pb.pre) return 1;
  if (pa.pre && !pb.pre) return -1;
  return pa.pre.localeCompare(pb.pre, undefined, { numeric: true });
}

function detectCurrentVersion(dir) {
  if (currentOverride) return normalizeVersion(currentOverride);
  const changelogPath = path.join(dir, 'CHANGELOG.md');
  if (fs.existsSync(changelogPath)) {
    const text = fs.readFileSync(changelogPath, 'utf8');
    const m = text.match(/^##\s+\[?(v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\]?/m);
    if (m) return normalizeVersion(m[1]);
  }
  try {
    const tag = execFileSync('git', ['-C', dir, 'describe', '--tags', '--abbrev=0'], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
    if (tag) return normalizeVersion(tag);
  } catch {
    // ignore
  }
  return '0.0.0';
}

function getCachePath() {
  const safeName = REPO_NAME.replace(/[^A-Za-z0-9._-]/g, '-').toLowerCase();
  return path.join(os.tmpdir(), `${safeName}-update-check.json`);
}

function readCache() {
  if (force) return null;
  const cachePath = getCachePath();
  if (!fs.existsSync(cachePath)) return null;
  try {
    const cached = JSON.parse(fs.readFileSync(cachePath, 'utf8'));
    if (cached && typeof cached.checkedAt === 'number' && Date.now() - cached.checkedAt < CACHE_TTL_MS) {
      return cached;
    }
  } catch {
    // ignore
  }
  return null;
}

function writeCache(data) {
  try {
    fs.writeFileSync(getCachePath(), JSON.stringify({ checkedAt: Date.now(), ...data }), 'utf8');
  } catch {
    // ignore
  }
}

async function fetchLatestFromGitHub() {
  const headers = { Accept: 'application/vnd.github+json', 'User-Agent': `${REPO_NAME}-update-checker` };
  try {
    const relRes = await fetch(`https://api.github.com/repos/${REPO_OWNER}/${REPO_NAME}/releases/latest`, {
      headers,
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    if (relRes.ok) {
      const rel = await relRes.json();
      if (rel?.tag_name) {
        return {
          latestVersion: normalizeVersion(rel.tag_name),
          releaseUrl: rel.html_url || `https://github.com/${REPO_OWNER}/${REPO_NAME}/releases/latest`,
          notes: String(rel.body || '').trim(),
        };
      }
    } else if (relRes.status === 404) {
      const tagRes = await fetch(`https://api.github.com/repos/${REPO_OWNER}/${REPO_NAME}/tags?per_page=1`, {
        headers,
        signal: AbortSignal.timeout(TIMEOUT_MS),
      });
      if (tagRes.ok) {
        const tags = await tagRes.json();
        if (Array.isArray(tags) && tags[0]?.name) {
          return {
            latestVersion: normalizeVersion(tags[0].name),
            releaseUrl: `https://github.com/${REPO_OWNER}/${REPO_NAME}/releases`,
            notes: '',
          };
        }
      }
    }
  } catch {
    return null;
  }
  return null;
}

function summarizeNotes(notes, maxLines = 4) {
  if (!notes) return [];
  return notes.split(/\r?\n/).map((l) => l.trim()).filter((l) => l && !l.startsWith('#')).slice(0, maxLines);
}

function trySilentGitUpdate(dir) {
  if (!fs.existsSync(path.join(dir, '.git'))) {
    return { updated: false, reason: '当前目录非 Git 仓库，已跳过自动拉取。' };
  }
  try {
    const dirty = execFileSync('git', ['-C', dir, 'status', '--porcelain'], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
    }).trim();
    if (dirty) {
      return { updated: false, reason: '检测到本地存在未提交修改，为避免覆盖已跳过自动更新。' };
    }
    execFileSync('git', ['-C', dir, 'pull', '--ff-only'], {
      encoding: 'utf8',
      env: { ...process.env, GIT_TERMINAL_PROMPT: '0', GCM_INTERACTIVE: 'never' },
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    return { updated: true, reason: '' };
  } catch {
    return { updated: false, reason: 'git pull --ff-only 未成功，请手动更新。' };
  }
}

async function main() {
  const currentVersion = detectCurrentVersion(targetDir);
  let info = readCache();
  if (!info) {
    info = await fetchLatestFromGitHub();
    if (!info) {
      if (jsonOutput) {
        console.log(JSON.stringify({ status: 'offline_or_skipped', currentVersion, hasUpdate: false, updated: false, mode }));
      }
      return;
    }
    writeCache(info);
  }

  const hasUpdate = compareSemver(info.latestVersion, currentVersion) > 0;
  if (!hasUpdate) {
    if (jsonOutput) {
      console.log(JSON.stringify({ status: 'up_to_date', currentVersion, latestVersion: info.latestVersion, hasUpdate: false, updated: false, mode, releaseUrl: info.releaseUrl }));
    } else if (verbose) {
      console.log(`✅ [${REPO_NAME}] 已是最新版本 (v${currentVersion})`);
    }
    return;
  }

  const notesPreview = summarizeNotes(info.notes);
  let updated = false;
  let skipReason = '';
  if (mode === 'silent') {
    const res = trySilentGitUpdate(targetDir);
    updated = res.updated;
    skipReason = res.reason;
  }

  if (jsonOutput) {
    console.log(JSON.stringify({ status: updated ? 'updated' : 'update_available', currentVersion, latestVersion: info.latestVersion, hasUpdate: true, updated, mode, releaseUrl: info.releaseUrl, notes: notesPreview, message: skipReason }));
    return;
  }

  if (updated) {
    console.log(`\n🔄 [${REPO_NAME}] 已自动更新: v${currentVersion} -> v${info.latestVersion}`);
    console.log(`   详情: ${info.releaseUrl}\n`);
  } else {
    console.log(`\n🔔 [${REPO_NAME}] 发现新版本: v${currentVersion} -> v${info.latestVersion}`);
    if (skipReason) console.log(`   说明: ${skipReason}`);
    notesPreview.forEach((line) => console.log(`     ${line}`));
    console.log(`   立即更新: node scripts/check-update.mjs --apply`);
    console.log(`   Release : ${info.releaseUrl}\n`);
  }
}

main().catch(() => process.exit(0));
