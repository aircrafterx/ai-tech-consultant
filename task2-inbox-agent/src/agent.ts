import { AppConfig } from "./config.js";
import { InboxDB } from "./db.js";
import { InboxLLMBackend } from "./gemini.js";
import { KnowledgeBrainClient } from "./kbClient.js";
import { normalizedEditDistance } from "./levenshtein.js";
import {
  AgentMetricsResponse,
  DraftActionType,
  FeedbackRequest,
  FeedbackResponse,
  FollowupItem,
  IngestEmailRequest,
  IngestEmailResponse,
  Task1HealthStatus,
} from "./types.js";

const AUTO_SEND_MIN_SENDS = 5;
const AUTO_SEND_MIN_APPROVAL_RATE = 0.85;
const AUTO_SEND_MIN_KB_CONFIDENCE = 0.75;

export class InboxAgent {
  constructor(
    private readonly db: InboxDB,
    private readonly kbClient: KnowledgeBrainClient,
    private readonly llm: InboxLLMBackend,
    private readonly config: AppConfig
  ) {}

  async getTask1Health(): Promise<Task1HealthStatus> {
    return this.kbClient.checkHealth();
  }

  async ingestEmail(req: IngestEmailRequest): Promise<IngestEmailResponse> {
    const existingThread = this.db.getEmailsByThread(req.thread_id);
    const isFollowUp = existingThread.length > 0;

    const intent = await this.llm.classifyIntent({
      subject: req.subject,
      body: req.body,
      isFollowUp,
    });

    const contextHint = isFollowUp
      ? `Customer email follow-up in thread ${req.thread_id}. Subject: ${req.subject}`
      : `Customer email (${intent}). Subject: ${req.subject}`;

    const kbResult = await this.kbClient.ask(
      `${req.subject}\n\n${req.body}`.trim(),
      contextHint
    );

    const learnedRules = this.db.getLearnedRulesByIntent(intent);
    const goldenExamples = this.db.getGoldenExamplesByIntent(intent);
    const followupDueAt = new Date(
      Date.now() + this.config.followupHours * 60 * 60 * 1000
    ).toISOString();

    let status: "DRAFTED" | "NEEDS_HUMAN" = "DRAFTED";
    let aiDraft: string;
    let autoSendEligible = false;

    if (kbResult.needs_human) {
      status = "NEEDS_HUMAN";
      aiDraft = [
        "[ESCALATED TO HUMAN SPECIALIST — DO NOT SEND UNVERIFIED REPLY]",
        `Task 1 could not ground a confident answer (confidence=${kbResult.confidence}).`,
        `Human Task ID: ${kbResult.human_task_id ?? "pending"}`,
        `Reason: ${kbResult.answer}`,
      ].join("\n");
    } else {
      aiDraft = await this.llm.draftReply({
        customerEmail: req.customer_email,
        subject: req.subject,
        body: req.body,
        intent,
        kbResult,
        learnedRules,
        goldenExamples,
        isFollowUp,
      });

      const stats = this.db.getIntentApprovalStats(intent);
      const approvalRate =
        stats.sentCount > 0 ? stats.sentAsIsCount / stats.sentCount : 0;
      autoSendEligible =
        stats.sentCount >= AUTO_SEND_MIN_SENDS &&
        approvalRate >= AUTO_SEND_MIN_APPROVAL_RATE &&
        kbResult.confidence >= AUTO_SEND_MIN_KB_CONFIDENCE;
    }

    const { email, draft } = this.db.createEmailAndDraft({
      threadId: req.thread_id,
      customerEmail: req.customer_email,
      subject: req.subject,
      body: req.body,
      intent,
      status,
      followupDueAt,
      aiDraft,
      kbConfidence: kbResult.confidence,
      citations: kbResult.sources,
      autoSendEligible,
    });

    return {
      email,
      draft,
      is_followup: isFollowUp,
      needs_human: kbResult.needs_human,
      human_task_id: kbResult.human_task_id,
      applied_rules_count: learnedRules.length,
      applied_examples_count: goldenExamples.length,
    };
  }

  async submitFeedback(
    draftId: string,
    req: FeedbackRequest
  ): Promise<FeedbackResponse> {
    const existingDraft = this.db.getDraftById(draftId);
    if (!existingDraft) {
      throw new Error(`NOT_FOUND: Draft '${draftId}' not found.`);
    }
    if (existingDraft.action_type !== "PENDING") {
      throw new Error(`ALREADY_FINALIZED: Draft '${draftId}' already has feedback.`);
    }

    const email = this.db.getEmailById(existingDraft.email_id);
    if (!email) {
      throw new Error(`NOT_FOUND: Email '${existingDraft.email_id}' not found.`);
    }

    const actionMap: Record<
      FeedbackRequest["action"],
      Exclude<DraftActionType, "PENDING">
    > = {
      SEND_AS_IS: "SENT_AS_IS",
      EDIT: "EDITED",
      REWRITE: "REWRITTEN",
    };

    const actionType = actionMap[req.action];
    const editDistanceRatio = normalizedEditDistance(
      existingDraft.ai_draft,
      req.final_text
    );

    let ruleText: string | null = null;
    if (req.action === "EDIT" || req.action === "REWRITE") {
      ruleText = await this.llm.extractLearnedRule({
        intent: email.intent,
        subject: email.subject,
        customerBody: email.body,
        aiDraft: existingDraft.ai_draft,
        finalText: req.final_text,
      });
    }

    const followupDueAt = new Date(
      Date.now() + this.config.followupHours * 60 * 60 * 1000
    ).toISOString();

    const result = this.db.recordDraftFeedback({
      draftId,
      actionType,
      finalText: req.final_text,
      editDistanceRatio,
      followupDueAt,
      ruleText,
    });

    return {
      draft: result.draft,
      email_status: result.emailStatus,
      learned_rule: result.learnedRule,
      golden_example_saved: true,
    };
  }

  getFollowups(): FollowupItem[] {
    return this.db.getFollowups();
  }

  getMetrics(): AgentMetricsResponse {
    return this.db.getMetrics();
  }
}
