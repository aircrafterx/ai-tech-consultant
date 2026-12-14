import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, it } from "node:test";

import { InboxDB } from "../src/db.js";
import { InboxLLMBackend } from "../src/gemini.js";
import { createApp } from "../src/index.js";
import {
  AgentMetricsResponse,
  EmailIntent,
  FeedbackResponse,
  GoldenExampleRecord,
  IngestEmailResponse,
  LearnedRuleRecord,
  Task1AskResponse,
} from "../src/types.js";

class FakeInboxLLM implements InboxLLMBackend {
  public draftCalls: Array<{
    intent: EmailIntent;
    learnedRules: LearnedRuleRecord[];
    goldenExamples: GoldenExampleRecord[];
  }> = [];

  async classifyIntent(input: {
    subject: string;
    body: string;
    isFollowUp: boolean;
  }): Promise<EmailIntent> {
    const text = `${input.subject} ${input.body}`.toLowerCase();
    if (text.includes("refund")) return "refund";
    if (text.includes("quote") || text.includes("pricing")) return "quote";
    if (text.includes("complaint")) return "complaint";
    if (input.isFollowUp) return "follow-up";
    return "how-to";
  }

  async draftReply(input: {
    customerEmail: string;
    subject: string;
    body: string;
    intent: EmailIntent;
    kbResult: Task1AskResponse;
    learnedRules: LearnedRuleRecord[];
    goldenExamples: GoldenExampleRecord[];
    isFollowUp: boolean;
  }): Promise<string> {
    this.draftCalls.push({
      intent: input.intent,
      learnedRules: [...input.learnedRules],
      goldenExamples: [...input.goldenExamples],
    });

    const citation = input.kbResult.sources[0]?.url ?? "";
    const hasBillingRule = input.learnedRules.some((r) =>
      r.rule_text.toLowerCase().includes("30-day")
    );

    if (input.intent === "refund" && hasBillingRule) {
      return (
        "Hi there, thanks for reaching out! Under our 30-day refund policy, " +
        "please share your invoice ID and we will process your refund right away. " +
        `Reference: ${citation}`
      ).trim();
    }

    if (input.intent === "refund") {
      return (
        "Hello, we received your message about billing. " +
        "Our team can look into your account details and follow up soon."
      );
    }

    return (
      `Hi there! ${input.kbResult.answer} ` +
      (citation ? `Source: ${citation}` : "")
    ).trim();
  }

  async extractLearnedRule(input: {
    intent: EmailIntent;
    subject: string;
    customerBody: string;
    aiDraft: string;
    finalText: string;
  }): Promise<string> {
    return "Always state the 30-day refund policy upfront and ask for the customer's invoice ID.";
  }
}

interface TestHarness {
  task2BaseUrl: string;
  task1Calls: Array<{ question: string; caller?: string }>;
  llm: FakeInboxLLM;
  cleanup: () => Promise<void>;
}

async function startHarness(): Promise<TestHarness> {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "task2-inbox-test-"));
  const dbPath = path.join(tmpDir, "inbox.db");
  const task1Calls: Array<{ question: string; caller?: string }> = [];

  // Mock Task 1 HTTP server verifying strict HTTP communication over localhost.
  const task1Server = http.createServer((req, res) => {
    if (req.method === "GET" && req.url === "/health") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          status: "ok",
          service: "task1-knowledge-brain",
          kb_articles: 12,
          kb_chunks: 40,
          pending_human_tasks: 0,
        })
      );
      return;
    }

    if (req.method === "POST" && req.url === "/ask") {
      let body = "";
      req.on("data", (chunk) => {
        body += chunk;
      });
      req.on("end", () => {
        const parsed = JSON.parse(body) as { question: string; caller?: string };
        task1Calls.push(parsed);
        const q = parsed.question.toLowerCase();

        let payload: Task1AskResponse;
        if (q.includes("custom enterprise sla") || q.includes("unknown policy")) {
          payload = {
            answer: "I don't know based on the current Brilliant Directories help center documentation.",
            confidence: 0.21,
            sources: [],
            needs_human: true,
            human_task_id: "ht-unknown-999",
          };
        } else if (q.includes("refund")) {
          payload = {
            answer: "Billing requests are handled by the account team.",
            confidence: 0.88,
            sources: [
              {
                title: "Billing & Plan Management",
                url: "https://support.brilliantdirectories.com/support/solutions/articles/200-billing",
                snippet: "Manage plan billing and invoices.",
                image_descriptions: [],
              },
            ],
            needs_human: false,
            human_task_id: null,
          };
        } else {
          payload = {
            answer: "Go to Finance > Membership Plans and enable the Free Trial toggle.",
            confidence: 0.94,
            sources: [
              {
                title: "Configure Membership Plans",
                url: "https://support.brilliantdirectories.com/support/solutions/articles/101-membership-plans",
                snippet: "Enable trial toggle in Finance > Membership Plans.",
                image_descriptions: [
                  "Admin screenshot shows Enable Trial Toggle ON.",
                ],
              },
            ],
            needs_human: false,
            human_task_id: null,
          };
        }

        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify(payload));
      });
      return;
    }

    res.writeHead(404);
    res.end();
  });

  await new Promise<void>((resolve) => task1Server.listen(0, "127.0.0.1", resolve));
  const task1Addr = task1Server.address() as { port: number };
  const task1BaseUrl = `http://127.0.0.1:${task1Addr.port}`;

  const llm = new FakeInboxLLM();
  const db = await InboxDB.open(dbPath);
  const { app } = await createApp({
    config: { task1BaseUrl, dbPath, followupHours: 48 },
    db,
    llm,
  });

  const task2Server = http.createServer(app);
  await new Promise<void>((resolve) => task2Server.listen(0, "127.0.0.1", resolve));
  const task2Addr = task2Server.address() as { port: number };
  const task2BaseUrl = `http://127.0.0.1:${task2Addr.port}`;

  return {
    task2BaseUrl,
    task1Calls,
    llm,
    cleanup: async () => {
      await new Promise<void>((resolve) => task2Server.close(() => resolve()));
      await new Promise<void>((resolve) => task1Server.close(() => resolve()));
      db.close();
      fs.rmSync(tmpDir, { recursive: true, force: true });
    },
  };
}

