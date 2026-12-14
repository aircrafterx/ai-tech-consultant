import path from "node:path";
import { fileURLToPath } from "node:url";
import express, { Express, Request, Response } from "express";

import { InboxAgent } from "./agent.js";
import { AppConfig, getConfig } from "./config.js";
import { InboxDB } from "./db.js";
import { GoogleGenAIInboxBackend, InboxLLMBackend } from "./gemini.js";
import { HttpKnowledgeClient, KnowledgeBrainClient } from "./kbClient.js";
import { FeedbackAction } from "./types.js";

const VALID_FEEDBACK_ACTIONS = new Set<FeedbackAction>([
  "SEND_AS_IS",
  "EDIT",
  "REWRITE",
]);

export interface CreateAppOptions {
  config?: Partial<AppConfig>;
  db?: InboxDB;
  kbClient?: KnowledgeBrainClient;
  llm?: InboxLLMBackend;
}

export async function createApp(options: CreateAppOptions = {}): Promise<{
  app: Express;
  db: InboxDB;
  agent: InboxAgent;
  config: AppConfig;
}> {
  const config = getConfig(options.config);
  const db = options.db ?? (await InboxDB.open(config.dbPath));
  const kbClient = options.kbClient ?? new HttpKnowledgeClient(config.task1BaseUrl);
  const llm =
    options.llm ??
    new GoogleGenAIInboxBackend(config.geminiApiKey, config.geminiModel);

  const agent = new InboxAgent(db, kbClient, llm, config);
  const app = express();
  app.use(express.json({ limit: "1mb" }));

  app.get("/health", async (_req: Request, res: Response) => {
    const task1 = await agent.getTask1Health();
    res.json({
      status: "ok",
      service: "task2-inbox-agent",
      port: config.port,
      task1_base_url: config.task1BaseUrl,
      task1,
    });
  });

  app.post("/emails/ingest", async (req: Request, res: Response) => {
    const { thread_id, customer_email, subject, body } = (req.body ?? {}) as Record<
      string,
      unknown
    >;

    if (
      typeof thread_id !== "string" ||
      !thread_id.trim() ||
      typeof customer_email !== "string" ||
      !customer_email.trim() ||
      typeof subject !== "string" ||
      !subject.trim() ||
      typeof body !== "string" ||
      !body.trim()
    ) {
      res.status(400).json({
        detail: "thread_id, customer_email, subject, and body are required non-empty strings.",
      });
      return;
    }

    try {
      const result = await agent.ingestEmail({
        thread_id: thread_id.trim(),
        customer_email: customer_email.trim(),
        subject: subject.trim(),
        body: body.trim(),
      });
      res.status(201).json(result);
    } catch (err) {
      res.status(502).json({
        detail: err instanceof Error ? err.message : "Failed to ingest email.",
      });
    }
  });

  app.get("/followups", (_req: Request, res: Response) => {
    const followups = agent.getFollowups();
    res.json({ followups, total: followups.length });
  });

  app.post("/drafts/:id/feedback", async (req: Request, res: Response) => {
    const draftId = String(req.params.id ?? "").trim();
    const { action, final_text } = (req.body ?? {}) as Record<string, unknown>;

    if (
      typeof action !== "string" ||
      !VALID_FEEDBACK_ACTIONS.has(action as FeedbackAction) ||
      typeof final_text !== "string" ||
      !final_text.trim()
    ) {
      res.status(400).json({
        detail: "action (SEND_AS_IS | EDIT | REWRITE) and non-empty final_text are required.",
      });
      return;
    }

    try {
      const result = await agent.submitFeedback(draftId, {
        action: action as FeedbackAction,
        final_text: final_text.trim(),
      });
      res.json(result);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg.startsWith("NOT_FOUND:")) {
        res.status(404).json({ detail: msg.replace("NOT_FOUND: ", "") });
        return;
      }
      if (msg.startsWith("ALREADY_FINALIZED:")) {
        res.status(409).json({ detail: msg.replace("ALREADY_FINALIZED: ", "") });
        return;
      }
      res.status(500).json({ detail: msg });
    }
  });

  app.get("/metrics", (_req: Request, res: Response) => {
    res.json(agent.getMetrics());
  });

  return { app, db, agent, config };
}

const isEntrypoint =
  Boolean(process.argv[1]) &&
  path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (isEntrypoint) {
  createApp()
    .then(({ app, config }) => {
      app.listen(config.port, () => {
        console.log(
          `task2-inbox-agent listening on http://localhost:${config.port} (Task 1: ${config.task1BaseUrl})`
        );
      });
    })
    .catch((err) => {
      console.error("Failed to start task2-inbox-agent:", err);
      process.exit(1);
    });
}
