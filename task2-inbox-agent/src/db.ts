import crypto from "node:crypto";
import fs from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import initSqlJs, { Database, SqlJsStatic, SqlValue } from "sql.js";

import {
  AgentMetricsResponse,
  DraftActionType,
  DraftRecord,
  EMAIL_INTENTS,
  EmailIntent,
  EmailRecord,
  EmailStatus,
  FollowupItem,
  GoldenExampleRecord,
  IntentMetrics,
  LearnedRuleRecord,
  SourceCitation,
} from "./types.js";

const require = createRequire(import.meta.url);
let sqlJsPromise: Promise<SqlJsStatic> | null = null;

function getSqlJs(): Promise<SqlJsStatic> {
  if (!sqlJsPromise) {
    const wasmPath = require.resolve("sql.js/dist/sql-wasm.wasm");
    const wasmDir = path.dirname(wasmPath);
    sqlJsPromise = initSqlJs({
      locateFile: (file: string) => path.join(wasmDir, file),
    });
  }
  return sqlJsPromise;
}

function nowIso(): string {
  return new Date().toISOString();
}

function mapDraftRow(row: Record<string, unknown>): DraftRecord {
  return {
    id: String(row.id),
    email_id: String(row.email_id),
    ai_draft: String(row.ai_draft),
    final_sent_text: row.final_sent_text === null ? null : String(row.final_sent_text),
    action_type: row.action_type as DraftActionType,
    edit_distance_ratio:
      row.edit_distance_ratio === null ? null : Number(row.edit_distance_ratio),
    kb_confidence: Number(row.kb_confidence),
    citations: JSON.parse(String(row.citations_json || "[]")) as SourceCitation[],
    auto_send_eligible: Boolean(Number(row.auto_send_eligible)),
    created_at: String(row.created_at),
    sent_at: row.sent_at === null ? null : String(row.sent_at),
  };
}

function mapEmailRow(row: Record<string, unknown>): EmailRecord {
  return {
    id: String(row.id),
    thread_id: String(row.thread_id),
    customer_email: String(row.customer_email),
    subject: String(row.subject),
    body: String(row.body),
    intent: row.intent as EmailIntent,
    status: row.status as EmailStatus,
    followup_due_at: row.followup_due_at === null ? null : String(row.followup_due_at),
    created_at: String(row.created_at),
  };
}

export class InboxDB {
  private readonly db: Database;
  private readonly dbPath: string;

  private constructor(db: Database, dbPath: string) {
    this.db = db;
    this.dbPath = dbPath;
    this.db.exec("PRAGMA foreign_keys = ON;");
    this.initSchema();
    this.persist();
  }

  static async open(dbPath: string): Promise<InboxDB> {
    const SQL = await getSqlJs();
    let initialBytes: Uint8Array | undefined;
    if (dbPath !== ":memory:") {
      fs.mkdirSync(path.dirname(dbPath), { recursive: true });
      if (fs.existsSync(dbPath)) {
        initialBytes = new Uint8Array(fs.readFileSync(dbPath));
      }
    }
    const db = initialBytes ? new SQL.Database(initialBytes) : new SQL.Database();
    return new InboxDB(db, dbPath);
  }

  close(): void {
    this.persist();
    this.db.close();
  }

  private persist(): void {
    if (this.dbPath === ":memory:") {
      return;
    }
    fs.writeFileSync(this.dbPath, Buffer.from(this.db.export()));
  }

  private queryAll(sql: string, params: SqlValue[] = []): Record<string, unknown>[] {
    const stmt = this.db.prepare(sql);
    try {
      if (params.length > 0) {
        stmt.bind(params);
      }
      const rows: Record<string, unknown>[] = [];
      while (stmt.step()) {
        rows.push(stmt.getAsObject() as Record<string, unknown>);
      }
      return rows;
    } finally {
      stmt.free();
    }
  }

  private queryOne(
    sql: string,
    params: SqlValue[] = []
  ): Record<string, unknown> | undefined {
    const rows = this.queryAll(sql, params);
    return rows[0];
  }

  private runSql(sql: string, params: SqlValue[] = []): void {
    this.db.run(sql, params);
  }

