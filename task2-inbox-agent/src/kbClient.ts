import { Task1AskResponse, Task1HealthStatus } from "./types.js";

export interface KnowledgeBrainClient {
  checkHealth(): Promise<Task1HealthStatus>;
  ask(question: string, contextHint?: string | null): Promise<Task1AskResponse>;
}

/**
 * Strict HTTP-only client for Task 1 (Knowledge Brain).
 * Never imports Python code or reads Task 1's SQLite database directly.
 */
export class HttpKnowledgeClient implements KnowledgeBrainClient {
  private readonly baseUrl: string;
  private readonly fetchImpl: typeof fetch;

  constructor(baseUrl: string, fetchImpl: typeof fetch = fetch) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.fetchImpl = fetchImpl;
  }

  async checkHealth(): Promise<Task1HealthStatus> {
    try {
      const response = await this.fetchImpl(`${this.baseUrl}/health`, {
        method: "GET",
        signal: AbortSignal.timeout(5000),
      });
      if (!response.ok) {
        return {
          reachable: false,
          error: `Task 1 returned HTTP ${response.status}`,
        };
      }
      const data = (await response.json()) as {
        status?: string;
        kb_articles?: number;
        kb_chunks?: number;
        pending_human_tasks?: number;
      };
      return {
        reachable: true,
        status: data.status,
        kb_articles: data.kb_articles,
        kb_chunks: data.kb_chunks,
        pending_human_tasks: data.pending_human_tasks,
      };
    } catch (err) {
      return {
        reachable: false,
        error: err instanceof Error ? err.message : String(err),
      };
    }
  }

  async ask(question: string, contextHint?: string | null): Promise<Task1AskResponse> {
    const response = await this.fetchImpl(`${this.baseUrl}/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question,
        context_hint: contextHint ?? null,
        caller: "task2-inbox-agent",
      }),
      signal: AbortSignal.timeout(20000),
    });

    if (!response.ok) {
      const text = await response.text();
      throw new Error(`Task 1 /ask failed (${response.status}): ${text}`);
    }

    return (await response.json()) as Task1AskResponse;
  }
}
