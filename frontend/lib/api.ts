/**
 * Thin API client. Everything the UI needs from the backend goes through here
 * so auth headers and the base URL stay in one place.
 */

export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
    cache: "no-store",
  });

  if (!res.ok) {
    throw new ApiError(`${init.method ?? "GET"} ${path} failed`, res.status);
  }
  return (await res.json()) as T;
}

export interface Health {
  status: "ok";
  service: string;
  version: string;
  env: string;
}

export function getHealth(): Promise<Health> {
  return apiFetch<Health>("/health");
}
