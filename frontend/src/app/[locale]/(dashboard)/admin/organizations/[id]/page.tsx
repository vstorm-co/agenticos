"use client";

import AdminOrganizationsPage from "../page";

/**
 * One tenant the deployment admin can open without joining it (#1245): the
 * organizations list with that tenant open beside it, as the users list opens a
 * person. The address is what a user's memberships link to.
 */
export default function AdminOrganizationDetailPage() {
  return <AdminOrganizationsPage />;
}
