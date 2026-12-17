import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "KohraCall",
  description: "Fog delay alerts for overnight trains, with an English and Hindi audio briefing.",
};

// Fonts, tokens and layout come in the design pass (design-taste-frontend).
export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
