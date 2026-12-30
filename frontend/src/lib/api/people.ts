/** The people a `person` field can offer: the current workspace's members by name (GET /api/platform/people). No email, no role. */
import { type RequestScope, readOnce } from "../requestCache";
import { fetchApi } from "./client";

export interface PersonOption {
  id: string;
  name: string;
}

export async function listPeople(authToken: string | undefined, scope?: RequestScope): Promise<PersonOption[]> {
  return readOnce(scope, "/api/platform/people", authToken, () => fetchApi<PersonOption[]>("/api/platform/people", {}, authToken));
}