describe("Task 2 Inbox Agent", () => {
  let harness: TestHarness;

  beforeEach(async () => {
    harness = await startHarness();
  });

  afterEach(async () => {
    await harness.cleanup();
  });

  it("pulls facts from Task 1 over HTTP and drafts a cited how-to reply", async () => {
    const healthRes = await fetch(`${harness.task2BaseUrl}/health`);
    assert.equal(healthRes.status, 200);
    const health = (await healthRes.json()) as {
      status: string;
      task1: { reachable: boolean; kb_articles: number };
    };
    assert.equal(health.status, "ok");
    assert.equal(health.task1.reachable, true);
    assert.equal(health.task1.kb_articles, 12);

    const ingestRes = await fetch(`${harness.task2BaseUrl}/emails/ingest`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        thread_id: "thread-howto-1",
        customer_email: "alice@example.com",
        subject: "How to enable membership trial?",
        body: "Where do I turn on the free trial toggle for membership plans?",
      }),
    });

    assert.equal(ingestRes.status, 201);
    const payload = (await ingestRes.json()) as IngestEmailResponse;

    assert.equal(harness.task1Calls.length, 1);
    assert.equal(harness.task1Calls[0].caller, "task2-inbox-agent");
    assert.equal(payload.email.intent, "how-to");
    assert.equal(payload.email.status, "DRAFTED");
    assert.equal(payload.needs_human, false);
    assert.equal(payload.draft.auto_send_eligible, false);
    assert.equal(payload.draft.citations.length, 1);
    assert.ok(
      payload.draft.ai_draft.includes(
        "https://support.brilliantdirectories.com/support/solutions/articles/101-membership-plans"
      )
    );
  });

  it("escalates cleanly to NEEDS_HUMAN when Task 1 returns needs_human=true", async () => {
    const ingestRes = await fetch(`${harness.task2BaseUrl}/emails/ingest`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        thread_id: "thread-policy-1",
        customer_email: "bob@example.com",
        subject: "Unknown policy question",
        body: "Do you offer a custom enterprise SLA with dedicated on-prem hosting?",
      }),
    });

    assert.equal(ingestRes.status, 201);
    const payload = (await ingestRes.json()) as IngestEmailResponse;

    assert.equal(payload.email.status, "NEEDS_HUMAN");
    assert.equal(payload.needs_human, true);
    assert.equal(payload.human_task_id, "ht-unknown-999");
    assert.equal(payload.draft.auto_send_eligible, false);
    assert.ok(payload.draft.ai_draft.includes("ht-unknown-999"));

    const followupsRes = await fetch(`${harness.task2BaseUrl}/followups`);
    assert.equal(followupsRes.status, 200);
    const followups = (await followupsRes.json()) as {
      total: number;
      followups: Array<{ thread_id: string; status: string }>;
    };
    assert.equal(followups.total, 1);
    assert.equal(followups.followups[0].thread_id, "thread-policy-1");
    assert.equal(followups.followups[0].status, "NEEDS_HUMAN");
  });

  it("learns a rule from human edit, injects it into next draft, and reduces edit distance in /metrics", async () => {
    // 1. First refund email -> AI draft lacks 30-day policy & invoice ID ask.
    const firstIngestRes = await fetch(`${harness.task2BaseUrl}/emails/ingest`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        thread_id: "thread-refund-1",
        customer_email: "carol@example.com",
        subject: "Refund request",
        body: "Can I get a refund for my last payment?",
      }),
    });
    const firstIngest = (await firstIngestRes.json()) as IngestEmailResponse;
    assert.equal(firstIngest.email.intent, "refund");
    assert.equal(firstIngest.applied_rules_count, 0);

    // Human edits significantly -> triggers rule extraction into learned_rules.
    const approvedReply =
      "Hi there, thanks for reaching out! Under our 30-day refund policy, " +
      "please share your invoice ID and we will process your refund right away. " +
      "Reference: https://support.brilliantdirectories.com/support/solutions/articles/200-billing";

    const firstFeedbackRes = await fetch(
      `${harness.task2BaseUrl}/drafts/${firstIngest.draft.id}/feedback`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "EDIT",
          final_text: approvedReply,
        }),
      }
    );
    assert.equal(firstFeedbackRes.status, 200);
    const firstFeedback = (await firstFeedbackRes.json()) as FeedbackResponse;
    assert.equal(firstFeedback.draft.action_type, "EDITED");
    assert.ok((firstFeedback.draft.edit_distance_ratio ?? 0) > 0.3);
    assert.ok(firstFeedback.learned_rule !== null);
    assert.ok(firstFeedback.learned_rule!.rule_text.includes("30-day"));
    assert.equal(firstFeedback.golden_example_saved, true);

    // 2. Second similar refund email -> rule + golden example are injected into prompt.
    const secondIngestRes = await fetch(`${harness.task2BaseUrl}/emails/ingest`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        thread_id: "thread-refund-2",
        customer_email: "dave@example.com",
        subject: "Need a refund",
        body: "I accidentally upgraded yesterday and need a refund.",
      }),
    });
    const secondIngest = (await secondIngestRes.json()) as IngestEmailResponse;
    assert.equal(secondIngest.applied_rules_count, 1);
    assert.equal(secondIngest.applied_examples_count, 1);
    assert.equal(harness.llm.draftCalls[1].learnedRules.length, 1);
    assert.equal(harness.llm.draftCalls[1].goldenExamples.length, 1);

    // Human approves untouched -> edit_distance_ratio == 0.
    const secondFeedbackRes = await fetch(
      `${harness.task2BaseUrl}/drafts/${secondIngest.draft.id}/feedback`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          action: "SEND_AS_IS",
          final_text: secondIngest.draft.ai_draft,
        }),
      }
    );
    assert.equal(secondFeedbackRes.status, 200);
    const secondFeedback = (await secondFeedbackRes.json()) as FeedbackResponse;
    assert.equal(secondFeedback.draft.action_type, "SENT_AS_IS");
    assert.equal(secondFeedback.draft.edit_distance_ratio, 0);

    // 3. Verify GET /metrics proves learning improvement over time.
    const metricsRes = await fetch(`${harness.task2BaseUrl}/metrics`);
    assert.equal(metricsRes.status, 200);
    const metrics = (await metricsRes.json()) as AgentMetricsResponse;

    assert.equal(metrics.total_emails, 2);
    assert.equal(metrics.total_sent_drafts, 2);
    assert.equal(metrics.one_click_approval_rate, 0.5);
    assert.equal(metrics.active_learned_rules, 1);
    assert.equal(metrics.golden_examples_count, 2);
    assert.ok(metrics.avg_edit_distance_first_half !== null);
    assert.ok(metrics.avg_edit_distance_second_half !== null);
    assert.ok(
      metrics.avg_edit_distance_first_half! > metrics.avg_edit_distance_second_half!
    );
    assert.ok((metrics.edit_distance_reduction ?? 0) > 0);
  });

  it("persists SQLite state to disk via sql.js export", async () => {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "task2-persist-"));
    const persistPath = path.join(tmpDir, "inbox.db");
    try {
      const db1 = await InboxDB.open(persistPath);
      db1.createEmailAndDraft({
        threadId: "persist-thread",
        customerEmail: "eve@example.com",
        subject: "Persistence check",
        body: "Testing sql.js disk export.",
        intent: "how-to",
        status: "DRAFTED",
        followupDueAt: null,
        aiDraft: "Draft reply",
        kbConfidence: 0.9,
        citations: [],
        autoSendEligible: false,
      });
      db1.close();

      assert.equal(fs.existsSync(persistPath), true);
      const db2 = await InboxDB.open(persistPath);
      const rows = db2.getEmailsByThread("persist-thread");
      assert.equal(rows.length, 1);
      assert.equal(rows[0].subject, "Persistence check");
      db2.close();
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });
});
