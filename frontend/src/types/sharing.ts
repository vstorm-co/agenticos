/**
 * Types for per-resource sharing, mirroring the backend's `resource_grant`
 * schemas.
 *
 * Nothing here names a resource. Agents, skills, collections and vault secrets
 * are shared by the same four endpoints generated once per type, so what differs
 * between sharing an agent and sharing a key is the path, never the shape.
 */

/** How widely a resource is exposed inside its organization. */
export type Visibility = "private" | "team" | "org";

/** Who a new resource reaches, as a create request carries it (#2072). */
export interface AudiencePayload {
  visibility: Visibility;
  group_ids: string[];
  user_ids: string[];
}

/**
 * What a grant lets its subject do. Ordered use_only < read < use < edit < edit_data; use_only is agent chat without configuration.
 *
 * `edit_data` is a page's level only ("Can edit, including data"): an edit whose
 * republishes the page's owner has consented to in advance.
 */
export type GrantLevel = "use_only" | "read" | "use" | "edit" | "edit_data";

/** The resource kinds that carry an owner, a visibility and a grant list. */
export type SharingResourceType =
  | "event_source"
  | "agent"
  | "skill"
  | "collection"
  | "context"
  | "secret"
  | "table"
  | "workflow"
  | "artifact"
  | "dataset"
  | "mcp_connection"
  | "project";

interface GrantBase {
  discussion?: "view" | "comment" | null;
  id: string;
  resource_type: string;
  resource_id: string;
  level: GrantLevel;
}

/** A grant to one member. */
interface UserGrant extends GrantBase {
  subject_user_id: string;
  /**
   * Resolved from the organization's members. Null for a subject the server
   * could not name - and null on the response to a share, which returns the
   * grant it wrote rather than a view of it.
   */
  subject_email: string | null;
  subject_group_id: null;
  subject_group_name: null;
}

/** A grant to a group, reaching everybody in it. */
interface GroupGrant extends GrantBase {
  subject_user_id: null;
  subject_email: null;
  subject_group_id: string;
  /** Resolved from the organization's groups; null where the server could not. */
  subject_group_name: string | null;
}

/** Exactly one subject is set, which is what the union says and the server enforces. */
export type ResourceGrant = UserGrant | GroupGrant;

/** Who a grant is to, as the two endpoints that remove one address it. */
export type GrantSubject = { kind: "user"; id: string } | { kind: "group"; id: string };

export interface ResourceSharing {
  resource_type: string;
  resource_id: string;
  owner_user_id: string | null;
  visibility: Visibility;
  grants: ResourceGrant[];
  /** Whether the caller may hand it to another member; false for kinds that never change hands. */
  may_change_owner?: boolean;
}

/**
 * Share with a member or a group, or change the level of a share that already
 * exists. One subject key or the other, never both.
 */
export type ShareInput = (
  { subject_user_id: string; level: GrantLevel } | { subject_group_id: string; level: GrantLevel }
) & {
  discussion?: "view" | "comment";
  /** Granting `edit_data`: the id of the text the person confirmed; only supported by the API. */
  confirmed?: string;
};