  private initSchema(): void {
    this.db.exec(`
      CREATE TABLE IF NOT EXISTS emails (
        id TEXT PRIMARY KEY,
        thread_id TEXT NOT NULL,
        customer_email TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        intent TEXT NOT NULL CHECK(intent IN ('how-to', 'refund', 'new-project', 'complaint', 'quote', 'follow-up')),
        status TEXT NOT NULL CHECK(status IN ('DRAFTED', 'NEEDS_HUMAN', 'SENT')),
        followup_due_at TEXT,
        created_at TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS drafts (
        id TEXT PRIMARY KEY,
        email_id TEXT NOT NULL REFERENCES emails(id) ON DELETE CASCADE,
        ai_draft TEXT NOT NULL,
        final_sent_text TEXT,
        action_type TEXT NOT NULL CHECK(action_type IN ('SENT_AS_IS', 'EDITED', 'REWRITTEN', 'PENDING')),
        edit_distance_ratio REAL,
        kb_confidence REAL NOT NULL,
        citations_json TEXT NOT NULL,
        auto_send_eligible INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        sent_at TEXT
      );

      CREATE TABLE IF NOT EXISTS learned_rules (
        id TEXT PRIMARY KEY,
        intent TEXT NOT NULL,
        rule_text TEXT NOT NULL,
        source_email_id TEXT NOT NULL REFERENCES emails(id) ON DELETE CASCADE,
        created_at TEXT NOT NULL
      );

      CREATE TABLE IF NOT EXISTS golden_examples (
        id TEXT PRIMARY KEY,
        intent TEXT NOT NULL,
        customer_query TEXT NOT NULL,
        approved_reply TEXT NOT NULL,
        created_at TEXT NOT NULL
      );

      CREATE INDEX IF NOT EXISTS idx_emails_thread ON emails(thread_id);
      CREATE INDEX IF NOT EXISTS idx_emails_intent ON emails(intent);
      CREATE INDEX IF NOT EXISTS idx_drafts_email ON drafts(email_id);
      CREATE INDEX IF NOT EXISTS idx_rules_intent ON learned_rules(intent);
      CREATE INDEX IF NOT EXISTS idx_examples_intent ON golden_examples(intent);
    `);
  }

  getEmailsByThread(threadId: string): EmailRecord[] {
    const rows = this.queryAll(
      "SELECT * FROM emails WHERE thread_id = ? ORDER BY created_at ASC",
      [threadId]
    );
    return rows.map(mapEmailRow);
  }

  getEmailById(emailId: string): EmailRecord | null {
    const row = this.queryOne("SELECT * FROM emails WHERE id = ?", [emailId]);
    return row ? mapEmailRow(row) : null;
  }

  getDraftById(draftId: string): DraftRecord | null {
    const row = this.queryOne("SELECT * FROM drafts WHERE id = ?", [draftId]);
    return row ? mapDraftRow(row) : null;
  }

  getIntentApprovalStats(intent: EmailIntent): { sentCount: number; sentAsIsCount: number } {
    const row = this.queryOne(
      `
      SELECT
        COUNT(*) AS sent_count,
        COALESCE(SUM(CASE WHEN d.action_type = 'SENT_AS_IS' THEN 1 ELSE 0 END), 0) AS sent_as_is_count
      FROM drafts d
      INNER JOIN emails e ON e.id = d.email_id
      WHERE e.intent = ? AND d.action_type != 'PENDING'
      `,
      [intent]
    );

    return {
      sentCount: Number(row?.sent_count ?? 0),
      sentAsIsCount: Number(row?.sent_as_is_count ?? 0),
    };
  }

  getLearnedRulesByIntent(intent: EmailIntent, limit = 10): LearnedRuleRecord[] {
    const rows = this.queryAll(
      "SELECT * FROM learned_rules WHERE intent = ? ORDER BY created_at DESC LIMIT ?",
      [intent, limit]
    );

    return rows.map((row) => ({
      id: String(row.id),
      intent: row.intent as EmailIntent,
      rule_text: String(row.rule_text),
      source_email_id: String(row.source_email_id),
      created_at: String(row.created_at),
    }));
  }

  getGoldenExamplesByIntent(intent: EmailIntent, limit = 5): GoldenExampleRecord[] {
    const rows = this.queryAll(
      "SELECT * FROM golden_examples WHERE intent = ? ORDER BY created_at DESC LIMIT ?",
      [intent, limit]
    );

    return rows.map((row) => ({
      id: String(row.id),
      intent: row.intent as EmailIntent,
      customer_query: String(row.customer_query),
      approved_reply: String(row.approved_reply),
      created_at: String(row.created_at),
    }));
  }

