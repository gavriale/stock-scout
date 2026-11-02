// The one place the UI talks to the backend. Types mirror app/schemas/agent.py.

export type ToolCall = {
  name: string;
  args: Record<string, unknown>;
  ok: boolean | null; // null: the model asked for it but the step limit stopped it first
};

export type AskResponse = {
  status: "ok" | "max_steps" | "model_error";
  answer: string;
  error: string | null;
  run_id: string;
  model_calls: number;
  input_tokens: number;
  output_tokens: number;
  tool_calls: ToolCall[];
};

/** A failed request, with a message that is safe to show the person. */
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

// The backend reports errors as {"error": {"type": ..., "message": ...}}.
async function errorMessage(response: Response): Promise<string> {
  try {
    const body = await response.json();
    if (typeof body?.error?.message === "string") return body.error.message;
    if (typeof body?.detail === "string") return body.detail;
  } catch {
    // not JSON: fall through
  }
  return `The server answered ${response.status}.`;
}

export async function askAgent(question: string, apiKey: string): Promise<AskResponse> {
  let response: Response;
  try {
    response = await fetch("/agent/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-API-Key": apiKey },
      body: JSON.stringify({ question }),
    });
  } catch {
    throw new ApiError("Could not reach the server. Is it running?", 0);
  }
  if (response.status === 401 || response.status === 403) {
    throw new ApiError("The server rejected the API key.", response.status);
  }
  if (!response.ok) {
    throw new ApiError(await errorMessage(response), response.status);
  }
  return (await response.json()) as AskResponse;
}
