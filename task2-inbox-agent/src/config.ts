import path from "node:path";
import { fileURLToPath } from "node:url";
import dotenv from "dotenv";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

export const SERVICE_ROOT = path.resolve(__dirname, "..");
export const MONOREPO_ROOT = path.resolve(SERVICE_ROOT, "..");

// Load monorepo root .env without overriding already-set process.env values.
dotenv.config({ path: path.join(MONOREPO_ROOT, ".env"), override: false });

export interface AppConfig {
  port: number;
  task1BaseUrl: string;
  geminiApiKey: string;
  geminiModel: string;
  dbPath: string;
  followupHours: number;
}

export function getConfig(overrides: Partial<AppConfig> = {}): AppConfig {
  const defaultDb = path.join(SERVICE_ROOT, "data", "inbox.db");
  return {
    port: overrides.port ?? Number(process.env.TASK2_PORT || "3001"),
    task1BaseUrl: (
      overrides.task1BaseUrl ??
      process.env.TASK1_BASE_URL ??
      "http://localhost:8000"
    ).replace(/\/+$/, ""),
    geminiApiKey: (overrides.geminiApiKey ?? process.env.GEMINI_API_KEY ?? "").trim(),
    geminiModel: overrides.geminiModel ?? process.env.GEMINI_MODEL ?? "gemini-2.5-flash",
    dbPath: overrides.dbPath ?? process.env.INBOX_DB_PATH ?? defaultDb,
    followupHours: overrides.followupHours ?? Number(process.env.FOLLOWUP_HOURS || "48"),
  };
}