  createEmailAndDraft(params: {
    threadId: string;
    customerEmail: string;
    subject: string;
    body: string;
    intent: EmailIntent;
    status: EmailStatus;
    followupDueAt: string | null;
    aiDraft: string;
    kbConfidence: number;
    citations: SourceCitation[];
    autoSendEligible: boolean;
  }): { email: EmailRecord; draft: DraftRecord } {
    const emailId = crypto.randomUUID();
    const draftId = crypto.randomUUID();
    const now = nowIso();

    this.db.exec("BEGIN;");
    try {
      this.runSql("UPDATE emails SET followup_due_at = NULL WHERE thread_id = ?", [
        params.threadId,
      ]);

      this.runSql(
        `
        INSERT INTO emails (
          id, thread_id, customer_email, subject, body, intent, status, followup_due_at, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        `,
        [
          emailId,
          params.threadId,
          params.customerEmail,
          params.subject,
          params.body,
          params.intent,
          params.status,
          params.followupDueAt,
          now,
        ]
      );

      this.runSql(
        `
        INSERT INTO drafts (
          id, email_id, ai_draft, final_sent_text, action_type, edit_distance_ratio,
          kb_confidence, citations_json, auto_send_eligible, created_at, sent_at
        ) VALUES (?, ?, ?, NULL, 'PENDING', NULL, ?, ?, ?, ?, NULL)
        `,
        [
          draftId,
          emailId,
          params.aiDraft,
          params.kbConfidence,
          JSON.stringify(params.citations),
          params.autoSendEligible ? 1 : 0,
          now,
        ]
      );

      this.db.exec("COMMIT;");
    } catch (err) {
      this.db.exec("ROLLBACK;");
      throw err;
    }

    this.persist();
    const email = this.getEmailById(emailId)!;
    const draft = this.getDraftById(draftId)!;
    return { email, draft };
  }

  recordDraftFeedback(params: {
    draftId: string;
    actionType: Exclude<DraftActionType, "PENDING">;
    finalText: string;
    editDistanceRatio: number;
    followupDueAt: string;
    ruleText: string | null;
  }): {
    draft: DraftRecord;
    emailStatus: EmailStatus;
    learnedRule: LearnedRuleRecord | null;
  } {
    const existingDraft = this.getDraftById(params.draftId);
    if (!existingDraft) {
      throw new Error(`NOT_FOUND: Draft '${params.draftId}' not found.`);
    }
    if (existingDraft.action_type !== "PENDING") {
      throw new Error(`ALREADY_FINALIZED: Draft '${params.draftId}' already has feedback.`);
    }

    const email = this.getEmailById(existingDraft.email_id);
    if (!email) {
      throw new Error(`NOT_FOUND: Email '${existingDraft.email_id}' not found.`);
    }

    const now = nowIso();
    let insertedRule: LearnedRuleRecord | null = null;

    this.db.exec("BEGIN;");
    try {
      this.runSql(
        `
        UPDATE drafts
        SET final_sent_text = ?,
            action_type = ?,
            edit_distance_ratio = ?,
            sent_at = ?
        WHERE id = ?
        `,
        [
          params.finalText,
          params.actionType,
          params.editDistanceRatio,
          now,
          params.draftId,
        ]
      );

      this.runSql("UPDATE emails SET status = 'SENT', followup_due_at = ? WHERE id = ?", [
        params.followupDueAt,
        email.id,
      ]);

      if (params.ruleText) {
        const ruleId = crypto.randomUUID();
        this.runSql(
          "INSERT INTO learned_rules (id, intent, rule_text, source_email_id, created_at) VALUES (?, ?, ?, ?, ?)",
          [ruleId, email.intent, params.ruleText, email.id, now]
        );
        insertedRule = {
          id: ruleId,
          intent: email.intent,
          rule_text: params.ruleText,
          source_email_id: email.id,
          created_at: now,
        };
      }

      const exampleId = crypto.randomUUID();
      const customerQuery = `${email.subject}\n${email.body}`.trim();
      this.runSql(
        "INSERT INTO golden_examples (id, intent, customer_query, approved_reply, created_at) VALUES (?, ?, ?, ?, ?)",
        [exampleId, email.intent, customerQuery, params.finalText, now]
      );

      this.db.exec("COMMIT;");
    } catch (err) {
      this.db.exec("ROLLBACK;");
      throw err;
    }

    this.persist();
    return {
      draft: this.getDraftById(params.draftId)!,
      emailStatus: "SENT",
      learnedRule: insertedRule,
    };
  }

