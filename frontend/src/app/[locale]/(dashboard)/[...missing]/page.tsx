import { notFound } from "next/navigation";

/**
 * Any console address no page claims. Throwing here, inside the dashboard
 * group, draws the 404 within the app's layout - the sidebar and the account
 * stay - instead of the bare root page a signed-in person used to land on.
 */
export default function MissingPage() {
  notFound();
}
