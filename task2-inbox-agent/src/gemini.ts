import { GoogleGenAI } from "@google/genai";

import {
  EMAIL_INTENTS,
  EmailIntent,
  GoldenExampleRecord,
  LearnedRuleRecord,
  Task1AskResponse,
} from "./types.js";

export interface InboxLLMBackend {
  classifyIntent(input: {
    subject: string;
    body: string;
    isFollowUp: boolean;
  }): Promise<EmailIntent>;

  draftReply(input: {
    customerEmail: string;
    subject: string;
    body: string;
    intent: EmailIntent;
    kbResult: Task1AskResponse;
    learnedRules: LearnedRuleRecord[];
    goldenExamples: GoldenExampleRecord[];
    isFollowUp: boolean;
  }): Promise<string>;

  extractLearnedRule(input: {
    intent: EmailIntent;
    subject: string;
    customerBody: string;
    aiDraft: string;
    finalText: string;
  }): Promise<string>;
}

export class GoogleGenAIInboxBackend implements InboxLLMBackend {
  private ai: GoogleGenAI | null = null;
  private readonly apiKey: string;
  private readonly model: string;

  constructor(apiKey: string, model = "gemini-2.5-flash") {
    this.apiKey = apiKey;
    this.model = model;
  }

  private getClient(): GoogleGenAI {
    if (!this.apiKey) {
      throw new Error("GEMINI_API_KEY is not configured in root .env.");
    }
    if (!this.ai) {
      this.ai = new GoogleGenAI({ apiKey: this.apiKey });
    }
    return this.ai;
  }

  async classifyIntent(input: {
    subject: string;
    body: string;
    isFollowUp: boolean;
  }): Promise<EmailIntent> {
    const prompt = [
      "Classify this customer support email into exactly one intent:",
      "how-to, refund, new-project, complaint, quote, follow-up.",
      `Existing Thread Follow-Up: ${input.isFollowUp ? "yes" : "no"}`,
      `Subject: ${input.subject}`,
      `Body: ${input.body}`,
      'Return ONLY JSON: {"intent": "<one of the 6 intents>"}',
    ].join("\n");

    const response = await this.getClient().models.generateContent({
      model: this.model,
      contents: prompt,
      config: {
        responseMimeType: "application/json",
        temperature: 0,
      },
    });

    try {
      const parsed = JSON.parse((response.text ?? "").trim()) as { intent?: string };
      if (parsed.intent && (EMAIL_INTENTS as readonly string[]).includes(parsed.intent)) {
        return parsed.intent as EmailIntent;
      }
    } catch {
      // Fall through to safe default below.
    }
    return input.isFollowUp ? "follow-up" : "how-to";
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
    const citationsText =
      input.kbResult.sources.length > 0
        ? input.kbResult.sources
            .map(
              (s, i) =>
                `[${i + 1}] ${s.title} (${s.url})${
                  s.image_descriptions.length > 0
                    ? ` | UI Notes: ${s.image_descriptions.join("; ")}`
                    : ""
                }`
            )
            .join("\n")
        : "None";

    const rulesText =
      input.learnedRules.length > 0
        ? input.learnedRules.map((r, i) => `${i + 1}. ${r.rule_text}`).join("\n")
        : "None yet.";

    const examplesText =
      input.goldenExamples.length > 0
        ? input.goldenExamples
            .map(
              (ex, i) =>
                `Example ${i + 1}:\nCustomer: ${ex.customer_query}\nApproved Reply: ${ex.approved_reply}`
            )
            .join("\n\n")
        : "None yet.";

    const prompt = [
      "You are the Brilliant Directories Support & Consulting Inbox Agent.",
      "Write a helpful, concise, polite reply in company voice.",
      "STRICT RULES:",
      "- Use ONLY the verified product facts and citations provided below. Never invent settings or policies.",
      "- Follow every Learned Company Rule listed below.",
      "- Include the cited help-center URL(s) clearly when answering product questions.",
      "",
      `Email Intent: ${input.intent} (Follow-up on existing thread: ${input.isFollowUp ? "yes" : "no"})`,
      `Customer: ${input.customerEmail}`,
      `Subject: ${input.subject}`,
      `Customer Message:\n${input.body}`,
      "",
      `Verified Knowledge Base Answer (confidence=${input.kbResult.confidence}):`,
      input.kbResult.answer,
      `Citations:\n${citationsText}`,
      "",
      `Learned Company Rules for "${input.intent}":\n${rulesText}`,
      "",
      `Approved Golden Examples:\n${examplesText}`,
    ].join("\n");

    const response = await this.getClient().models.generateContent({
      model: this.model,
      contents: prompt,
      config: { temperature: 0.2 },
    });

    return (response.text ?? "").trim();
  }

  async extractLearnedRule(input: {
    intent: EmailIntent;
    subject: string;
    customerBody: string;
    aiDraft: string;
    finalText: string;
  }): Promise<string> {
    const prompt = [
      "Compare the AI's email draft against the final human-approved email.",
      "Extract ONE concise, reusable 1-sentence business or tone rule so the AI writes closer to the human's style next time.",
      "Return ONLY the 1-sentence rule with no bullet points or preamble.",
      "",
      `Intent: ${input.intent}`,
      `Customer Subject: ${input.subject}`,
      `Customer Message: ${input.customerBody}`,
      `AI Draft:\n${input.aiDraft}`,
      `Human Final Sent Email:\n${input.finalText}`,
    ].join("\n");

    const response = await this.getClient().models.generateContent({
      model: this.model,
      contents: prompt,
      config: { temperature: 0.1 },
    });

    return (response.text ?? "").trim() || "Match the human reviewer's concise tone and policy phrasing.";
  }
}
