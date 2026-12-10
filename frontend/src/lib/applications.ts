import { api } from "./api";
import type { Application } from "../types";

export function listApplications(statusFilter?: string): Promise<Application[]> {
  const params = statusFilter ? `?status_filter=${encodeURIComponent(statusFilter)}` : "";
  return api<Application[]>(`/applications${params}`);
}
