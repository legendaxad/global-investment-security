import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { UserView } from "./user-view";

const NICKNAME_RE = /^[A-Za-z0-9_-]{3,20}$/;

export async function generateMetadata({ params }: { params: Promise<{ nickname: string }> }): Promise<Metadata> {
  const { nickname } = await params;
  return { title: NICKNAME_RE.test(nickname) ? nickname : undefined };
}

export default async function UserPage({ params }: { params: Promise<{ nickname: string }> }) {
  const { nickname } = await params;
  if (!NICKNAME_RE.test(nickname)) notFound();
  return <UserView nickname={nickname} />;
}