  getFollowups(): FollowupItem[] {
    const rows = this.queryAll(
      `
      SELECT id, thread_id, customer_email, subject, intent, status, followup_due_at, created_at
      FROM emails
      WHERE followup_due_at IS NOT NULL
      ORDER BY followup_due_at ASC
      `
    );

    const nowMs = Date.now();
    return rows.map((row) => {
      const dueAt = String(row.followup_due_at);
      return {
        email_id: String(row.id),
        thread_id: String(row.thread_id),
        customer_email: String(row.customer_email),
        subject: String(row.subject),
        intent: row.intent as EmailIntent,
        status: row.status as EmailStatus,
        followup_due_at: dueAt,
        overdue: new Date(dueAt).getTime() <= nowMs,
        created_at: String(row.created_at),
      };
    });
  }

  getMetrics(): AgentMetricsResponse {
    const totalEmailsRow = this.queryOne("SELECT COUNT(*) AS cnt FROM emails");
    const sentDrafts = this.queryAll(
      `
      SELECT d.action_type, d.edit_distance_ratio, e.intent
      FROM drafts d
      INNER JOIN emails e ON e.id = d.email_id
      WHERE d.action_type != 'PENDING'
      ORDER BY d.sent_at ASC, d.created_at ASC
      `
    );

    const rulesCountRow = this.queryOne("SELECT COUNT(*) AS cnt FROM learned_rules");
    const examplesCountRow = this.queryOne("SELECT COUNT(*) AS cnt FROM golden_examples");

    const totalSent = sentDrafts.length;
    const sentAsIsTotal = sentDrafts.filter(
      (d) => String(d.action_type) === "SENT_AS_IS"
    ).length;
    const oneClickRate = totalSent > 0 ? Number((sentAsIsTotal / totalSent).toFixed(4)) : 0;

    const avg = (nums: number[]): number | null =>
      nums.length > 0
        ? Number((nums.reduce((acc, v) => acc + v, 0) / nums.length).toFixed(4))
        : null;

    const allDistances = sentDrafts.map((d) => Number(d.edit_distance_ratio ?? 0));
    const avgOverall = avg(allDistances);

    let firstHalfAvg: number | null = null;
    let secondHalfAvg: number | null = null;
    let reduction: number | null = null;
    if (allDistances.length >= 2) {
      const mid = Math.floor(allDistances.length / 2);
      firstHalfAvg = avg(allDistances.slice(0, mid));
      secondHalfAvg = avg(allDistances.slice(mid));
      if (firstHalfAvg !== null && secondHalfAvg !== null) {
        reduction = Number((firstHalfAvg - secondHalfAvg).toFixed(4));
      }
    }

    const byIntent: IntentMetrics[] = [];
    const unlockedIntents: EmailIntent[] = [];

    for (const intent of EMAIL_INTENTS) {
      const emailCountRow = this.queryOne(
        "SELECT COUNT(*) AS cnt FROM emails WHERE intent = ?",
        [intent]
      );
      const ruleCountRow = this.queryOne(
        "SELECT COUNT(*) AS cnt FROM learned_rules WHERE intent = ?",
        [intent]
      );

      const intentDrafts = sentDrafts.filter((d) => d.intent === intent);
      const sentCount = intentDrafts.length;
      const sentAsIsCount = intentDrafts.filter(
        (d) => String(d.action_type) === "SENT_AS_IS"
      ).length;
      const approvalRate =
        sentCount > 0 ? Number((sentAsIsCount / sentCount).toFixed(4)) : 0;
      const unlocked = sentCount >= 5 && approvalRate >= 0.85;
      if (unlocked) {
        unlockedIntents.push(intent);
      }

      byIntent.push({
        intent,
        total_emails: Number(emailCountRow?.cnt ?? 0),
        sent_count: sentCount,
        sent_as_is_count: sentAsIsCount,
        one_click_approval_rate: approvalRate,
        avg_edit_distance: avg(
          intentDrafts.map((d) => Number(d.edit_distance_ratio ?? 0))
        ),
        learned_rules_count: Number(ruleCountRow?.cnt ?? 0),
        auto_send_unlocked: unlocked,
      });
    }

    return {
      total_emails: Number(totalEmailsRow?.cnt ?? 0),
      total_sent_drafts: totalSent,
      one_click_approval_rate: oneClickRate,
      avg_edit_distance_overall: avgOverall,
      avg_edit_distance_first_half: firstHalfAvg,
      avg_edit_distance_second_half: secondHalfAvg,
      edit_distance_reduction: reduction,
      active_learned_rules: Number(rulesCountRow?.cnt ?? 0),
      golden_examples_count: Number(examplesCountRow?.cnt ?? 0),
      auto_send_unlocked_intents: unlockedIntents,
      by_intent: byIntent,
    };
  }
}
