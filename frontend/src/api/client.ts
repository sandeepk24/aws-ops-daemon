import type { ConfigStatusResponse, StatusResponse } from "../types/api";

export async function fetchConfigStatus(): Promise<ConfigStatusResponse> {
  const response = await fetch("/config/status");
  if (!response.ok) {
    throw new Error("failed to load config status");
  }
  return (await response.json()) as ConfigStatusResponse;
}

export async function fetchStatus(): Promise<StatusResponse> {
  const response = await fetch("/status");
  if (!response.ok) {
    throw new Error("failed to load application status");
  }
  return (await response.json()) as StatusResponse;
}
