import { Suspense, type ReactNode } from "react";
import { OrganizationSettingsLayout } from "@/components/orgs/organization-settings-layout";

export default async function Layout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return (
    <Suspense>
      <OrganizationSettingsLayout id={id}>{children}</OrganizationSettingsLayout>
    </Suspense>
  );
}
