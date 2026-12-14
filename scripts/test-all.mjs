import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, "..");
const IS_WIN = process.platform === "win32";

const pythonBin = IS_WIN
  ? path.join(REPO_ROOT, "task1-knowledge-brain", ".venv", "Scripts", "python.exe")
  : path.join(REPO_ROOT, "task1-knowledge-brain", ".venv", "bin", "python");

if (!fs.existsSync(pythonBin)) {
  console.error(`[test-all] Missing Task 1 virtualenv Python at ${pythonBin}`);
  process.exit(1);
}

console.log("\n=== [test:task1] Running Task 1 pytest suite ===");
const t1 = spawnSync(pythonBin, ["-m", "pytest", "-v"], {
  cwd: path.join(REPO_ROOT, "task1-knowledge-brain"),
  stdio: "inherit",
});
if (t1.status !== 0) {
  process.exit(t1.status ?? 1);
}

console.log("\n=== [test:task2] Running Task 2 test suite ===");
const t2 = spawnSync("npm", ["test"], {
  cwd: path.join(REPO_ROOT, "task2-inbox-agent"),
  shell: IS_WIN,
  stdio: "inherit",
});
if (t2.status !== 0) {
  process.exit(t2.status ?? 1);
}

console.log("\n[test-all] All Task 1 and Task 2 tests passed.");
