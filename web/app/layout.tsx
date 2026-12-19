import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "KohraCall: fog delay copilot for overnight Indian trains",
  description:
    "Predict winter fog arrival shifts, onward connection risk, and station pickup times for Indian trains with English and Hindi audio briefings.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

const BRAND_ROOT_CSS = `
:root {
  --p-bg: #f3efe4; --p-surface: #eae4d6; --p-ink: #0f1114; --p-muted: #55524b;
  --p-accent: #d62839; --p-accent-ink: #ffffff; --p-action: #d62839; --p-action-ink: #ffffff;
  --p-inv-bg: #0d0f11; --p-inv-surface: #16181c; --p-inv-ink: #f5f2eb; --p-inv-muted: #a1a3aa;
  --p-inv-accent: #e0283f; --p-inv-accent-ink: #ffffff; --p-inv-action: #d62839; --p-inv-action-ink: #ffffff;
  --font-display: "Plus Jakarta Sans", system-ui, sans-serif;
  --font-text: "Plus Jakarta Sans", system-ui, sans-serif;
  --font-mono: "IBM Plex Mono", ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace;
  --font-hindi: "Noto Sans Devanagari", "Plus Jakarta Sans", system-ui, sans-serif;
  --display-weight: 700;
  --display-tracking: -0.03em;
  --display-tracking-xl: -0.04em;
  --ly-scale: 1;
  --kc-board: #0d0f11;
  --kc-board-elev: #16181c;
  --kc-paper: #f3efe4;
  --kc-crimson: #d62839;
  --kc-amber: #f2a900;
  --kc-green: #1f9d55;
  --kc-red: #c8102e;
}
`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html
      lang="en"
      data-type="software"
      data-radius="soft"
      data-ground="sand"
      data-buttons="pill"
      data-motion=""
      suppressHydrationWarning
    >
      <head>
        <meta property="og:type" content="website" />
        <meta
          property="og:title"
          content="KohraCall: fog delay copilot for overnight Indian trains"
        />
        <meta
          property="og:description"
          content="Predict winter fog arrival shifts, onward connection risk, and pickup times with English and Hindi audio briefings."
        />
        <meta property="og:image" content="/share.jpg" />
        <meta name="twitter:card" content="summary_large_image" />
        <link rel="icon" href="/favicon.svg" type="image/svg+xml" />
        <meta name="theme-color" content="#0d0f11" />
        <meta name="site-kind" content="software" />
        <meta name="page-type" content="software" />
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        {/* eslint-disable-next-line @next/next/no-page-custom-font */}
        <link
          href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400..800&family=IBM+Plex+Mono:wght@400;500&family=Noto+Sans+Devanagari:wght@400;500;600&display=swap"
          rel="stylesheet"
        />
        {/* eslint-disable @next/next/no-css-tags */}
        <link rel="stylesheet" href="/assets/system.css" />
        <link rel="stylesheet" href="/assets/ui/cards.css" />
        <link rel="stylesheet" href="/assets/motion/motion.css" />
        <link rel="stylesheet" href="/assets/backgrounds/backgrounds.css" />
        <link rel="stylesheet" href="/assets/layout/layout.css" />
        <link rel="stylesheet" href="/assets/icons/icon.css" />
        {/* eslint-enable @next/next/no-css-tags */}
        <style dangerouslySetInnerHTML={{ __html: BRAND_ROOT_CSS }} />
        <script
          dangerouslySetInnerHTML={{
            __html:
              "document.documentElement.classList.add('m-enter');setTimeout(()=>document.documentElement.classList.add('m-enter-done'),700);document.documentElement.classList.add('mo-js');setTimeout(()=>document.documentElement.classList.add('mo-safe'),2500);",
          }}
        />
        <link rel="modulepreload" href="/assets/moments/moments.js" />
        <link rel="modulepreload" href="/assets/moments/lib.js" />
        <link rel="modulepreload" href="/assets/moments/letters-assemble/moment.js" />
      </head>
      <body suppressHydrationWarning>
        {children}
        {/* eslint-disable @next/next/no-sync-scripts */}
        <script src="/assets/backgrounds/backgrounds.js" />
        <script
          dangerouslySetInnerHTML={{
            __html:
              "window.addEventListener('load',()=>{for(const s of ['/assets/system.js','/assets/motion/motion.js','/assets/layout/layout.js']){const el=document.createElement('script');el.type='module';el.src=s;document.body.appendChild(el);}});",
          }}
        />
        {/* eslint-enable @next/next/no-sync-scripts */}
      </body>
    </html>
  );
}
