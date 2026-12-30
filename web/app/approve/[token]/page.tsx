import type { Metadata } from "next";

import { ApprovalForm } from "./approval-form";

// The link is a credential: keep it out of search results and referrers.
export const metadata: Metadata = {
  title: "Approve a withdrawal · SaveUp",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default async function ApprovePage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return <ApprovalForm token={token} />;
}
