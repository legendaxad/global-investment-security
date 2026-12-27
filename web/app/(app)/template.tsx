import { ViewTransition, type ReactNode } from "react";

/** A template mounts again for each page, so every navigation plays the same short hand-over. */
export default function AppTemplate({ children }: { children: ReactNode }) {
  return (
    <ViewTransition enter="page-in" exit="page-out" default="none">
      <div>{children}</div>
    </ViewTransition>
  );
}
