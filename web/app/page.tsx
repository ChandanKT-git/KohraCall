import { KohraApp } from "@/components/KohraApp";
import { CorridorMap3D } from "@/components/CorridorMap3D";
import { ScenarioCta } from "@/components/ScenarioCta";

function RedCheckIcon() {
  return (
    <svg viewBox="0 0 20 20" width="14" height="14" fill="none" aria-hidden="true">
      <circle cx="10" cy="10" r="10" fill="rgba(200, 16, 46, 0.14)" />
      <path
        d="m6.2 10.2 2.5 2.5 5.1-5.4"
        stroke="#c8102e"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function ShieldIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 3 5 6v5.5c0 4.6 3 8.2 7 9.5 4-1.3 7-4.9 7-9.5V6l-7-3Z" />
      <path d="m9 12 2.2 2.2 4-4.4" />
    </svg>
  );
}

function ZapIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M13 2.5 4.8 13.5h6.5L10.5 21.5 19.2 10.5h-6.5L13 2.5Z" />
    </svg>
  );
}

function GlobeIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18" />
      <path d="M12 3a13.5 13.5 0 0 1 0 18M12 3a13.5 13.5 0 0 0 0 18" />
    </svg>
  );
}

function BrandMark() {
  return (
    <svg className="kc-logo-mark" viewBox="0 0 32 32" width="28" height="28" aria-hidden="true">
      <circle cx="16" cy="16" r="15" fill="#16181c" stroke="rgba(255,255,255,0.12)" strokeWidth="1" />
      <circle
        cx="16"
        cy="16"
        r="10.8"
        fill="none"
        stroke="#d62839"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeDasharray="48 22"
      />
      <path
        d="M9.5 18.8c2.2-2.5 5.1-3.8 8.7-3.8 1.7 0 3.2.3 4.3.8"
        fill="none"
        stroke="#f5f2eb"
        strokeWidth="2.2"
        strokeLinecap="round"
      />
      <path
        d="M11 22.3c2.2-1.3 4.8-2 7.7-2 1.3 0 2.5.1 3.5.4"
        fill="none"
        stroke="#d62839"
        strokeWidth="1.9"
        strokeLinecap="round"
      />
    </svg>
  );
}

