import { Suspense, use, type ReactNode } from "react";
import { OrganizationSettingsLayout } from "@/components/orgs/organization-settings-layout";

export default function Layout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  return (
    <Suspense>
      <OrganizationSettingsLayout id={id}>{children}</OrganizationSettingsLayout>
    </Suspense>
  );
}
