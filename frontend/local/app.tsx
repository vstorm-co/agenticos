import { Component, Suspense, useEffect, useMemo, useState, type ReactNode } from "react";

import DashboardError from "@/app/[locale]/(dashboard)/error";
import DashboardNotFound from "@/app/[locale]/(dashboard)/not-found";

import {
  navigate,
  NotFound,
  ParamsContext,
  Redirect,
  usePathname,
  useSearchParams,
} from "./next/navigation";
import { preloadPath, routeAt } from "./routes";

/** Asks again when the address changes under it: a switched language keeps the screen. */
function Redirecting({ to }: { to: string }) {
  const pathname = usePathname();
  useEffect(() => void navigate(to, "replace"), [pathname, to]);
  return null;
}

/** What `redirect()`, `notFound()` and a broken screen do in Next. */
class Boundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state: { error: Error | null } = { error: null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    const { error } = this.state;
    if (error === null) return this.props.children;
    if (error instanceof Redirect) return <Redirecting to={error.to} />;
    if (error instanceof NotFound) return <DashboardNotFound />;
    return <DashboardError error={error} reset={() => this.setState({ error: null })} />;
  }
}

/** The screen the address names, inside its layouts. */
export function LocalConsole() {
  const pathname = usePathname();
  const route = routeAt(pathname);
  const [, arrived] = useState(0);
  const search = useSearchParams();
  const searchParams = useMemo(() => Promise.resolve(Object.fromEntries(search)), [search]);

  // Going back can name a screen that was opened before a reload and has no code yet.
  useEffect(() => {
    if (route) return;
    void preloadPath(pathname).then((held) => {
      if (held) arrived((count) => count + 1);
      else window.location.reload();
    });
  }, [pathname, route]);

  if (!route) return null;
  const { Page, pageParams, params, key, layouts } = route;
  const page = (
    <Boundary key={key}>
      <Suspense fallback={null}>
        <Page params={pageParams} searchParams={searchParams} />
      </Suspense>
    </Boundary>
  );
  return (
    <ParamsContext value={params}>
      {layouts.reduceRight<ReactNode>(
        (children, { key: layoutKey, Layout, params: own }) => (
          <Layout key={layoutKey} params={own}>
            {children}
          </Layout>
        ),
        page,
      )}
    </ParamsContext>
  );
}
