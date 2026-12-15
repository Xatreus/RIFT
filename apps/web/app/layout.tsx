import type { ReactNode } from "react";
import "@xyflow/react/dist/style.css";
import "./style.css";
export const metadata = {
  title: "RIFT · Knowledge engine",
  description:
    "Inspect retrieval, graph connections, memory and model context.",
};
export default function Root({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
