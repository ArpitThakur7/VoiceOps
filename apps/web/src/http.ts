export async function readJsonResponse<T>(response: Response, fallbackError: string): Promise<T> {
  const contentType = response.headers.get("content-type") || "";
  if (!contentType.includes("json")) {
    throw new Error(fallbackError);
  }
  let data: (T & { detail?: string }) | null = null;
  try {
    data = await response.json();
  } catch {
    throw new Error(fallbackError);
  }
  if (!response.ok) {
    const detail = data && typeof data === "object" && typeof data.detail === "string" ? data.detail : "";
    throw new Error(detail || fallbackError);
  }
  return data as T;
}

export async function fetchJson<T>(
  input: RequestInfo | URL,
  init: RequestInit | undefined,
  fallbackError: string,
): Promise<T> {
  const response = await fetch(input, init);
  return readJsonResponse<T>(response, fallbackError);
}