export default function Home() {
  return (
    <>
      {/* type: software
          deal: hero photo (dark calm left, misty WAP-4 locomotive right), nav nav-centre nav--tone, close close-word, footer footer-dark, rhythm dark-band, buttons pill, mark ring
          brand: bg #f3efe4 (sandstone paper), inv-bg #0d0f11 (obsidian), accent #c8102e (signal crimson), type Plus Jakarta Sans + IBM Plex Mono + Noto Sans Devanagari, radius soft
          moments: letters-assemble on #guide */}

      <header className="nav nav--centre nav--tone kc-nav" suppressHydrationWarning>
        <div className="wrap nav__bar">
          <a className="skip-link" href="#top">
            Skip to content
          </a>
          <a className="nav__logo kc-nav__logo" href="#top">
            <BrandMark />
            <span>KohraCall</span>
          </a>
          <nav className="nav__links" aria-label="Main">
            <div className="nav__item">
              <a className="nav__link" href="#top">
                Home
              </a>
            </div>
            <div className="nav__item">
              <a className="nav__link" href="#board">
                Live Status
              </a>
            </div>
            <div className="nav__item">
              <a className="nav__link" href="#briefing">
                Briefing
              </a>
            </div>
            <div className="nav__item">
              <a className="nav__link" href="#pipeline">
                Corridor
              </a>
            </div>
          </nav>
          <div className="nav__actions">
            <ScenarioCta className="btn btn--primary">
              Try live fog scenario
            </ScenarioCta>
          </div>
          <button className="nav__toggle" type="button" aria-expanded="false" aria-label="Menu">
            <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
              <path
                d="M2 5h14M2 13h14"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
              />
            </svg>
          </button>
        </div>
      </header>

      <main id="top">
        <KohraApp />

        {/* SECTION 4: Know Before You Go (Warm 3D Corridor Fog Map + AWS Strip) */}
        <section
          className="section ground-surface kc-know-section"
          id="pipeline"
          aria-labelledby="pipeline-h"
        >
          <div className="wrap kc-know-wrap">
            <div className="kc-know-grid">
              <div className="kc-know-copy">
                <div className="kc-know-heading">
                  <h2 id="pipeline-h">Corridor fog map and pipeline</h2>
                </div>
                <p className="kc-know-lead">
                  See corridor fog pockets, arrival shifts, and connection risk before leaving for
                  the station.
                </p>
                <ul className="kc-know-list">
                  <li>
                    <div className="kc-know-list__title">
                      <strong>Live fog updates</strong>
                      <RedCheckIcon />
                    </div>
                    <span>Open-Meteo hourly station visibility</span>
                  </li>
                  <li>
                    <div className="kc-know-list__title">
                      <strong>Delay predictions</strong>
                      <RedCheckIcon />
                    </div>
                    <span>Deterministic cascade engine in Python</span>
                  </li>
                  <li>
                    <div className="kc-know-list__title">
                      <strong>Connection and pickup advice</strong>
                      <RedCheckIcon />
                    </div>
                    <span>Strands, Bedrock Nova Pro, and Polly Kajal</span>
                  </li>
                </ul>
                <div>
                  <a className="btn btn--secondary" href="#board">
                    Check train status
                  </a>
                </div>
              </div>

              <div className="kc-know-map-frame">
                <CorridorMap3D />
              </div>
            </div>

            <div className="kc-arch-strip" aria-label="AWS backend pipeline">
              <div className="kc-arch-cell">
                <span className="kc-mono kc-arch-cell__step">01 · Data</span>
                <strong>Open-Meteo</strong>
                <span>Cached hourly in DynamoDB</span>
              </div>
              <div className="kc-arch-cell">
                <span className="kc-mono kc-arch-cell__step">02 · Math</span>
                <strong>Lambda + cascade.py</strong>
                <span>Exact delay and verdict</span>
              </div>
              <div className="kc-arch-cell">
                <span className="kc-mono kc-arch-cell__step">03 · Agent</span>
                <strong>Strands + Nova Pro</strong>
                <span>5 tools with fallback</span>
              </div>
              <div className="kc-arch-cell">
                <span className="kc-mono kc-arch-cell__step">04 · Output</span>
                <strong>Polly Kajal + SNS</strong>
                <span>EN/HI MP3 and watch alerts</span>
              </div>
            </div>
          </div>
        </section>

        {/* SECTION 5: Built for Every Traveller (Misty Platform Closing Band) */}
        <section
          className="section ground-inverse kc-traveller-section"
          id="guide"
          data-moment="letters-assemble"
          aria-labelledby="guide-h"
        >
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            className="kc-traveller-bg"
            src="/images/traveller-platform.jpg"
            srcSet="/images/traveller-platform-640.jpg 640w, /images/traveller-platform.jpg 1344w"
            sizes="(max-width: 639px) 100vw, 1440px"
            alt=""
            width={1344}
            height={756}
            loading="lazy"
            aria-hidden="true"
          />
          <div className="wrap kc-traveller-wrap">
            <div className="kc-traveller-head">
              <div
                suppressHydrationWarning
                dangerouslySetInnerHTML={{
                  __html:
                    '<h2 id="guide-h" class="mo-la__type kc-traveller-h2">Overnight rail fog architecture</h2>',
                }}
              />
              <p className="kc-traveller-sub">
                From overnight express journeys to early morning station pickups.
              </p>
            </div>

            <div className="kc-traveller-cards">
              <div className="kc-traveller-card">
                <span className="kc-traveller-icon" aria-hidden="true">
                  <ShieldIcon />
                </span>
                <h3>Python delay cascade</h3>
                <p>Cascade math runs in Python before the model writes a word.</p>
              </div>
              <div className="kc-traveller-card">
                <span className="kc-traveller-icon" aria-hidden="true">
                  <ZapIcon />
                </span>
                <h3>DynamoDB step trace</h3>
                <p>Every Open-Meteo check and Bedrock step logs to DynamoDB.</p>
              </div>
              <div className="kc-traveller-card">
                <span className="kc-traveller-icon" aria-hidden="true">
                  <GlobeIcon />
                </span>
                <h3>Polly Kajal voice tracks</h3>
                <p>English and Hindi voice briefings via Amazon Polly Kajal.</p>
              </div>
            </div>
          </div>
        </section>
      </main>

      {/* FOOTER.CLOSING: dealt close-word + footer-dark */}
      <footer className="footer closing footer--dark ground-inverse" id="contact" aria-labelledby="close-h">
        <div className="wrap">
          <div className="closing__cta close--word">
            <div className="section-head--split">
              <div>
                <h2 id="close-h">Check tonight&apos;s fog corridor</h2>
                <p className="t-lead">Live Open-Meteo visibility and bilingual voice briefings.</p>
              </div>
              <ScenarioCta className="btn btn--primary">
                Try live fog scenario
              </ScenarioCta>
            </div>
            <p className="close__word" aria-hidden="true">
              KohraCall
            </p>
          </div>
          <div className="closing__links">
            <div className="grid">
              <div className="span-4 stack-4">
                <a className="nav__logo kc-nav__logo" href="#top">
                  <BrandMark />
                  <span>KohraCall</span>
                </a>
                <p className="footer__lede">
                  Winter fog alerts for overnight Indian trains.
                </p>
              </div>
              <div className="span-2 footer__col">
                <h3>Board</h3>
                <ul>
                  <li>
                    <a href="#board">Fog scenarios</a>
                  </li>
                  <li>
                    <a href="#board">Custom trip</a>
                  </li>
                </ul>
              </div>
              <div className="span-2 footer__col">
                <h3>Briefing</h3>
                <ul>
                  <li>
                    <a href="#briefing">Audio script</a>
                  </li>
                  <li>
                    <a href="#briefing">Reasoning log</a>
                  </li>
                </ul>
              </div>
              <div className="span-2 footer__col">
                <h3>Pipeline</h3>
                <ul>
                  <li>
                    <a href="#pipeline">AWS diagram</a>
                  </li>
                  <li>
                    <a href="#guide">Corridor notes</a>
                  </li>
                </ul>
              </div>
              <div className="span-2 footer__col">
                <h3>Sources</h3>
                <ul>
                  <li>
                    <a href="#board">Open-Meteo</a>
                  </li>
                  <li>
                    <a href="#pipeline">IRCTC timetables</a>
                  </li>
                </ul>
              </div>
            </div>
            <div className="footer__legal">
              <span>&copy; 2026 KohraCall · WeMakeDevs × AWS Winter Hacks</span>
              <span>Open-Meteo visibility is live; demo upstream delays are simulated.</span>
            </div>
          </div>
        </div>
      </footer>
    </>
  );
}
