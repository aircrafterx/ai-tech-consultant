export const EMAIL_INTENTS = [
  "how-to",
  "refund",
  "new-project",
  "complaint",
  "quote",
  "follow-up",
] as const;

export type EmailIntent = (typeof EMAIL_INTENTS)[number];

export type EmailStatus = "DRAFTED" | "NEEDS_HUMAN" | "SENT";

export type DraftActionType = "SENT_AS_IS" | "EDITED" | "REWRITTEN" | "PENDING";

export type FeedbackAction = "SEND_AS_IS" | "EDIT" | "REWRITE";

export interface SourceCitation {
  title: string;
  url: string;
  snippet: string;
  image_descriptions: string[];
}

export interface Task1AskResponse {
  answer: string;
  confidence: number;
  sources: SourceCitation[];
  needs_human: boolean;
  human_task_id: string | null;
}

export interface Task1HealthStatus {
  reachable: boolean;
  status?: string;
  kb_articles?: number;
  kb_chunks?: number;
  pending_human_tasks?: number;
  error?: string;
}

export interface EmailRecord {
  id: string;
  thread_id: string;
  customer_email: string;
  subject: string;
  body: string;
  intent: EmailIntent;
  status: EmailStatus;
  followup_due_at: string | null;
  created_at: string;
}

export interface DraftRecord {
  id: string;
  email_id: string;
  ai_draft: string;
  final_sent_text: string | null;
  action_type: DraftActionType;
  edit_distance_ratio: number | null;
  kb_confidence: number;
  citations: SourceCitation[];
  auto_send_eligible: boolean;
  created_at: string;
  sent_at: string | null;
}

export interface LearnedRuleRecord {
  id: string;
  intent: EmailIntent;
  rule_text: string;
  source_email_id: string;
  created_at: string;
}

export interface GoldenExampleRecord {
  id: string;
  intent: EmailIntent;
  customer_query: string;
  approved_reply: string;
  created_at: string;
}

export interface IngestEmailRequest {
  thread_id: string;
  customer_email: string;
  subject: string;
  body: string;
}

export interface IngestEmailResponse {
  email: EmailRecord;
  draft: DraftRecord;
  is_followup: boolean;
  needs_human: boolean;
  human_task_id: string | null;
  applied_rules_count: number;
  applied_examples_count: number;
}

export interface FeedbackRequest {
  action: FeedbackAction;
  final_text: string;
}

export interface FeedbackResponse {
  draft: DraftRecord;
  email_status: EmailStatus;
  learned_rule: LearnedRuleRecord | null;
  golden_example_saved: boolean;
}

export interface FollowupItem {
  email_id: string;
  thread_id: string;
  customer_email: string;
  subject: string;
  intent: EmailIntent;
  status: EmailStatus;
  followup_due_at: string;
  overdue: boolean;
  created_at: string;
}

export interface IntentMetrics {
  intent: EmailIntent;
  total_emails: number;
  sent_count: number;
  sent_as_is_count: number;
  one_click_approval_rate: number;
  avg_edit_distance: number | null;
  learned_rules_count: number;
  auto_send_unlocked: boolean;
}

export interface AgentMetricsResponse {
  total_emails: number;
  total_sent_drafts: number;
  one_click_approval_rate: number;
  avg_edit_distance_overall: number | null;
  avg_edit_distance_first_half: number | null;
  avg_edit_distance_second_half: number | null;
  edit_distance_reduction: number | null;
  active_learned_rules: number;
  golden_examples_count: number;
  auto_send_unlocked_intents: EmailIntent[];
  by_intent: IntentMetrics[];
}
