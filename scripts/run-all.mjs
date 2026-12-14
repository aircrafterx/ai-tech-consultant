import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, "..");
const IS_WIN = process.platform === "win32";

function loadDotEnv(envPath) {
  if (!fs.existsSync(envPath)) {
    console.error(
      `[launcher] Missing .env file at ${envPath}.\n` +
        `           Run: Copy-Item .env.example .env (Windows) or cp .env.example .env (Unix), then set GEMINI_API_KEY.`
    );
    process.exit(1);
  }

  const lines = fs.readFileSync(envPath, "utf8").split(/\r?\n/);
  for (const raw of lines) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const eqIdx = line.indexOf("=");
    if (eqIdx < 1) continue;
    const key = line.slice(0, eqIdx).trim();
    let val = line.slice(eqIdx + 1).trim();
    if (
      (val.startsWith('"') && val.endsWith('"')) ||
      (val.startsWith("'") && val.endsWith("'"))
    ) {
      val = val.slice(1, -1);
    }
    if (!process.env[key]) {
      process.env[key] = val;
    }
  }

  if (!process.env.GEMINI_API_KEY || !process.env.GEMINI_API_KEY.trim()) {
    console.error(
      "[launcher] GEMINI_API_KEY is empty in .env. Please add a valid Gemini API key before running npm start."
    );
    process.exit(1);
  }
}

function pipePrefixed(stream, prefix, target) {
  if (!stream) return;
  const rl = readline.createInterface({ input: stream, crlfDelay: Infinity });
  rl.on("line", (line) => {
    target.write(`${prefix} ${line}\n`);
  });
}

async function waitForHealth(name, url, child, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new Error(`${name} exited prematurely with code ${child.exitCode}`);
    }
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(1500) });
      if (res.ok) {
        return await res.json();
      }
    } catch {
      // Retry until timeout.
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`Timed out waiting for ${name} health check at ${url}`);
}

function killProcessTree(child) {
  if (!child || child.pid == null || child.exitCode !== null) return;
  if (IS_WIN) {
    spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], {
      stdio: "ignore",
    });
  } else {
    try {
      process.kill(-child.pid, "SIGTERM");
    } catch {
      child.kill("SIGTERM");
    }
  }
}

loadDotEnv(path.join(REPO_ROOT, ".env"));

const TASK1_PORT = process.env.TASK1_PORT || "8000";
const TASK2_PORT = process.env.TASK2_PORT || "3001";
const TASK3_PORT = process.env.TASK3_PORT || "8002";
process.env.TASK1_BASE_URL = `http://127.0.0.1:${TASK1_PORT}`;

const uvicornBin = IS_WIN
  ? path.join(REPO_ROOT, "task1-knowledge-brain", ".venv", "Scripts", "uvicorn.exe")
  : path.join(REPO_ROOT, "task1-knowledge-brain", ".venv", "bin", "uvicorn");

// Declarative service registry: uncomment Task 3 below when ready to launch it together.
const SERVICES = [
  {
    name: "task1-kb",
    prefix: "[task1-kb]",
    cwd: path.join(REPO_ROOT, "task1-knowledge-brain"),
    command: uvicornBin,
    args: ["app.main:app", "--host", "127.0.0.1", "--port", TASK1_PORT],
    shell: false,
    healthUrl: `http://127.0.0.1:${TASK1_PORT}/health`,
    verifyPath: uvicornBin,
    setupHint: "Run 'make setup' or install task1-knowledge-brain/.venv first.",
  },
  {
    name: "task2-inbox",
    prefix: "[task2-inbox]",
    cwd: path.join(REPO_ROOT, "task2-inbox-agent"),
    command: "npx",
    args: ["tsx", "src/index.ts"],
    shell: IS_WIN,
    healthUrl: `http://127.0.0.1:${TASK2_PORT}/health`,
    verifyPath: path.join(REPO_ROOT, "task2-inbox-agent", "node_modules"),
    setupHint: "Run 'npm install' inside task2-inbox-agent/ first.",
  },
  // {
  //   name: "task3-sow",
  //   prefix: "[task3-sow]",
  //   cwd: path.join(REPO_ROOT, "task3-meeting-to-sow"),
  //   command: IS_WIN
  //     ? path.join(REPO_ROOT, "task3-meeting-to-sow", ".venv", "Scripts", "uvicorn.exe")
  //     : path.join(REPO_ROOT, "task3-meeting-to-sow", ".venv", "bin", "uvicorn"),
  //   args: ["app.main:app", "--host", "127.0.0.1", "--port", TASK3_PORT],
  //   shell: false,
  //   healthUrl: `http://127.0.0.1:${TASK3_PORT}/health`,
  //   verifyPath: path.join(REPO_ROOT, "task3-meeting-to-sow"),
  //   setupHint: "Create task3-meeting-to-sow/.venv first.",
  // },
];

const children = [];
let shuttingDown = false;

function shutdown(exitCode = 0) {
  if (shuttingDown) return;
  shuttingDown = true;
  console.log("\n[launcher] Shutting down all services...");
  for (const { proc } of [...children].reverse()) {
    killProcessTree(proc);
  }
  process.exit(exitCode);
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));

async function main() {
  for (const svc of SERVICES) {
    if (!fs.existsSync(svc.verifyPath)) {
      console.error(`[launcher] Missing dependency for ${svc.name}: ${svc.verifyPath}`);
      console.error(`           ${svc.setupHint}`);
      process.exit(1);
    }
  }

  for (const svc of SERVICES) {
    console.log(`[launcher] Starting ${svc.name} in ${svc.cwd}...`);
    const child = spawn(svc.command, svc.args, {
      cwd: svc.cwd,
      env: process.env,
      shell: svc.shell,
      detached: !IS_WIN,
      stdio: ["ignore", "pipe", "pipe"],
    });

    children.push({ name: svc.name, proc: child });
    pipePrefixed(child.stdout, svc.prefix, process.stdout);
    pipePrefixed(child.stderr, svc.prefix, process.stderr);

    child.on("exit", (code, signal) => {
      if (!shuttingDown) {
        console.error(
          `[launcher] ${svc.name} exited unexpectedly (code=${code}, signal=${signal}). Stopping remaining services.`
        );
        shutdown(code && code !== 0 ? code : 1);
      }
    });

    if (svc.healthUrl) {
      const health = await waitForHealth(svc.name, svc.healthUrl, child);
      console.log(
        `[launcher] ${svc.name} healthy at ${svc.healthUrl} (${JSON.stringify(health)})`
      );
    }
  }

  console.log(
    `\n[launcher] All services running! Task 1: http://127.0.0.1:${TASK1_PORT} | Task 2: http://127.0.0.1:${TASK2_PORT}`
  );
  console.log("[launcher] Run 'npm run demo' in a second terminal, or press Ctrl+C to stop.\n");
}

main().catch((err) => {
  console.error(`[launcher] Startup failed: ${err instanceof Error ? err.message : String(err)}`);
  shutdown(1);
});
